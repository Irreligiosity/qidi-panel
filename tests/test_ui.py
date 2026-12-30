import time
import unittest
from dataclasses import replace

from bench.demo import Demo
from bench.render import Display
from qpanel.controller import Controller
from qpanel.link import END, Decode, LinkError, Panel, Touch, coordinate, wire
from qpanel.runtime import DisplayLoop
from qpanel.thumbnail import commands
from qpanel.ui import SCREENS, compose

from .fake import TJC, number, touch


class Ui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = Demo()

    def setUp(self):
        self.d = Demo(False)
        self.d.entries = self.data.entries
        self.c = Controller(self.d)
        self.c.file = self.c.files[0]
        self.c.tick()

    def frame(self):
        c = self.c
        c.tick()
        f = compose(c)
        self.assertFalse(f.cuts, f.cuts)
        for hit in f.hits:
            x, y, w, h = hit.box
            self.assertTrue(0 <= x < x + w <= 800 and 0 <= y < y + h <= 480, hit)
            self.assertEqual(hit, f.find(x + w // 2, y + h // 2))
        screen = Display().paint(f.delta()[0])
        if f.photo:
            screen.paint(commands(f.photo[3], *f.photo[4]))
        self.assertFalse(screen.warnings)
        return f

    def tap(self, label):
        f = self.frame()
        hit = next((h for h in f.hits if h.label == label), None)
        self.assertIsNotNone(hit, (label, f.screen, [h.label for h in f.hits]))
        x, y, w, h = hit.box
        now = max(self.c.last_release + 0.6, time.monotonic())
        self.c.touch(Touch(x + w // 2, y + h // 2, True, now), f)
        self.assertEqual(label, self.c.touch(Touch(x + w // 2, y + h // 2, False, now + 0.05), f))
        self.c.tick()

    def test_every_screen(self):
        for mode in ["DEMO", "VIEW"]:
            self.d.mode = mode
            for name in SCREENS:
                with self.subTest(page=name, mode=mode):
                    self.c.go(name)
                    self.frame()
        self.d.status = type(self.d.status)()
        for name in SCREENS:
            with self.subTest(offline=name):
                self.c.go(name)
                self.frame()

    def test_print_path(self):
        self.tap("Print")
        self.tap("Twin rollers")
        self.assertIsNotNone(self.frame().photo)
        self.tap("Start print")
        self.assertFalse(self.c.s.working)
        self.tap("Start print")
        self.assertEqual(self.c.page, "job")
        self.assertTrue(self.c.s.working)
        self.tap("Pause")
        self.tap("Resume")
        self.tap("Confirm")
        self.tap("Objects")
        self.tap("Next >")
        self.tap("Skip object")
        self.tap("Skip part 2")
        self.assertEqual(self.c.s.excluded, (self.c.s.objects[1],))
        self.tap("Back")
        self.tap("Cancel")
        self.tap("Cancel print")
        self.assertFalse(self.c.s.working)
        self.assertEqual(self.c.page, "home")

    def test_controls(self):
        self.tap("Move")
        self.tap("X+")
        self.tap("Move now")
        self.assertEqual(self.c.s.pos[0], 133)
        self.tap("X-")
        self.assertEqual(self.c.s.pos[0], 132)
        self.tap("Home")
        self.tap("Nozzle")
        self.tap("240 C")
        self.tap("Set 240 C")
        self.tap("Confirm")
        self.assertEqual(self.c.s.targets[0], 240)
        self.tap("Home")
        self.tap("Scan model")
        self.tap("cold")
        self.tap("Confirm")
        self.assertEqual(self.c.s.model, "cold")
        self.tap("Home")
        self.tap("Stop")
        self.tap("STOP NOW")
        self.assertEqual(self.c.s.link, "shutdown")
        self.tap("System")
        self.tap("Restart firmware")
        self.tap("Confirm")
        self.assertTrue(self.c.s.ready)

    def test_release_guards(self):
        f = self.frame()
        self.c.touch(Touch(612, 420, True, 1), f)
        self.c.touch(Touch(640, 115, False, 1.1), f)
        self.assertEqual(self.c.page, "home")
        self.c.touch(Touch(612, 420, False, 1.2), f)
        self.assertEqual(self.c.page, "home")
        self.c.touch(Touch(612, 420, True, 1.3), f)
        self.c.home()
        self.c.touch(Touch(612, 420, False, 1.4), f)
        self.assertEqual(self.c.page, "home")

    def test_runtime_interrupt(self):
        t = TJC()
        p = Panel(t)
        p.initial = t.values.copy()
        t.values["bkcmd"] = 3
        t.values["sendxy"] = 1
        loop = DisplayLoop(p, self.d)
        loop.update()
        t.push(621, 414)
        loop.step()
        self.assertEqual(loop.c.page, "files")
        loop.c.last_release = -1
        t.push(340, 89)
        loop.step()
        self.assertEqual(loop.c.page, "preview")
        self.assertGreater(len(loop.queue), 7000)
        loop.c.last_release = -1
        t.push(36, 40)
        loop.step()
        self.assertFalse(loop.queue)
        self.assertEqual(loop.c.page, "files")

    def test_delta(self):
        c = self.c
        c.tick()
        f = compose(c)
        a = Display().paint(f.delta()[0])
        self.d.status = replace(c.s, temps=(18, 32, 40), model="cold", light=False)
        c.tick()
        g = compose(c)
        changes, reset = g.delta(f)
        self.assertFalse(reset)
        self.assertTrue(0 < len(changes) < len(g.delta()[0]))
        a.paint(changes)
        self.assertEqual(a.im.tobytes(), Display().paint(g.delta()[0]).im.tobytes())


class Protocol(unittest.TestCase):
    def test_frames(self):
        frames = []
        dec = Decode()
        for b in touch(255, 479, True) + number(0xFFFFFF) + b"\x01" + END:
            frames.extend(dec.feed(bytes([b])))
        self.assertEqual(len(frames), 3)
        self.assertEqual(coordinate(frames[0], 0), Touch(255, 479, True, 0))
        self.assertIsNone(coordinate(touch(800, 50, True)[:-3], 0))
        for text in (
            "bauds=921600",
            "rest",
            "page 3",
            "dim=0",
            "sendxy=2",
            "whmi-wri 500,115200,0",
            'xstr "unsafe"',
            "cls 0\nrest",
        ):
            self.assertRaises(ValueError, wire, text)

    def test_session(self):
        t = TJC()
        t.limit = 2
        p = Panel(t)
        p.take_screen()
        p.change_rate(921600)
        self.assertEqual(t.rate, 921600)
        self.assertFalse(t.tap)
        t.push(150, 150)
        p.batch(["cls 0"] * 50)
        self.assertEqual(len(p.events), 2)
        t.fail = "cls 3"
        self.assertRaises(LinkError, p.batch, ["cls 3"])
        p.restore(True)
        self.assertEqual(t.values, TJC().values)
        self.assertTrue(t.tap)

    def test_wrong_panel(self):
        t = TJC()
        t.model = "unexpected"
        self.assertRaises(LinkError, Panel(t).take_screen)
        self.assertEqual(t.log, ["connect"])
        t = TJC()
        t.values["dp"] = 0
        self.assertRaises(LinkError, Panel(t).take_screen)
        self.assertTrue(t.tap)
        self.assertFalse(any("=" in i for i in t.log))
