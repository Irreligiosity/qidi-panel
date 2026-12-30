"""Touch routing and deliberate confirmation of actions on the 5-inch panel."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, replace

from .machine import (
    F_NAMES,
    H_NAMES,
    MATERIALS,
    Action,
    Blocked,
    File,
    bind_to,
    clamp,
    plan,
)
from .objectmap import mini, pick


@dataclass(frozen=True)
class Confirm:
    action: Action
    title: str
    lines: tuple
    end: float


class Controller:
    def __init__(self, backend, brightness=100):
        self.backend = backend
        self._s = backend.status
        self._files = backend.files
        self.brightness = brightness
        self.page = "home"
        self.stack = []
        self.index = 0
        self.file = None
        self.object_name = ""
        self.step = 1
        self.distance = 5
        self.rate = 2
        self.zstep = 0.01
        self.heater = 0
        self.temp = 0
        self.confirm = None
        self.banner = ""
        self.until = 0
        self.history = deque(getattr(backend, "history", ()), maxlen=61)
        self.last_point = 0.0
        self.pressed = None
        self.last_release = -1.0
        self.seq = 0
        self.last_job = None
        self.accepted = 0
        self.details = None
        self.part_images = {}
        self.part_icons = {}
        self.show_name = 0
        self.last_note = ""
        self.arm = None
        self.arm_end = 0
        self.clock = None

    @property
    def s(self):
        return self._s

    @property
    def mode(self):
        return self.backend.mode

    @property
    def files(self):
        return self._files

    @property
    def enabled(self):
        return self.mode in ("LIVE", "DEMO")

    def tick(self):
        now = time.monotonic()
        self.backend.tick()
        previous = self._s
        self._s = s = self.backend.status
        self._files = self.backend.files
        if (previous.epoch, previous.filename, previous.state) != (s.epoch, s.filename, s.state):
            self.arm = None
            self.pressed = None
        if self.confirm and self.confirm.action.op != "estop":
            a = self.confirm.action
            if (
                not s.fresh
                or a.binding != bind_to(a, s)
                or (a.op == "start" and self.file not in self.files)
            ):
                self.cancel()
                self.say("State changed. Check again")
        if self.arm and (now > self.arm_end or not s.ready or (self.arm == "move" and not s.idle)):
            self.arm = None
        if now - self.last_point >= 5:
            self.last_point = now
            self.history.append(s.temps if s.ready else (None, None, None))
        if self.banner and now > self.until:
            self.banner = ""
        while self.backend.results:
            ok, msg, op = self.backend.results.popleft()
            if ok and op == "start":
                self.go("job", replace=True)
            if ok and op == "cancel":
                self.home()
            if not ok:
                self.arm = None
            self.say(msg if self.mode != "DEMO" else "Demo - " + msg, 3.4 if not ok else 1.7)
        if self.confirm and self.confirm.end < now:
            self.cancel()
            self.say("Confirmation timed out")
        job = (s.filename, s.working)
        if s.ready and self.last_job != job:
            if s.working and not self.confirm and self.page == "home":
                self.go("job")
            if (
                self.page in ("job", "jobname", "objects")
                and not s.working
                and self.last_job
                and self.last_job[1]
            ):
                self.home()
                self.say(s.state.title(), 4)
            self.last_job = job
        f = None
        if self.page == "preview":
            f = self.file
        if self.page == "job" and s.filename:
            f = next((f for f in self.files if f.path == s.filename), File(s.filename))
        self.details = self.backend.detail(f) if f else None
        images = None
        if self.page == "objects" and s.ready and s.working and s.regions:
            job = next((entry for entry in self.files if entry.path == s.filename), None)
            if job:
                images = self.backend.part_previews(job, s.epoch)
            else:
                images = {}
        if images is not self.part_images:
            self.part_images = images
            self.part_icons = {}
            if images and len(images) <= 12:
                for name, image in images.items():
                    icon = mini(image, large=len(images) <= 4)
                    if icon:
                        self.part_icons[name] = icon

    def selected(self, s):
        if self.object_name in s.objects:
            return s.objects.index(self.object_name)
        return 0

    def say(self, text, seconds=2.8):
        self.banner = text
        self.last_note = text
        self.until = time.monotonic() + seconds

    def change(self):
        self.seq += 1
        self.confirm = None
        self.pressed = None
        self.banner = ""
        self.arm = None
        self.show_name = 0

    def go(self, page, replace=False):
        if page == "home":
            self.home()
            return
        if self.page != page and not replace:
            # Revisit an existing view instead of growing a cycle in the back stack.
            index = next((n for n, v in enumerate(self.stack) if v[0] == page), None)
            if index is None:
                self.stack.append((self.page, self.index))
            else:
                del self.stack[index:]
        self.change()
        self.page = page
        self.index = 0
        if page == "files":
            self.backend.refresh()
        if page == "objects":
            self.object_name = self.s.current_object or (
                self.s.objects[0] if self.s.objects else ""
            )

    def home(self):
        self.change()
        self.page = "home"
        self.stack.clear()
        self.index = 0

    def back(self):
        if self.confirm:
            self.cancel()
            return
        self.change()
        self.page, self.index = self.stack.pop() if self.stack else ("home", 0)

    def cancel(self):
        self.confirm = None
        self.seq += 1
        self.pressed = None

    def touch(self, t, frame):
        """Activate only after a down and up on the same control in the same view."""
        if t.down:
            self.pressed = None
            hit = frame.find(t.x, t.y)
            delay = (
                0.45
                if hit
                and hit.event[0] == "yes"
                and self.confirm
                and self.confirm.action.op != "estop"
                else 0.09
            )
            if hit and t.when - self.last_release >= delay:
                self.pressed = (self.seq, hit, t.when)
            return
        pressed, self.pressed = self.pressed, None
        if not pressed:
            return
        seq, hit, start = pressed
        if seq != self.seq or not 0 <= t.when - start < 3 or hit != frame.find(t.x, t.y):
            return
        self.last_release = t.when
        self.accepted += 1
        if hit.event[0] == "pick":
            self.handle("pick", t.x, t.y)
        else:
            self.handle(*hit.event)
        return hit.label

    def request(self, a, title="", *lines):
        if not self.enabled:
            self.say("View only - controls locked")
            return
        if self.backend.pending and a.op != "estop":
            self.say("Command in progress")
            return
        if not a.binding:
            a = replace(a, binding=bind_to(a, self.s))
        try:
            plan(a, self.s, self.files)
        except Blocked as e:
            self.say(str(e))
            return
        if title:
            self.seq += 1
            self.banner = ""
            self.confirm = Confirm(a, title, tuple(lines), time.monotonic() + 20)
            return
        try:
            self.backend.submit(a)
        except Blocked as e:
            self.say(str(e))
            return

    def handle(self, op, *args):
        s = self.s
        if time.monotonic() > self.arm_end:
            self.arm = None
        self.banner = ""
        if op == "back":
            self.back()
            return
        if op == "home":
            self.home()
            return
        if op == "estop":
            self.request(
                Action("estop"),
                "Emergency stop?",
                "This shuts down Klipper.",
                "A restart will be required.",
            )
            return
        if op == "yes":
            c = self.confirm
            if not c:
                return
            self.cancel()
            if c.end < time.monotonic():
                self.say("Confirmation timed out")
                return
            self.request(c.action)
            if c.action.op in ("move", "extrude") and not self.banner:
                self.arm = c.action.op
                self.arm_end = time.monotonic() + 25
            return
        if self.confirm:
            return
        if op == "go":
            self.go(*args)
        elif op == "say":
            self.say(*args)
        elif op == "set":
            key, value = args
            if key in ("step", "rate", "distance", "index", "zstep", "brightness", "show_name"):
                setattr(self, key, value)
                if key in ("step", "rate", "distance"):
                    self.arm = None
                if key == "index":
                    self.seq += 1
        elif op == "open":
            self.file = args[0]
            self.go("preview")
        elif op == "refresh":
            self.index = 0
            self.backend.refresh()
            self.say("Refreshing files")
        elif op == "temp":
            i = self.heater = args[0]
            self.temp = s.targets[i] or min(s.limits[i], MATERIALS["PLA"][i] or 40)
            self.go("temperature")
        elif op == "temp_pick":
            self.temp = args[0]
        elif op == "adjust":
            self.temp = clamp(self.temp + args[0], 15, max(15, s.limits[self.heater]))
        elif op == "target":
            t = self.temp if not args else args[0]
            name = H_NAMES[self.heater]
            self.request(
                Action("temperature", name, t),
                f"Set {name.lower()}?",
                f"{name} to {t} C" if t else f"{name} off",
                "This changes the active print." if s.working else "Check the printer is clear.",
            )
        elif op == "preset":
            name = args[0]
            n, b, c = MATERIALS[name]
            self.request(
                Action("preset", name),
                f"Preheat for {name}?",
                f"Nozzle {n} C    Bed {b} C",
                f"Chamber {c} C" if c else "Chamber off",
            )
        elif op == "cool":
            self.request(Action("cool"), "Turn heaters off?", "Nozzle, bed and chamber.")
        elif op == "light":
            self.request(Action("light", value=int(not s.light)))
        elif op == "home_axis":
            axes = args[0]
            self.request(
                Action("home", axes),
                f"Home {axes}?",
                "Clear the bed and toolhead.",
                "The printer will move.",
            )
        elif op == "move":
            axis, value = args
            self.request(
                Action("move", axis, value),
                "" if self.arm == "move" else "Enable jogging?",
                f"Move {axis} by {value:+g} mm now.",
                "Repeat taps move for 25 seconds.",
            )
        elif op == "feed":
            n = args[0] * self.distance
            self.request(
                Action("extrude", str(self.rate), n),
                "" if self.arm == "extrude" else "Feed filament?",
                f"{n:+g} mm at {self.rate} mm/s now.",
                "Repeat taps feed for 25 seconds.",
            )
        elif op == "fan":
            i, v = args
            if i == 1:
                self.request(
                    Action("fan", F_NAMES[i], v),
                    "Set probe blower?",
                    f"Cartographer to {v}%.",
                    "This changes cooling at the probe.",
                )
            else:
                self.request(Action("fan", F_NAMES[i], v))
        elif op in ("speed", "flow"):
            self.request(Action(op, value=args[0]))
        elif op == "zoffset":
            v = args[0]
            self.request(
                Action(op, value=v),
                "Adjust Z offset?",
                f"Change by {v:+.3f} mm.",
                "Temporary adjustment only.",
            )
        elif op == "carto":
            self.request(
                Action(op, args[0]),
                "Load scan model?",
                args[0],
                "Changes the active Cartographer model.",
            )
        elif op == "macro":
            self.request(
                Action(op, args[0]), "Run printer macro?", args[0], "Check the printer is clear."
            )
        elif op == "start":
            f = self.file
            if f:
                self.request(
                    Action(op, f.path, target=f.key),
                    "Start this print?",
                    f.path,
                    "Check the bed, spool and nozzle.",
                )
        elif op == "pause":
            self.request(Action(op, target=(s.filename,)))
        elif op in ("resume", "cancel"):
            self.request(
                Action(op, target=(s.filename,)),
                op.title() + " print?",
                s.filename,
                "Check the toolhead is clear." if op == "resume" else "This ends the current job.",
            )
        elif op == "pick":
            j = pick(s.regions, s.upper, *args, self.selected(s))
            if j is not None:
                self.object_name = s.objects[j]
            else:
                self.say("Tap a part or use Prev and Next")
        elif op == "choose":
            if 0 <= args[0] < len(s.objects):
                self.object_name = s.objects[args[0]]
        elif op == "exclude":
            self.request(
                Action(op, args[0], target=(s.filename,)),
                "Skip this object?",
                args[0],
                "Cannot be undone during this print.",
            )
        elif op == "firmware_restart":
            self.request(
                Action(op),
                "Restart firmware?",
                "Klipper will reconnect to the MCUs.",
                "Check the printer is clear.",
            )
        else:
            raise ValueError(op)
