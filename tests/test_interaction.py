"""Screen flows, using the original item's Orca polygons and simulated commands."""

import time
import unittest
from dataclasses import replace

from bench.demo import Demo
from bench.desktop import Simulator
from bench.render import Display
from qpanel.controller import Controller
from qpanel.link import Panel, Touch
from qpanel.machine import Action, Blocked, plan
from qpanel.objectmap import layout, pick, regions
from qpanel.runtime import DisplayLoop
from qpanel.ui import compose

from .fake import TJC


class Changes(unittest.TestCase):
    def setUp(self):
        self.demo = Demo(False)
        self.c = Controller(self.demo)
        self.c.tick()

    def test_temperature_expired(self):
        c = self.c
        c.handle("temp", 0)
        c.handle("adjust", 10)
        c.handle("target")
        delayed = c.confirm.action
        now = replace(c.s, filename="other.gcode", state="printing", busy=True)
        self.assertRaises(Blocked, plan, delayed, now)
        self.demo.status = now
        c.tick()
        self.assertIsNone(c.confirm)
        c.handle("yes")
        self.assertEqual(self.demo.status.targets[0], 210)

    def test_timeout_and_double_tap(self):
        c = self.c
        c.handle("go", "move")
        c.handle("home_axis", "XYZ")
        f = compose(c)
        x, y, w, h = next(a.box for a in f.hits if a.label == "Home now")
        t = time.monotonic()
        c.last_release = t
        c.touch(Touch(x + w // 2, y + h // 2, True, t + 0.13), f)
        c.touch(Touch(x + w // 2, y + h // 2, False, t + 0.21), f)
        self.assertTrue(c.confirm)
        self.assertFalse(self.demo.results)
        c.confirm = replace(c.confirm, end=t - 1)
        c.handle("yes")
        self.assertFalse(self.demo.results)

    def test_connect_again_or_stale(self):
        self.c.handle("home_axis", "XYZ")
        self.demo.status = replace(self.c.s, epoch=self.c.s.epoch + 1)
        self.c.tick()
        self.assertFalse(self.c.confirm)
        self.c.handle("move", "X", 1)
        self.c.handle("yes")
        self.assertEqual(self.c.arm, "move")
        self.demo.status = replace(self.demo.status, seen=0.0)
        self.c.tick()
        self.assertIsNone(self.c.arm)

    def test_no_cross_job_taps(self):
        c = self.c
        c.file = self.demo.files[1]
        c.handle("start")
        c.handle("yes")
        c.tick()
        f = compose(c)
        x, y, w, h = next(h.box for h in f.hits if h.label == "Pause")
        c.touch(Touch(x + 12, y + 20, True, 5), f)
        self.demo.status = replace(c.s, filename="different.gcode")
        c.tick()
        self.assertIsNone(c.touch(Touch(x + 12, y + 20, False, 5.1), compose(c)))
        self.assertFalse(self.demo.results)

    def test_bed_map(self):
        c = self.c
        c.file = self.demo.files[1]
        c.handle("start")
        c.handle("yes")
        c.tick()
        c.handle("go", "objects")
        self.assertEqual(len(c.s.objects), 10)
        footprints = layout(c.s.regions, c.s.upper)
        for idx, region in enumerate(footprints):
            self.assertEqual(pick(c.s.regions, c.s.upper, *region.center), idx)
            c.handle("pick", *region.center)
            self.assertEqual(c.object_name, region.name)
        c.handle("exclude", c.object_name)
        self.assertFalse(c.s.excluded)
        self.demo.status = replace(c.s, excluded=c.s.objects[:-1])
        c.tick()
        self.assertFalse(c.confirm)
        self.assertFalse(any(h.event[0] == "exclude" for h in compose(c).hits))
        self.assertRaises(
            Blocked, plan, Action("exclude", c.object_name, target=(c.s.filename,)), c.s
        )

    def test_skip_identical_or_overlapping_items(self):
        rows = regions([dict(name="A", center=[135, 138]), dict(name="B", center=[135, 138])])
        xy = layout(rows, self.c.s.upper)[0].center
        self.assertEqual(pick(rows, self.c.s.upper, *xy, 0), 1)
        self.assertEqual(pick(rows, self.c.s.upper, *xy, 1), 0)

    def test_bed_orientation_and_malformed_items(self):
        items = regions(
            [
                dict(name="RightFront", center=[271, 12]),
                dict(name="LeftBack", polygon=[[9, 250], [13, 260], [16, 272]]),
                dict(name="Missing"),
                dict(name="Bad shape", center=["bad", 0], polygon=[[3, None]]),
            ]
        )
        a, b, x, y = layout(items, (280, 280, 280))
        self.assertGreater(a.center[0], b.center[0])
        self.assertGreater(a.center[1], b.center[1])
        self.assertFalse(x.center or y.center)

    def test_view_only_all_menus(self):
        self.demo.mode = "VIEW"
        c = self.c
        for op, args in [
            ("estop", ()),
            ("light", ()),
            ("home_axis", ("XYZ",)),
            ("feed", (1,)),
            ("speed", (90,)),
            ("fan", (1, 75)),
            ("carto", ("cold",)),
            ("macro", ("BEEP",)),
            ("firmware_restart", ()),
            ("cool", ()),
        ]:
            c.handle(op, *args)
            self.assertFalse(self.demo.results or c.confirm, op)
        c.handle("open", self.demo.files[0])
        c.tick()
        self.assertFalse(any(h.event[0] == "start" for h in compose(c).hits))


class Pixels(unittest.TestCase):
    def test_held_artwork(self):
        sim = Simulator()
        sim.tap("Print")
        sim.tap("Spacer array")
        artwork = sim.draw.im.crop((88, 64, 424, 397)).tobytes()
        for button in (
            "Start print",
            "Start print",
            "Pause",
            "Resume",
            "Confirm",
            "Cancel",
            "Go back",
        ):
            before = sim.draw.count
            sim.tap(button)
            self.assertLess(sim.draw.count - before, 600, button)
            self.assertEqual(artwork, sim.draw.im.crop((88, 64, 424, 397)).tobytes())
            # Compare the non-photo pixels against a clean full redraw.
            full = Display().paint(sim.frame.delta()[0])
            full.im.paste(sim.draw.im.crop((88, 64, 424, 397)), (88, 64))
            self.assertEqual(full.im.tobytes(), sim.draw.im.tobytes(), button)

    def test_no_restart_while_drawing(self):
        t = TJC()
        p = Panel(t)
        p.initial = t.values.copy()
        t.values.update(bkcmd=3, sendxy=1, baud=921600)
        t.rate = 921600
        loop = DisplayLoop(p, Demo())
        loop.update()
        loop.c.handle("open", loop.c.files[0])
        loop.update()
        loop.step()
        remaining = len(loop.queue)
        self.assertGreater(remaining, 5000)
        loop.c.handle("start")
        loop.update()
        self.assertEqual(len(loop.queue), remaining)
        loop.c.handle("yes")
        loop.update()
        self.assertEqual(len(loop.queue), remaining)
        while loop.queue:
            loop.step()
        self.assertEqual(loop.image_done, 1)
        self.assertEqual(p.nak, 0)

    def test_blower_requires_confirm_and_is_locked_while_printing(self):
        sim = Simulator()
        sim.tap("More")
        sim.tap("Fans")
        sim.tap("Blower >")
        sim.tap("75%")
        self.assertEqual(sim.c.s.fans[1], 30)
        sim.tap("Confirm")
        self.assertEqual(sim.c.s.fans[1], 75)
        sim.job(1)
        sim.tap("Fine tune")
        sim.tap("Fans")
        sim.tap("Blower >")
        self.assertFalse(any(h.event[0] == "fan" for h in sim.frame.hits))
