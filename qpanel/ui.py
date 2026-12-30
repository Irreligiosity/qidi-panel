"""Screens, tap targets and incremental native drawing operations."""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import PurePosixPath

from . import __version__
from .art import (
    AMBER,
    BG,
    BLUE,
    CARD,
    DANGER,
    DIM,
    FG,
    HEAT,
    LILAC,
    ON,
    PINK,
    RAIL,
    RED,
    RULE,
    SUB,
    TEAL,
    TILE,
    Frame,
    clean,
    fit,
    wrap,
)
from .machine import F_NAMES, H_NAMES, MATERIALS, clamp
from .objectmap import object_screen
from .thumbnail import rgb

PAGES = dict(
    home="X-PLUS 3",
    files="Print files",
    preview="File preview",
    job="Current print",
    move="Move",
    heat="Temperature",
    temperature="Set target",
    extrude="Extrude",
    more="More",
    fans="Fans",
    blower="Probe blower",
    tune="Fine tune",
    mesh="Bed mesh",
    profiles="Cartographer",
    macros="Macros",
    system="System",
    objects="Skip object",
    info="Printer",
    name="File name",
    jobname="File name",
    preset="Preheat",
    screen="Display",
    filament="Filament",
)


def go(name):
    return ("go", name)


def setto(key, value):
    return ("set", key, value)


def duration(seconds, zero="--"):
    if not seconds or seconds < 0:
        return zero
    mins = max(1, int(seconds / 60 + 0.5))
    return f"{mins // 60}h {mins % 60:02}m" if mins >= 60 else f"{mins}m"


def temp(v):
    return f"{v:.1f}" if v is not None else "--"


def filament(v):
    return "Loaded" if v else "Empty" if v is False else "Unknown"


def compose(c):
    f = Frame((c.page, c.seq, bool(c.confirm)))
    rail(f, c)
    header(f, c)
    if c.confirm and c.confirm.action.op == "exclude":
        object_screen(f, c)
    elif c.confirm:
        confirmation(f, c)
    else:
        SCREENS[c.page](f, c)
    return f


def rail(f, c):
    s = c.s
    f.region("rail")
    f.rect(0, 0, 72, 480, RAIL)
    for y, name, event, active in (
        (40, "back", ("back",) if c.page != "home" or c.confirm else None, False),
        (125, "home", ("home",), c.page == "home" and not c.confirm),
        (
            214,
            "light",
            ("light",) if s.light is not None and c.enabled and s.ready and not c.confirm else None,
            s.light,
        ),
        (303, "tune", go("tune") if not c.confirm else None, c.page == "tune"),
    ):
        fg = (AMBER if name == "light" else TEAL) if active else SUB if event else RULE
        if active and name != "light":
            f.rect(0, y - 23, 4, 46, TEAL)
        f.icon(name, 36, y, fg, RAIL)
        f.hit((1, max(0, y - 39), 70, 78), event, name.title())
    color = RED if c.enabled else DIM
    f.rect(5, 365, 62, 105, DANGER if c.enabled else CARD, 10)
    f.icon("stop", 36, 399, color, DANGER if c.enabled else CARD)
    f.text(
        8, 429, 56, 34, "STOP" if c.enabled else "VIEW", color, DANGER if c.enabled else CARD, 0, 1
    )
    f.hit(
        (4, 364, 64, 107),
        ("estop",) if c.enabled else ("say", "View only - controls locked"),
        "Stop",
    )


def header(f, c):
    s = c.s
    f.region("header")
    f.rect(78, 2, 717, 53, BG)
    title = "Confirm" if c.confirm else PAGES[c.page]
    if c.banner:
        f.text(88, 7, 505, 43, fit(c.banner, 38), AMBER, BG)
    else:
        f.text(88, 7, 330, 43, title, FG, BG, 1)
        label = "Sending" if c.backend.pending else s.label
        col = TEAL if s.ready else RED
        if s.state in ("paused", "error") or c.backend.pending:
            col = AMBER
        f.dot(435, 29, 6, col)
        f.text(451, 7, 141, 43, fit(label, 10), col, BG)
    mode = c.mode
    mc = AMBER if mode == "DEMO" else TEAL if mode == "LIVE" else BLUE
    f.rect(597, 11, 78, 36, mc, 7)
    f.text(602, 14, 68, 30, mode, RAIL, mc, 0, 1)
    clock = c.clock or datetime.now().strftime("%I:%M %p").lstrip("0")
    f.text(681, 7, 108, 43, clock, SUB, BG, 0, 2)
    if not c.confirm:
        f.hit((590, 2, 206, 53), go("system") if c.page != "system" else ("back",), "System")


def confirmation(f, c):
    box = c.confirm
    if box.action.op in ("start", "resume", "cancel") and c.details:
        model(f, c.details)
        f.region("advice")
        f.text(
            88,
            400,
            336,
            62,
            "Simulation only" if c.mode == "DEMO" else "Check the selected file",
            AMBER,
            BG,
            0,
            1,
        )
        f.region("question")
        alert = box.action.op == "cancel"
        accent = RED if alert else TEAL
        f.rect(436, 64, 350, 229, CARD, 11)
        f.text(
            445,
            75,
            332,
            52,
            {"start": "Start print?", "cancel": "Cancel print?", "resume": "Resume print?"}[
                box.action.op
            ],
            accent,
            CARD,
            1,
            1,
        )
        name = clean(box.lines[0])
        if len(name) > 64:
            name = name[:32] + " .. " + name[-25:]
        for i, line in enumerate(wrap(name, 24, 3)):
            f.text(451, 129 + i * 32, 320, 32, line, FG, CARD, 0, 1)
        advice = {
            "start": "Check bed and filament",
            "cancel": "Ends the current print",
            "resume": "Check toolhead clearance",
        }[box.action.op]
        f.text(445, 237, 332, 44, advice, SUB, CARD, 0, 1)
        label = {"start": "Start print", "cancel": "Cancel print", "resume": "Confirm"}[
            box.action.op
        ]
        f.button(436, 301, 350, 78, label, ("yes",), base=accent, f=1)
        f.button(436, 388, 350, 78, "Go back", ("back",))
        return
    alert = box.action.op in ("estop", "cancel", "exclude", "firmware_restart")
    accent = RED if alert else TEAL
    f.region("warning")
    f.rect(88, 64, 698, 289, CARD, 13)
    f.rect(88, 87, 6, 240, accent)
    f.text(113, 82, 654, 49, box.title, accent, CARD, 1)
    row = 140
    for n, line in enumerate(box.lines):
        lines = wrap(line, 48, 3 if n == 0 else 2)
        for entry in lines:
            f.text(115, row, 648, 37, entry, FG if n == 0 else SUB, CARD)
            row += 37
        row += 4
    if c.mode == "DEMO" and row < 315:
        f.text(115, 311, 640, 33, "Demo only. The printer stays off.", AMBER, CARD)
    f.button(88, 367, 242, 99, "Go back", ("back",))
    label = {
        "start": "Start print",
        "estop": "STOP NOW",
        "cancel": "Cancel print",
        "move": "Move now",
        "extrude": "Feed now",
        "exclude": "Skip object",
        "home": "Home now",
    }.get(box.action.op, "Confirm")
    f.button(342, 367, 444, 99, label, ("yes",), base=accent, f=1)


def graph(f, c, x, y, w, h):
    f.region("graph")
    f.rect(x, y, w, h, CARD, 10)
    history = list(c.history)
    high = max((v for row in history for v in row if v is not None), default=0)
    top = max(50, math.ceil((high + 4) / 50) * 50)
    f.text(x + 8, y + 4, 58, 27, f"{top}", SUB, CARD, 0, 2)
    f.text(x + 9, y + h - 34, 56, 27, "5m", SUB, CARD, 0, 2)
    left, right, base, cap = x + 78, x + w - 14, y + h - 20, y + 17
    for i in range(5):
        col = left + (right - left) * i // 4
        f.line(col, cap, col, base, RULE)
    for i in range(3):
        row = cap + (base - cap) * i // 2
        f.line(left, row, right, row, RULE)
    for idx, color in enumerate(HEAT):
        last = None
        before = None

        def draw(a, b, color=color):
            f.line(a[0], a[1], b[0], b[1], color, 2)

        for i, temps in enumerate(history):
            v = temps[idx]
            if v is None:
                if last and before:
                    draw(before, last)
                last = before = None
                continue
            p = (
                right - round((len(history) - 1 - i) * (right - left) / 60),
                base - round(clamp(v / top, 0, 1) * (base - cap)),
            )
            if (
                before
                and last
                and (p[0] - last[0]) * (last[1] - before[1])
                != (p[1] - last[1]) * (last[0] - before[0])
            ):
                draw(before, last)
                before = last
            if not before:
                before = p
            last = p
        if last:
            draw(before, last)
            f.dot(*last, 3, color)
    f.hit((x, y, w, h), go("heat"), "Temperature graph")


def home(f, c):
    s = c.s
    for i, (name, ico, col) in enumerate(zip(H_NAMES, ("nozzle", "bed", "chamber"), HEAT)):
        y = 64 + i * 65
        f.region(("sensor", i))
        f.rect(88, y, 335, 61, CARD, 9)
        f.icon(ico, 115, y + 29, col, CARD)
        f.text(142, y + 6, 98, 49, name, SUB, CARD)
        f.text(241, y + 4, 95, 52, temp(s.temps[i]), FG, CARD, 1, 2)
        t = s.targets[i]
        f.text(341, y + 6, 72, 49, f"/{t}" if t else "C", col if t else SUB, CARD, 0, 1)
        f.hit((88, y, 335, 61), ("temp", i) if s.temps[i] is not None else go("heat"), name)
    graph(f, c, 88, 261, 335, 123)
    f.region("model")
    f.rect(88, 393, 335, 73, TILE, 10)
    f.icon("mesh", 115, 429, TEAL, TILE)
    f.text(145, 398, 232, 29, "Scan model", SUB, TILE)
    f.text(145, 428, 238, 32, fit(s.model, 18) if s.model else "Cartographer", FG, TILE)
    f.text(385, 401, 29, 56, ">", TEAL, TILE, 1, 1)
    f.hit((88, 393, 335, 73), go("profiles"), "Scan model")
    f.region("tiles")
    for i, (key, title, accent) in enumerate(
        (
            ("move", "Move", AMBER),
            ("heat", "Temperature", PINK),
            ("extrude", "Extrude", TEAL),
            ("more", "More", LILAC),
        )
    ):
        x = 436 + (i % 2) * 180
        y = 64 + (i // 2) * 151
        f.button(x, y, 170, 140, title, go(key), accent, icon=key)
    f.region("job")
    printing = s.working
    f.rect(436, 366, 350, 100, TEAL, 11)
    f.icon("print", 505 if printing else 536, 415, RAIL, TEAL)
    f.text(
        553 if printing else 577,
        376,
        221 if printing else 158,
        79,
        f"Job {int(s.progress * 100)}%" if printing else "Print",
        RAIL,
        TEAL,
        1,
    )
    f.hit((436, 366, 350, 100), go("job" if printing else "files"), "Job" if printing else "Print")


def card_grid(f, c, options):
    for i, (title, event, accent) in enumerate(options):
        x = 88 + (i % 3) * 236
        y = 64 + (i // 3) * 138
        f.button(x, y, 226, 126, title, event, accent)


def more(f, c):
    f.region("more")
    card_grid(
        f,
        c,
        [
            ("Fans", go("fans"), TEAL),
            ("Fine tune", go("tune"), AMBER),
            ("Filament", go("filament"), BLUE),
            ("Bed mesh", go("mesh"), LILAC),
            ("Cartographer", go("profiles"), PINK),
            ("Macros", go("macros"), AMBER),
            ("Files", go("files"), BLUE),
            ("Display", go("screen"), TEAL),
            ("System", go("system"), LILAC),
        ],
    )


def pager(f, c, rows, n=4):
    pages = max(1, math.ceil(len(rows) / n))
    page = clamp(c.index, 0, pages - 1)
    f.region("page")
    f.button(88, 396, 162, 70, "< Prev", setto("index", page - 1) if page else None)
    f.text(258, 399, 355, 65, f"{page + 1} / {pages}", SUB, BG, 0, 1)
    f.button(624, 396, 162, 70, "Next >", setto("index", page + 1) if page < pages - 1 else None)
    return rows[page * n : page * n + n]


def files(f, c):
    rows = c.files
    f.region("list")
    f.rect(88, 63, 698, 322, BG)
    if not rows:
        f.text(100, 130, 666, 77, "No files yet" if c.s.ready else "Printer offline", SUB, BG, 1, 1)
        f.button(268, 230, 340, 91, "Refresh", ("refresh",), TEAL)
    for i, entry in enumerate(pager(f, c, rows)):
        y = 64 + i * 82
        f.region(("file", i))
        f.rect(88, y, 698, 74, TILE, 10)
        f.text(106, y + 8, 480, 56, fit(entry.name.replace("_", " "), 36), FG, TILE)
        mb = entry.size / 1_000_000
        size = f"{mb:.1f} MB" if mb > 1 else f"{entry.size // 1000} kB"
        f.text(590, y + 8, 138, 56, size, SUB, TILE, 0, 2)
        f.text(739, y + 8, 38, 56, ">", TEAL, TILE, 1, 1)
        f.hit((88, y, 698, 74), ("open", entry), entry.name)
    if rows:
        f.hit((257, 399, 356, 65), ("refresh",), "Refresh")


def model(f, d, x=88, y=64):
    f.region("photo")
    f.rect(x, y, 336, 333, CARD, 12)
    if d and d.image:
        f.photo = (d.file.key, d.source, id(d.image), d.image, (x + 11, y + 12, 314, 308))
    else:
        f.icon("chamber", x + 168, y + 117, DIM, CARD)
        f.text(
            x + 9,
            y + 160,
            318,
            55,
            "Building preview" if not d or d.loading else "No preview",
            SUB,
            CARD,
            0,
            1,
        )


def preview(f, c):
    d = c.details
    model(f, d)
    f.region("source")
    f.text(90, 401, 332, 61, fit(d.source if d and d.source else "Reading file", 25), SUB, BG, 0, 1)
    f.region("details")
    f.rect(436, 64, 350, 303, CARD, 11)
    title = wrap(c.file.name.replace("_", " "), 24, 2)
    for i, line in enumerate(title):
        f.text(452, 75 + i * 34, 320, 34, line, FG, CARD)
    f.hit((436, 64, 350, 82), go("name"), "File name")
    f.rect(452, 150, 316, 2, RULE)
    for i, (label, val, accent) in enumerate(
        (
            ("Time", duration(d.duration) if d else "--", TEAL),
            ("Weight", f"{d.filament_g:.1f} g" if d and d.filament_g else "--", FG),
            ("Material", fit(d.material, 12) if d and d.material else "--", FG),
            ("Layers", str(d.layers) if d and d.layers else "--", FG),
            ("Height", f"{d.height:g} mm" if d and d.height else "--", FG),
        )
    ):
        y = 156 + 40 * i
        f.text(452, y, 125, 37, label, SUB, CARD)
        f.text(578, y, 190, 37, val, accent, CARD, 0, 2)
    ok = c.s.idle and c.s.fila is not False and c.enabled and c.file in c.files
    f.region("print")
    f.button(
        436,
        379,
        350,
        87,
        "Start print" if c.enabled else "View only",
        ("start",) if ok else None,
        base=TEAL,
        f=1,
    )


def name(f, c):
    f.region("fullname")
    f.rect(88, 64, 698, 315, CARD, 10)
    path = c.file.path if c.page == "name" and c.file else c.s.filename
    lines = wrap(path, 50, 12)
    start = c.index * 6
    for i, line in enumerate(lines[start : start + 6]):
        f.text(108, 80 + i * 47, 656, 45, line, FG, CARD)
    f.button(88, 393, 340, 73, "Back", ("back",))
    f.button(440, 393, 346, 73, "More", setto("index", 1 - c.index) if len(lines) > 6 else None)


SCREENS = dict(home=home, more=more, files=files, preview=preview, name=name)


def job(f, c):
    s = c.s
    d = c.details
    model(f, d)
    f.region("job_title")
    title = PurePosixPath(s.filename).stem.replace("_", " ")
    f.text(89, 402, 335, 58, fit(title or "No job", 25), FG, BG, 0, 1)
    f.hit((88, 397, 335, 73), go("jobname"), "Job file")
    f.region("progress")
    f.rect(436, 64, 350, 145, CARD, 10)
    f.text(449, 72, 121, 46, f"{int(s.progress * 100)}%", TEAL, CARD, 1)
    total = s.layers or (d and d.layers)
    subtitle = f"{s.layer} / {total}" if s.layer and total else s.state.title()
    f.text(570, 72, 202, 46, fit(subtitle, 15), FG, CARD, 0, 2)
    f.rect(450, 122, 320, 11, RULE)
    f.rect(450, 122, int(s.progress * 320), 11, TEAL)
    # Slicer estimate at the beginning, then blend with measured rate.
    guess = d.duration if d else 0
    if s.progress >= 0.04 and s.elapsed:
        rate = s.elapsed / s.progress
        blend = min(1.0, s.progress * 2) if guess else 1.0
        guess = rate * blend + guess * (1 - blend)
    left = guess * (1 - s.progress)
    f.text(448, 140, 141, 29, "Elapsed", SUB, CARD)
    f.text(600, 140, 172, 29, "Left (est.)", SUB, CARD, 0, 2)
    f.text(448, 170, 144, 32, duration(s.elapsed, "<1m"), FG, CARD)
    f.text(595, 170, 176, 32, duration(left), TEAL, CARD, 0, 2)
    f.region("job_temps")
    f.rect(436, 216, 350, 72, TILE, 9)
    for i, letter in enumerate(("Nozzle", "Bed", "Chamber")):
        x = 439 + i * 114
        f.text(x, 221, 114, 30, letter, HEAT[i], TILE, 0, 1)
        tt = s.temps[i]
        text = (
            "--"
            if tt is None
            else f"{round(tt)}/{s.targets[i]}"
            if s.targets[i]
            else f"{round(tt)} C"
        )
        f.text(x, 253, 114, 29, text, FG, TILE, 0, 1)
        f.hit((x, 216, 114, 72), ("temp", i) if tt is not None else go("heat"), letter)
    f.region("job_btn")
    live = c.enabled and s.working and s.ready
    paused = s.state == "paused"
    f.button(
        436,
        296,
        170,
        76,
        "Resume" if paused else "Pause",
        (("resume",) if paused else ("pause",)) if live else None,
        base=TEAL if paused else AMBER,
    )
    f.button(616, 296, 170, 76, "Cancel", ("cancel",) if live else None, base=DANGER, fg=RED)
    f.button(436, 381, 170, 85, "Fine tune", go("tune"), TEAL)
    f.button(
        616,
        381,
        170,
        85,
        "Objects" if s.objects else "Fans",
        go("objects") if s.objects else go("fans"),
        BLUE,
    )


def options(f, x, y, w, h, values, key, current, suffix=""):
    gap = 8
    col = (w + gap) // len(values)
    for i, value in enumerate(values):
        f.button(
            x + col * i,
            y,
            col - gap,
            h,
            f"{value:g}" + suffix,
            setto(key, value),
            base=TEAL if value == current else TILE,
        )


def move(f, c):
    s = c.s
    f.region("coords")
    for i, (letter, v) in enumerate(zip("XYZ", s.pos)):
        x = 88 + 236 * i
        homed = letter.lower() in s.homed
        f.rect(x, 64, 226, 63, CARD, 9)
        f.text(x + 10, 69, 44, 51, letter, TEAL if homed else AMBER, CARD, 1, 1)
        f.text(x + 60, 69, 150, 51, f"{v:.2f}" if homed else "Home", FG, CARD, 1, 1)
    f.region("axes")
    on = c.enabled and s.idle
    for axis, x, y, sign in (
        ("X", 88, 219, -1),
        ("X", 384, 219, 1),
        ("Y", 236, 138, 1),
        ("Y", 236, 300, -1),
        ("Z", 552, 138, 1),
        ("Z", 552, 300, -1),
    ):
        w = 234 if axis == "Z" else 138
        col = BLUE if axis == "Z" else TEAL
        f.button(
            x,
            y,
            w,
            72,
            axis + ("+" if sign == 1 else "-"),
            ("move", axis, sign * c.step) if on and axis.lower() in s.homed else None,
            base=ON if c.arm == "move" else TILE,
            f=1,
            fg=col,
        )
    f.button(236, 219, 138, 72, "Home", ("home_axis", "XYZ") if on else None, base=AMBER)
    f.button(
        552,
        219,
        234,
        72,
        "Home Z",
        ("home_axis", "Z") if on and {"x", "y"} <= s.homed else None,
        AMBER,
    )
    f.button(88, 300, 138, 72, "Home XY", ("home_axis", "XY") if on else None, AMBER)
    f.text(87, 143, 138, 60, "Jog mm", SUB, BG, 0, 1)
    f.text(385, 143, 134, 60, "Armed" if c.arm else "Locked", AMBER if c.arm else SUB, BG, 0, 1)
    f.text(383, 304, 144, 66, f"{c.step:g} mm", FG, BG, 0, 1)
    f.region("step")
    options(f, 88, 389, 698, 77, (0.1, 1, 5, 10, 25), "step", c.step, " mm")


def heat(f, c):
    s = c.s
    for i, name in enumerate(H_NAMES):
        f.region(("heater", i))
        y = 64 + i * 99
        t = s.temps[i]
        target = s.targets[i]
        f.rect(88, y, 698, 89, TILE, 11)
        f.icon(("nozzle", "bed", "chamber")[i], 126, y + 44, HEAT[i], TILE)
        f.text(165, y + 12, 155, 64, name, FG, TILE)
        f.text(321, y + 12, 140, 64, temp(t) + " C" if t is not None else "--", HEAT[i], TILE, 1, 2)
        f.text(485, y + 12, 165, 64, f"/ {target} C" if target else "Off", SUB, TILE, 0, 1)
        f.text(
            654,
            y + 12,
            115,
            64,
            "Set >" if c.enabled else "View",
            FG if t is not None else DIM,
            TILE,
            0,
            1,
        )
        f.rect(165, y + 76, int(482 * clamp(s.power[i], 0.0, 1.0)), 4, HEAT[i])
        f.hit(
            (88, y, 698, 89), ("temp", i) if t is not None else ("say", "Heater unavailable"), name
        )
    f.region("heat_options")
    f.button(88, 365, 337, 101, "Preheat", go("preset"), AMBER)
    f.button(436, 365, 350, 101, "Cool down", ("cool",) if c.enabled and s.idle else None, BLUE)


def temperature(f, c):
    i = c.heater
    s = c.s
    valid = c.enabled and s.ready and s.temps[i] is not None and s.limits[i] > 0
    f.region("heater_label")
    f.rect(88, 64, 698, 108, CARD, 10)
    f.icon(("nozzle", "bed", "chamber")[i], 126, 117, HEAT[i], CARD)
    f.text(161, 75, 205, 49, H_NAMES[i], FG, CARD, 1)
    f.text(160, 124, 251, 37, f"{temp(s.temps[i])} / {s.targets[i]} C", SUB, CARD)
    f.text(482, 75, 273, 46, f"Target {c.temp} C", HEAT[i], CARD, 1, 2)
    f.text(496, 124, 259, 37, f"Limit {s.limits[i]} C", SUB, CARD, 0, 2)
    f.region("heater_adjust")
    for j, delta in enumerate((-10, -5, -1, 1, 5, 10)):
        f.button(
            88 + 118 * j,
            184,
            108,
            78,
            f"{delta:+}",
            ("adjust", delta) if valid else None,
            f=1,
            fg=BLUE if delta < 0 else AMBER,
        )
    marks = ((180, 205, 220, 240, 255), (40, 55, 65, 80, 100), (30, 35, 40, 45, 50))[i]
    for j, t in enumerate(marks):
        f.button(
            88 + 141 * j,
            273,
            132,
            79,
            f"{t} C",
            ("temp_pick", t) if valid and t <= s.limits[i] else None,
            base=ON if c.temp == t else TILE,
        )
    f.button(88, 364, 222, 102, "Turn off", ("target", 0) if valid else None, BLUE)
    f.button(
        322,
        364,
        464,
        102,
        f"Set {c.temp} C" if c.enabled else "View only",
        ("target",) if valid else None,
        base=TEAL,
        f=1,
    )


def preset(f, c):
    s = c.s
    f.region("presets")
    f.text(101, 63, 666, 52, "Material    Nozzle      Bed       Chamber", SUB, BG)
    for i, (material, targets) in enumerate(MATERIALS.items()):
        y = 120 + i * 117
        ready = (
            c.enabled
            and s.idle
            and all(t == 0 or t <= limit for t, limit in zip(targets, s.limits))
        )
        f.rect(88, y, 698, 108, TILE if ready else CARD, 11)
        for j, (x, width, text) in enumerate(
            zip(
                (109, 276, 430, 578),
                (130, 143, 136, 160),
                (material, *(f"{t} C" if t else "Off" for t in targets)),
            )
        ):
            f.text(
                x,
                y + 16,
                width,
                76,
                text,
                (FG, AMBER, BLUE, LILAC)[j] if ready else DIM,
                TILE if ready else CARD,
                1,
                1,
            )
        f.hit((88, y, 698, 108), ("preset", material) if ready else None, material)


def extrude(f, c):
    s = c.s
    f.region("nozzle")
    f.rect(88, 64, 698, 86, CARD, 10)
    f.icon("nozzle", 121, 108, AMBER, CARD)
    f.text(157, 75, 204, 63, temp(s.temps[0]) + " C", FG, CARD, 1)
    f.text(
        376,
        75,
        242,
        63,
        "Ready to feed" if s.can_extrude else f"Min {s.min_extrude:g} C",
        TEAL if s.can_extrude else AMBER,
        CARD,
    )
    f.button(619, 74, 155, 66, "Heat", ("temp", 0), AMBER)
    f.region("feed")
    f.text(89, 162, 146, 78, "Length mm", SUB, BG)
    options(f, 243, 162, 543, 78, (1, 5, 10, 25), "distance", c.distance)
    f.text(89, 252, 145, 78, "Rate mm/s", SUB, BG)
    options(f, 243, 252, 543, 78, (1, 2, 4), "rate", c.rate)
    ready = s.ready and (s.idle or s.state == "paused") and s.can_extrude and c.enabled
    f.button(88, 350, 341, 116, "Retract", ("feed", -1) if ready else None, BLUE, f=1)
    f.button(
        441,
        350,
        345,
        116,
        "Extrude",
        ("feed", 1) if ready else None,
        base=TEAL if c.arm != "extrude" else AMBER,
        f=1,
    )


SCREENS.update(
    job=job,
    jobname=name,
    move=move,
    heat=heat,
    temperature=temperature,
    preset=preset,
    extrude=extrude,
)


def fans(f, c):
    s = c.s
    for i, label in enumerate(F_NAMES):
        f.region(("fan", i))
        v = s.fans[i]
        y = 64 + 138 * i
        f.rect(88, y, 698, 126, CARD, 10)
        f.text(103, y + 9, 169, 44, label, FG, CARD)
        f.text(103, y + 54, 168, 54, f"{v}%" if v is not None else "--", TEAL, CARD, 1)
        if i == 1:
            for j, who in enumerate(("Coil", "MCU")):
                x = 271 + j * 144
                f.text(x, y + 10, 141, 44, who, SUB, CARD, 0, 1)
                reading = s.probe_temps[j]
                f.text(
                    x,
                    y + 56,
                    141,
                    51,
                    temp(reading) + " C" if reading is not None else "--",
                    AMBER,
                    CARD,
                    0,
                    1,
                )
            f.button(571, y + 15, 200, 96, "Blower >", go("blower"), TEAL)
            continue
        valid = v is not None and s.ready and c.enabled
        for j, d in enumerate((0, -10, -5, 5, 10, 100)):
            n = clamp(v + d) if valid and j not in (0, 5) else d
            title = "Off" if not j else "Max" if j == 5 else f"{d:+}"
            f.button(271 + j * 84, y + 13, 77, 85, title, ("fan", i, n) if valid else None)
        f.rect(272, y + 107, 495, 5, RULE)
        if v is not None:
            f.rect(272, y + 107, round(495 * clamp(v) / 100), 5, TEAL)


def blower(f, c):
    s = c.s
    v = s.fans[1]
    valid = s.blower_verified and s.idle and c.enabled and v is not None
    f.region("probe")
    f.rect(88, 64, 698, 160, CARD, 11)
    for j, (who, value, col) in enumerate(
        (
            ("Cartographer", f"{v}%" if v is not None else "--", TEAL),
            ("Coil", temp(s.probe_temps[0]) + " C", AMBER),
            ("MCU", temp(s.probe_temps[1]) + " C", AMBER),
        )
    ):
        x = 98 + j * 230
        f.text(x, 77, 215, 54, who, SUB, CARD, 0, 1)
        f.text(x, 138, 215, 63, value if value != "-- C" else "--", col, CARD, 1, 1)
    reason = (
        "Output unverified - control locked"
        if not s.blower_verified
        else "PA8 - locked while printer is busy"
        if not s.idle
        else "PA8 - speed changes require confirmation"
        if c.enabled
        else "PA8 - view only"
    )
    f.text(91, 231, 690, 54, reason, SUB if valid else AMBER, BG, 0, 1)
    for j, delta in enumerate((-10, -5, 5, 10)):
        f.button(
            88 + 177 * j,
            292,
            167,
            80,
            f"{delta:+}%",
            ("fan", 1, clamp(v + delta)) if valid else None,
        )
    for j, value in enumerate((0, 30, 50, 75, 100)):
        f.button(
            88 + 141 * j,
            383,
            133,
            83,
            "Off" if not value else f"{value}%",
            ("fan", 1, value) if valid else None,
            TEAL,
        )


def tune(f, c):
    s = c.s
    for i, (label, value) in enumerate((("Speed", s.speed), ("Flow", s.flow))):
        f.region(label)
        y = 64 + 103 * i
        f.rect(88, y, 698, 93, CARD, 10)
        f.text(101, y + 8, 93, 75, label, SUB, CARD)
        f.text(202, y + 8, 108, 75, f"{value}%", FG, CARD, 1, 1)
        for j, d in enumerate((-5, -1, 0, 1, 5)):
            n = value + d if d else 100
            f.button(
                325 + 90 * j,
                y + 10,
                82,
                73,
                f"{d:+}" if d else "100%",
                (label.lower(), n) if s.ready and c.enabled and 10 <= n <= 200 else None,
            )
    f.region("offset")
    valid = s.ready and s.working and c.enabled and "z" in s.homed
    f.rect(88, 270, 698, 99, CARD, 10)
    f.text(100, 276, 192, 33, "Z offset (mm)", SUB, CARD)
    f.text(100, 312, 191, 49, f"{s.offset:+.3f}", AMBER, CARD, 1)
    for i, v in enumerate((0.01, 0.025, 0.05)):
        f.button(
            285 + i * 102,
            283,
            96,
            73,
            f"{v:g}",
            setto("zstep", v),
            base=ON if c.zstep == v else TILE,
            fg=TEAL if c.zstep == v else SUB,
        )
    f.button(592, 283, 84, 73, "Z-", ("zoffset", -c.zstep) if valid else None, fg=BLUE)
    f.button(685, 283, 90, 73, "Z+", ("zoffset", c.zstep) if valid else None, fg=AMBER)
    f.region("tune_sub")
    for i, (key, label, col) in enumerate(
        (
            ("fans", "Fans", TEAL),
            ("heat", "Temperature", PINK),
            ("job", "Print status", AMBER) if s.working else ("extrude", "Extrude", BLUE),
        )
    ):
        f.button(88 + 236 * i, 379, 226, 87, label, go(key), col)


def menu(f, c):
    s = c.s
    f.region("menu")
    if c.page == "profiles":
        rows = s.models
        empty = "No scan models reported"
        event = "carto"
    elif c.page == "macros":
        rows = s.macros
        empty = "No macros enabled"
        event = "macro"
    else:
        rows = s.objects
        empty = "No objects reported"
        event = "exclude"
    f.rect(88, 62, 698, 320, BG)
    if not rows:
        f.text(97, 171, 681, 75, empty, SUB, BG, 0, 1)
        if c.page == "profiles" and s.model:
            f.text(97, 247, 681, 52, "Active - " + fit(s.model, 39), TEAL, BG, 0, 1)
    for i, k in enumerate(pager(f, c, rows)):
        y = 64 + i * 82
        selected = event == "carto" and k == s.model
        skipped = event == "exclude" and k in s.excluded
        ready = (
            s.ready
            and c.enabled
            and not (selected or skipped)
            and (s.working if event == "exclude" else s.idle)
        )
        if event == "carto":
            ready = ready and "CARTOGRAPHER_SCAN_MODEL" in s.capabilities
        if event == "exclude":
            ready = (
                ready
                and len(set(s.objects) - set(s.excluded)) > 1
                and "EXCLUDE_OBJECT" in s.capabilities
            )
        label = (
            "Active"
            if selected
            else "Skipped"
            if skipped
            else "Locked"
            if not ready
            else dict(carto="Load >", macro="Run >", exclude="Skip >")[event]
        )
        bg = ON if selected else TILE
        f.rect(88, y, 698, 74, bg, 10)
        f.text(103, y + 6, 510, 62, fit(k, 38), FG, bg)
        f.text(618, y + 6, 150, 62, label, TEAL if selected or ready else DIM, bg, 0, 2)
        f.hit((88, y, 698, 74), (event, k) if ready else None, k)


def mesh(f, c):
    s = c.s
    f.region("mesh")
    f.rect(88, 64, 403, 402, CARD, 10)
    data = s.mesh
    if not data or not data[0]:
        f.text(99, 205, 378, 63, "No active mesh", SUB, CARD, 0, 1)
        low = high = None
    else:
        low = min(map(min, data))
        high = max(map(max, data))
        peak = max(abs(low), abs(high), 0.02)
        ny = min(24, len(data))
        nx = min(24, len(data[0]))
        # Klipper reports the first row at the minimum Y, the front edge.
        for i in range(ny):
            row = data[round((ny - 1 - i) * (len(data) - 1) / max(ny - 1, 1))]
            for j in range(nx):
                v = row[round(j * (len(row) - 1) / max(nx - 1, 1))] / peak
                a, b = (41, 68, 82), (255, 146, 99) if v > 0 else (79, 169, 255)
                color = rgb(*(round(a[k] + (b[k] - a[k]) * abs(v)) for k in range(3)))
                x = 101 + (j * 378) // nx
                y = 77 + (i * 348) // ny
                u = 101 + ((j + 1) * 378) // nx
                w = 77 + ((i + 1) * 348) // ny
                f.rect(x, y, u - x - 1, w - y - 1, color)
        f.text(103, 429, 371, 30, "Front", SUB, CARD, 0, 1)
    f.rect(503, 64, 283, 296, CARD, 11)
    f.text(516, 78, 258, 44, fit(s.mesh_name or "Bed mesh", 19), FG, CARD, 0, 1)
    for i, (label, color, v) in enumerate(
        (
            ("High", AMBER, high),
            ("Low", BLUE, low),
            ("Range", FG, high - low if data and data[0] else None),
        )
    ):
        y = 135 + i * 54
        f.text(517, y, 95, 48, label, SUB, CARD)
        f.text(617, y, 151, 48, f"{v:.3f}" if v is not None else "--", color, CARD, 1, 2)
    f.text(519, 303, 251, 43, "millimetres", SUB, CARD, 0, 1)
    f.button(503, 372, 283, 94, "Scan model", go("profiles"), TEAL)


def system(f, c):
    s = c.s
    f.region("system")
    f.rect(88, 64, 698, 205, CARD, 10)
    for i, (label, value, fg) in enumerate(
        (
            ("QIDI Panel", "v" + __version__, FG),
            (
                "Controls",
                {"DEMO": "Simulated", "VIEW": "View only", "LIVE": "Enabled"}[c.mode],
                TEAL,
            ),
            ("Klipper", s.label, TEAL if s.ready else AMBER),
            ("Message", c.backend.error or s.message or c.last_note or "None", SUB),
        )
    ):
        f.text(106, 73 + 47 * i, 160, 44, label, SUB, CARD)
        f.text(274, 73 + 47 * i, 495, 44, fit(value, 37), fg, CARD)
    f.button(88, 281, 227, 88, "Printer", go("info"), BLUE)
    f.button(325, 281, 225, 88, "Display", go("screen"), LILAC)
    f.button(560, 281, 226, 88, "Macros", go("macros"), TEAL)
    ready = (
        s.fresh
        and s.link in ("shutdown", "error", "ready")
        and not s.busy
        and not s.working
        and c.enabled
    )
    f.button(88, 380, 698, 86, "Restart firmware", ("firmware_restart",) if ready else None, AMBER)


def readout(f, items):
    for i, (label, value, col) in enumerate(items):
        f.region(label)
        x = 88 + (i % 2) * 355
        y = 64 + (i // 2) * 138
        f.rect(x, y, 343, 126, CARD, 10)
        f.text(x + 14, y + 9, 312, 43, label, SUB, CARD)
        f.text(
            x + 14, y + 54, 312, 60, fit(value, 23), col, CARD, 1 if len(clean(value)) <= 16 else 0
        )


def info(f, c):
    s = c.s
    readout(
        f,
        [
            ("Scan model", s.model or "--", TEAL),
            ("Bed mesh", s.mesh_name or "--", FG),
            ("Homed axes", "".join(sorted(s.homed)).upper() or "None", FG),
            ("Light", "--" if s.light is None else "On" if s.light else "Off", AMBER),
            ("Filament", filament(s.fila), TEAL),
            ("Speed / flow", f"{s.speed}% / {s.flow}%", FG),
        ],
    )


def filament_info(f, c):
    s = c.s
    f.region("filament")
    f.rect(88, 64, 698, 247, CARD, 11)
    for i, (label, value) in enumerate(
        (
            ("Filament sensor", filament(s.fila)),
            ("Spoolman", f"Spool #{s.spool}" if s.spool else "No spool"),
            ("Remaining", f"{s.remaining_g:.1f} g" if s.remaining_g is not None else "--"),
        )
    ):
        f.text(106, 79 + 72 * i, 290, 65, label, SUB, CARD)
        f.text(
            398,
            79 + 72 * i,
            364,
            65,
            value,
            AMBER if i == 0 and s.fila is False else FG,
            CARD,
            1,
            2,
        )
    f.button(88, 323, 340, 143, "Extrude", go("extrude"), TEAL)
    f.button(440, 323, 346, 143, "Temperature", go("heat"), PINK)


def screen(f, c):
    f.region("display")
    f.rect(88, 64, 698, 224, CARD, 11)
    f.icon("light", 150, 145, AMBER, CARD)
    f.text(199, 99, 546, 90, f"Brightness {c.brightness}%", FG, CARD, 1)
    f.text(102, 197, 670, 58, "Resets when the screen restarts.", SUB, CARD, 0, 1)
    options(f, 88, 306, 698, 160, (20, 40, 60, 80, 100), "brightness", c.brightness, "%")


SCREENS.update(
    fans=fans,
    blower=blower,
    tune=tune,
    profiles=menu,
    macros=menu,
    objects=object_screen,
    mesh=mesh,
    system=system,
    info=info,
    filament=filament_info,
    screen=screen,
)
