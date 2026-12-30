"""Standalone sandbox for the touchscreen. No network or printer backend imports."""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import replace
from functools import lru_cache

from .fixtures import footprints, sample_png

from qpanel.machine import (
    F_NAMES,
    H_NAMES,
    MATERIALS,
    Details,
    File,
    Status,
    motion,
    plan,
)
from qpanel.objectmap import regions
from qpanel.thumbnail import picture

DATA = (
    ("Turbine wheel", 4200000, 10800, 42.5, 30.0, 150, 0.20, "PETG"),
    ("Spacer array", 2400000, 5400, 21.0, 12.0, 60, 0.20, "ASA"),
    ("Twin rollers", 880000, 1800, 9.0, 18.0, 90, 0.20, "PLA"),
    ("Mixed plate", 3800000, 9300, 41.0, 29.0, 145, 0.20, "PLA"),
)


def put(items, i, v):
    a = list(items)
    a[i] = v
    return tuple(a)


@lru_cache(maxsize=1)
def samples():
    return tuple(picture(sample_png(n), (314, 308)) for n in range(len(DATA)))


@lru_cache(maxsize=3)
def part_sample(index):
    return picture(sample_png(index, single=True), (264, 122), 960)


class Demo:
    mode = "DEMO"
    pending = False
    error = ""

    def __init__(self, photos=True):
        self.results = deque()
        self._show_parts = photos
        self.maps = tuple(regions(footprints(i)) for i in range(len(DATA)))
        self.files = tuple(
            File(row[0] + ".gcode", row[1], 1700000000 - i * 3600) for i, row in enumerate(DATA)
        )
        self.entries = {
            f.key: Details(f, *row[2:], image=im, source="Demo preview" if im else "No image")
            for f, row, im in zip(self.files, DATA, samples() if photos else [None] * len(DATA))
        }
        self.history = [
            (
                round(24 + 186 * min(1, i / 29) + 0.8 * math.sin(i), 1),
                round(23 + 37 * min(1, i / 44) + 0.4 * math.cos(i), 1),
                round(21 + 6 * i / 60, 1),
            )
            for i in range(61)
        ]
        self.start = self.status = Status(
            seen=time.monotonic(),
            link="ready",
            temps=(210.2, 60.1, 27.0),
            targets=(210, 60, 0),
            limits=(335, 120, 65),
            power=(0.3, 0.5, 0.0),
            pos=(132.0, 140.0, 22.5),
            coord=(132.0, 140.0, 22.5),
            upper=(280, 280, 280),
            lower=(-11, -24, -6),
            homed=motion(),
            can_extrude=True,
            fans=(70, 30, 0),
            blower_verified=True,
            probe_temps=(47.5, 45.2),
            light=True,
            fila=True,
            model="default",
            models=("default", "cold"),
            mesh_name="kamp",
            spool=7,
            remaining_g=800,
            mesh=tuple(
                tuple(
                    round(0.09 * math.cos(i / 3) * math.sin(j / 5) - 0.02 + j * 0.002, 3)
                    for i in range(13)
                )
                for j in range(13)
            ),
            macros=("BEEP", "BEEP_ON", "BEEP_OFF"),
            capabilities=frozenset(
                ("CARTOGRAPHER_SCAN_MODEL", "BEEP", "BEEP_ON", "BEEP_OFF", "EXCLUDE_OBJECT")
            ),
            objects=tuple(r.name for r in self.maps[1]),
            regions=self.maps[1],
        )
        self.last = time.monotonic()

    def refresh(self):
        pass

    @lru_cache(maxsize=4)
    def part_previews(self, file, epoch):
        if not self._show_parts:
            return {}
        index = self.files.index(file)
        return {
            r.name.upper(): part_sample(i if index == 3 else index)
            for i, r in enumerate(self.maps[index])
        }

    def detail(self, file):
        return self.entries.get(file.key, Details(file))

    def tick(self):
        now = time.monotonic()
        if now - self.last < 0.65:
            return
        s = self.status
        dt = now - self.last
        self.last = now
        change = {}
        if s.state == "printing":
            entry = self.detail(next(f for f in self.files if f.path == s.filename))
            p = min(0.999, s.progress + dt / max(entry.duration, 1))
            change.update(
                progress=p, elapsed=p * entry.duration, layer=max(1, round(p * entry.layers))
            )

        def approach(temp, target):
            if temp is None:
                return None
            return round(temp + max(-4, min(8, target - temp)), 1)

        temps = tuple(approach(v, d or t) for v, d, t in zip(s.temps, s.targets, (23, 23, 27)))
        self.status = replace(
            s, seen=now, temps=temps, can_extrude=temps[0] is not None and temps[0] >= 170, **change
        )

    def submit(self, a):
        s = self.status
        plan(a, s, self.files)
        op = a.op
        k = a.key
        v = a.value
        d = {}
        if op == "estop":
            d.update(link="shutdown", state="error", busy=False, targets=(0, 0, 0))
        if op == "firmware_restart":
            self.status = self.start
        if op == "light":
            d["light"] = bool(v)
        if op == "temperature":
            d["targets"] = put(s.targets, H_NAMES.index(k), v)
        if op == "preset":
            d["targets"] = MATERIALS[k]
        if op == "cool":
            d["targets"] = (0, 0, 0)
        if op == "home":
            p = tuple(
                (140 if key != "Z" else 5) if key in k else s.pos[i] for i, key in enumerate("XYZ")
            )
            d.update(homed=s.homed | motion(k.lower()), pos=p, coord=p)
        if op == "move":
            i = "XYZ".index(k)
            d.update(pos=put(s.pos, i, s.pos[i] + v), coord=put(s.coord, i, s.coord[i] + v))
        if op == "fan":
            d["fans"] = put(s.fans, F_NAMES.index(k), v)
        if op in ("speed", "flow"):
            d[op] = v
        if op == "zoffset":
            d["offset"] = s.offset + v
        if op == "carto":
            d["model"] = k
        if op == "start":
            entry = self.entries[a.target]
            areas = self.maps[self.files.index(entry.file)]
            d.update(
                regions=areas, objects=tuple(r.name for r in areas), current_object=areas[0].name
            )
            d.update(
                state="printing",
                busy=True,
                filename=k,
                progress=0.36,
                elapsed=entry.duration * 0.36,
                layers=entry.layers,
                layer=max(1, round(entry.layers * 0.36)),
                targets=MATERIALS[entry.material],
                excluded=(),
            )
        if op == "pause":
            d["state"] = "paused"
        if op == "resume":
            d["state"] = "printing"
        if op == "cancel":
            d.update(state="cancelled", busy=False, targets=(0, 0, 0), filename="", progress=0)
        if op == "exclude":
            d["excluded"] = s.excluded + (k,)
        self.status = replace(self.status, seen=time.monotonic(), **d)
        self.results.append(
            (
                True,
                {
                    "estop": "Stopped",
                    "start": "Print started",
                    "pause": "Paused",
                    "resume": "Resumed",
                    "cancel": "Print cancelled",
                    "macro": k,
                    "exclude": "Object skipped",
                    "extrude": f"Feed {v:+g} mm",
                    "carto": k + " selected",
                    "home": "Homing " + k,
                    "light": "Light " + ("on" if v else "off"),
                }.get(op, op.title() + " set"),
                op,
            )
        )
