"""Native 800 x 480 widgets for the two fonts on the stock TJC panel."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .thumbnail import MODEL_BG, rgb

BG = rgb(14, 21, 30)
RAIL = rgb(9, 15, 22)
CARD = MODEL_BG
TILE = rgb(31, 44, 58)
ON = rgb(38, 65, 76)
RULE = rgb(49, 65, 81)
FG = rgb(241, 247, 252)
SUB = rgb(173, 192, 211)
DIM = rgb(109, 132, 151)
TEAL = rgb(74, 226, 199)
AMBER = rgb(255, 186, 100)
PINK = rgb(250, 132, 151)
BLUE = rgb(102, 185, 255)
LILAC = rgb(192, 160, 255)
RED = rgb(255, 105, 108)
DANGER = rgb(76, 32, 43)
HEAT = (AMBER, BLUE, LILAC)


def clean(text):
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^ A-Za-z0-9._+=<>#%&$@?!:(),*~/|^-]", " ", text).split())


def fit(text, limit):
    text = clean(text)
    if len(text) <= limit:
        return text
    if limit < 4:
        return text[:limit]
    return text[: limit - 2].rstrip() + ".."


def wrap(text, limit, rows):
    text = clean(text)
    result = []
    while text and len(result) < rows - 1 and len(text) > limit:
        ix = text.rfind(" ", 0, limit + 1)
        if ix < limit // 2:
            ix = limit
        result.append(text[:ix].rstrip())
        text = text[ix:].lstrip()
    if text:
        result.append(fit(text, limit))
    return result


@dataclass(frozen=True)
class Hit:
    box: tuple
    event: tuple
    label: str

    def has(self, x, y):
        a, b, w, h = self.box
        return a <= x < a + w and b <= y < b + h


class Frame:
    """Each named region paints its own background and may update independently."""

    def __init__(self, screen):
        self.screen = screen
        self.parts = {}
        self.hits = []
        self.photo = None
        self.photo_zone = (88, 64, 336, 333)
        self.cuts = []
        self.region("base")
        self.add(f"cls {BG}")

    def region(self, name):
        if name in self.parts:
            raise ValueError("Duplicate region " + str(name))
        self.commands = self.parts[name] = []

    def add(self, command):
        self.commands.append(command)

    def hit(self, box, event, label):
        if event:
            self.hits.append(Hit(tuple(box), event, label))

    def find(self, x, y):
        return next((hit for hit in reversed(self.hits) if hit.has(x, y)), None)

    def keeps_photo(self, prior):
        return bool(
            self.photo
            and prior
            and prior.photo
            and self.photo[:3] == prior.photo[:3]
            and self.photo[4] == prior.photo[4]
            and self.photo_zone == prior.photo_zone
        )

    def delta(self, prior=None):
        reset = (
            prior is None or prior.screen != self.screen or self.parts.keys() != prior.parts.keys()
        )
        if reset and self.keeps_photo(prior):
            # Preserve queued artwork during job/preview and picker/confirm transitions.
            x, y, w, h = self.photo_zone
            clear = [
                f"fill 0,0,800,{y},{BG}",
                f"fill 0,{y},{x},{h},{BG}",
                f"fill {x + w},{y},{800 - x - w},{h},{BG}",
                f"fill 0,{y + h},800,{480 - y - h},{BG}",
            ]
            return clear + [
                cmd
                for key, items in self.parts.items()
                if key not in ("base", "photo")
                for cmd in items
            ], True
        return [
            cmd
            for key, items in self.parts.items()
            if reset or prior.parts.get(key) != items
            for cmd in items
        ], reset

    def rect(self, x, y, w, h, color, r=0):
        if w < 1 or h < 1:
            return
        r = min(r, (w - 1) // 2, (h - 1) // 2)
        if r > 0:
            for u in (x + r, x + w - r - 1):
                for v in (y + r, y + h - r - 1):
                    self.dot(u, v, r, color)
            self.rect(x + r, y, w - 2 * r, h, color)
            self.rect(x, y + r, w, h - 2 * r, color)
        else:
            self.add(f"fill {x},{y},{w},{h},{color}")

    def dot(self, x, y, r, color, solid=True):
        self.add(f"{'cirs' if solid else 'cir'} {x},{y},{r},{color}")

    def line(self, x, y, u, v, col, t=1):
        for d in range(-(t // 2), t - t // 2):
            a, b = (0, d) if abs(x - u) >= abs(y - v) else (d, 0)
            self.add(f"line {x + a},{y + b},{u + a},{v + b},{col}")

    def text(self, x, y, w, h, text, fg=FG, bg=CARD, f=0, align=0):
        limit = max(1, w // (18 if f else 13))
        msg = fit(text, limit)
        if msg != clean(text):
            self.cuts.append((text, msg))
        if msg:
            self.add(f'xstr {x},{y},{w},{h},{f},{fg},{bg},{align},1,1,"{msg}"')
        else:
            self.rect(x, y, w, h, bg)

    def button(
        self, x, y, w, h, title, event, accent=None, base=TILE, f=0, align=1, fg=None, icon=None
    ):
        color = base if event else CARD
        fg = (
            (fg if fg is not None else (RAIL if color in (TEAL, AMBER, RED, BLUE, LILAC) else FG))
            if event
            else DIM
        )
        self.rect(x, y, w, h, color, 9)
        pad = 12 if align == 0 else 6
        yoff = 0
        if icon:
            self.icon(icon, x + w // 2, y + int(h * 0.33), accent or fg, color)
            yoff = int(h * 0.51)
        self.text(
            x + pad,
            y + 4 + yoff,
            w - 2 * pad,
            h - 8 - yoff - (4 if accent else 0),
            title,
            fg,
            color,
            f,
            align,
        )
        if accent:
            self.rect(x + 15, y + h - 5, w - 30, 4, accent if event else RULE)
        self.hit((x, y, w, h), event, str(title))

    def icon(self, name, x, y, fg=FG, bg=CARD):
        """Stroke icons. Coordinates are relative to the centre of a 48px square."""

        def ln(a, b, c, d, t=3, col=fg):
            self.line(x + a, y + b, x + c, y + d, col, t)

        def chain(*p, t=3, col=fg):
            for src, dst in zip(p, p[1:]):
                ln(*src, *dst, t, col)

        def box(a, b, w, h, c=fg):
            self.rect(x + a, y + b, w, h, c)

        def dot(a, b, r, c=fg):
            self.dot(x + a, y + b, r, c)

        def ring(a, b, r, t=3):
            dot(a, b, r)
            dot(a, b, r - t, bg)

        if name == "back":
            chain((-4, -14), (-18, 0), (-4, 14), t=4)
            ln(-17, 0, 17, 0, 4)
        elif name == "home":
            chain((-19, -1), (0, -18), (19, -1), t=4)
            chain((-13, -5), (-13, 15), (-4, 15), (-4, 4), (4, 4), (4, 15), (13, 15), (13, -5))
        elif name == "light":
            ring(0, -3, 11)
            ln(-4, 11, 4, 11)
            ln(-2, 16, 2, 16)
            for a, b, c, d in [
                (-20, -3, -16, -3),
                (16, -3, 20, -3),
                (-15, -17, -12, -14),
                (12, -14, 15, -17),
                (0, -22, 0, -18),
                (-15, 11, -12, 8),
                (12, 8, 15, 11),
            ]:
                ln(a, b, c, d, 2)
        elif name == "stop":
            p = [
                (-8, -19),
                (8, -19),
                (19, -8),
                (19, 8),
                (8, 19),
                (-8, 19),
                (-19, 8),
                (-19, -8),
                (-8, -19),
            ]
            chain(*p, t=4)
            box(-7, -7, 15, 15)
        elif name == "tune":
            for j, u in enumerate((-8, 8, -3)):
                v = (j - 1) * 13
                ln(-18, v, 18, v, 3)
                ring(u, v, 6, 3)
        elif name == "move":
            for a in (-1, 1):
                ln(0, a * 7, 0, a * 21, 3)
                ln(a * 7, 0, a * 21, 0, 3)
                chain((-7, a * 14), (0, a * 21), (7, a * 14))
                chain((a * 14, -7), (a * 21, 0), (a * 14, 7))
            dot(0, 0, 4)
        elif name == "heat":
            ring(0, 12, 9)
            dot(0, -14, 6)
            box(-6, -14, 13, 21)
            dot(0, -14, 3, bg)
            box(-3, -14, 7, 23, bg)
            dot(0, 12, 4)
            ln(0, 11, 0, -6)
            for v in (-14, -7, 0):
                ln(11, v, 16 if v != -7 else 14, v, 2)
        elif name == "extrude":
            ring(6, -4, 15, 3)
            ring(6, -4, 8, 3)
            dot(6, -4, 2)
            chain((6, -18), (-9, -18), (-15, -12), (-15, 12))
            chain((-21, 6), (-15, 13), (-9, 6))
            ln(-5, 18, 18, 18)
        elif name == "more":
            for a in (-16, 3):
                for b in (-16, 3):
                    box(a, b, 14, 14)
                    box(a + 3, b + 3, 8, 8, bg)
        elif name == "print":
            chain((-13, -4), (-13, -17), (13, -17), (13, -4))
            chain((-12, 9), (-19, 9), (-19, -5), (19, -5), (19, 9), (12, 9))
            box(-12, 3, 25, 16)
            box(-9, 6, 19, 10, bg)
            dot(12, 0, 1)
        elif name == "nozzle":
            box(-12, -14, 25, 4)
            box(-9, -8, 19, 4)
            box(-12, -2, 25, 7)
            chain((-8, 7), (-3, 12), (3, 12), (8, 7))
            dot(0, 17, 2)
        elif name == "bed":
            box(-16, 9, 33, 4)
            for dx in (-9, 0, 9):
                chain((dx, 5), (dx + 2, 0), (dx - 2, -6), (dx, -12), t=2)
        elif name == "chamber":
            chain((0, -16), (14, -9), (14, 8), (0, 16), (-14, 8), (-14, -9), (0, -16))
            chain((-14, -9), (0, -1), (14, -9), t=2)
            ln(0, -1, 0, 15, 2)
        elif name == "mesh":
            for n in (-1, 0, 1):
                ln(-10 - 6 * n, -5 + 6 * n, 10 - 6 * n, 5 + 6 * n, 2)
                ln(-6 + 10 * n, 6 + 5 * n, 6 + 10 * n, -6 + 5 * n, 2)
        elif name == "clock":
            ring(0, 0, 15)
            chain((0, -9), (0, 1), (7, 5))
        elif name == "check":
            chain((-15, 1), (-4, 13), (17, -11), t=5)
        else:
            raise KeyError(name)
