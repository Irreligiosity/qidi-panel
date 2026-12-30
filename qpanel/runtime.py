"""Bounded touchscreen loop. The only producer of panel drawing commands."""

from __future__ import annotations

import time
from collections import deque

from .controller import Controller
from .link import LinkError
from .thumbnail import commands
from .ui import compose


class DisplayLoop:
    def __init__(self, panel, backend, on_event=lambda *a: None):
        self.p = panel
        self.brightness = panel.initial.get("dim") or 100
        self.c = Controller(backend, self.brightness)
        self.frame = None
        self.queue = deque()
        self.image_since = 0.0
        self.image_done = 0
        self.last_refresh = 0.0
        self.last_ping = time.monotonic()
        self.on_event = on_event

    def guard(self, force=False):
        if self.p.rebooted:
            raise LinkError("Display reset or sleep")
        now = time.monotonic()
        if force or now - self.last_ping > 4.0:
            if self.p.page() != 66 or self.p.num("sendxy") != 1:
                raise LinkError("Display left the startup page")
            self.last_ping = now

    def update(self, force=False):
        """Never wait on a Moonraker request or the complete preview image here."""
        p = self.p
        c = self.c
        c.tick()
        new = compose(c)
        old = self.frame
        photo = new.photo
        last = old.photo if old else None
        changed = (photo[:3] if photo else None) != (last[:3] if last else None)
        items, reset = new.delta(None if force else old)
        if changed and not reset and last and photo:
            # Same-sized artwork changed while the user stayed on this page.
            items.extend(new.parts["photo"])
        fresh_art = changed or (reset and not new.keeps_photo(None if force else old))
        if fresh_art:
            if self.queue:
                self.on_event("image_aborted", len(self.queue))
            self.queue.clear()
            if photo:
                self.queue.extend(commands(photo[3], *photo[4]))
        if c.brightness != self.brightness:
            p.require("dim=" + str(c.brightness))
            self.brightness = c.brightness
        if items:
            p.batch(items)
        if reset:
            # A finger that landed on a disappearing page cannot press the new one.
            p.clear()
            p.events.clear()
            c.pressed = None
            self.on_event("view", c.page if not c.confirm else "confirm", len(items))
        self.frame = new
        self.last_refresh = time.monotonic()
        if fresh_art and photo:
            self.image_since = self.last_refresh

    def step(self):
        p = self.p
        c = self.c
        if not self.frame:
            self.update()
        if not p.events:
            p.poll(0 if self.queue else 0.035)
        self.guard()
        touched = False
        while p.events:
            ev = p.events.popleft()
            label = c.touch(ev, self.frame)
            if label:
                self.on_event("touch", label)
                touched = True
                break
        if touched or time.monotonic() - self.last_refresh >= 0.25:
            self.update()
        if self.queue and not p.events:
            # Stop on full protocol windows so a few trailing boxes do not cost
            # another complete round trip. One slow or two fast windows per tick.
            fast = p.io.rate == 921600
            chunk = []
            for _ in range(2 if fast else 1):
                window = 0
                for _ in range(36 if fast else 12):
                    if not self.queue:
                        break
                    length = len(self.queue[0]) + 3
                    if window + length > (806 if fast else 360):
                        break
                    window += length
                    chunk.append(self.queue.popleft())
            p.batch(chunk)
            if not self.queue:
                self.image_done += 1
                self.on_event("image_ok", round(time.monotonic() - self.image_since, 2))

    def run(self, keep_running, heartbeat=lambda _: None):
        self.update()
        while keep_running():
            self.step()
            if not keep_running():
                break
            heartbeat(self)
