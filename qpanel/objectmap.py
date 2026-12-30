"""Select an individual Klipper object by its labelled bed footprint."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import lru_cache

from .art import (
    AMBER,
    BG,
    CARD,
    FG,
    RAIL,
    RED,
    RULE,
    SUB,
    TEAL,
    wrap,
)
from .thumbnail import rgb


@dataclass(frozen=True)
class Region:
    name: str
    center: tuple
    polygon: tuple


def pair(v):
    try:
        if len(v) != 2:
            return ()
        x, y = map(float, v)
        if all(math.isfinite(p) and abs(p) < 1500 for p in (x, y)):
            return x, y
    except (TypeError, ValueError, OverflowError):
        pass
    return ()


def regions(items):
    result = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"]:
            continue
        pts = item.get("polygon")
        if not isinstance(pts, list) or len(pts) > 8192:
            pts = []
        poly = tuple(p for p in map(pair, pts) if p)
        center = pair(item.get("center"))
        if not center and poly:
            center = tuple(sum(k) / len(k) for k in zip(*poly))
        if len(poly) > 96:
            poly = poly[:: math.ceil(len(poly) / 96)]
        result.append(Region(item["name"], center, poly))
    return tuple(result)


def readable(name):
    match = re.match(r"^(.*?)(?:\.stl|\.3mf|\.obj)?_id_(\d+)_copy_(\d+)$", name, re.I)
    name = match[1] if match else name
    text = name.replace("_", " ")
    return text.title() if text.isupper() else text


def inside(polygon, x, y):
    odd = False
    if len(polygon) < 3:
        return False
    a, b = polygon[-1]
    for u, v in polygon:
        if (v > y) != (b > y) and x < (a - u) * (y - v) / (b - v) + u:
            odd = not odd
        a, b = u, v
    return odd


@lru_cache(maxsize=6)
def layout(items, upper):
    # Regular X-Plus 3 plate. Ignore the negative homing travel on the side.
    width, height = upper[:2]
    if not (0 < width <= 1000 and 0 < height <= 1000):
        width = height = 280
    scale = 364 / max(width, height)

    def point(p):
        x, y = p
        return (
            104 + round(max(0, min(width, x)) * scale),
            81 + round(max(0, min(height, height - y)) * scale),
        )

    output = []
    for r in items:
        if not r.center or not (0 <= r.center[0] <= width and 0 <= r.center[1] <= height):
            output.append(Region(r.name, (), ()))
        else:
            poly = tuple(dict.fromkeys(point(p) for p in r.polygon))
            output.append(Region(r.name, point(r.center), poly))
    return tuple(output)


def pick(items, upper, x, y, previous=None):
    """A tap selects only. Overlapping hulls cycle on repeated taps."""
    candidates = []
    for i, r in enumerate(layout(items, upper)):
        if not r.center:
            continue
        dist = math.hypot(r.center[0] - x, r.center[1] - y)
        if inside(r.polygon, x, y):
            candidates.append((0, dist, i))
        elif dist <= 22:
            candidates.append((1, dist, i))
    if not candidates:
        return None
    candidates.sort()
    matches = [i for score, _, i in candidates if score == candidates[0][0]]
    if previous in matches:
        return matches[(matches.index(previous) + 1) % len(matches)]
    return matches[0]


def shade(f, poly, color):
    # Scan bands stay inside the bed, including outlines with concave corners.
    top = min(y for _, y in poly)
    bottom = max(y for _, y in poly)
    for y in range(top, bottom, 3):
        row = y + 1
        crossings = []
        a, b = poly[-1]
        for u, v in poly:
            if (b > row) != (v > row):
                crossings.append(round(u + (row - v) * (a - u) / (b - v)))
            a, b = u, v
        crossings.sort()
        for i in range(1, len(crossings), 2):
            f.rect(crossings[i - 1], y, crossings[i] - crossings[i - 1], min(3, bottom - y), color)


def bed(f, c, j, confirming=False):
    s = c.s
    data = layout(s.regions, s.upper)
    f.region("bed")
    f.rect(88, 64, 396, 402, CARD, 11)
    f.rect(102, 79, 369, 369, BG)
    for i in range(11):
        d = round(364 * i / 10)
        f.line(104 + d, 81, 104 + d, 445, RULE)
        f.line(104, 81 + d, 468, 81 + d, RULE)
    if not any(r.center for r in data):
        f.rect(111, 209, 349, 101, CARD)
        f.text(114, 211, 343, 49, "No bed coordinates", SUB, CARD, 0, 1)
        f.text(114, 258, 343, 49, "Use Prev and Next", FG, CARD, 0, 1)
    # Selected footprint draws last, especially where outlines overlap.
    for i in [a for a in range(len(data)) if a != j] + [j]:
        r = data[i]
        if not r.center:
            continue
        x, y = r.center
        excluded = r.name in s.excluded
        accent = RED if excluded or (i == j and confirming) else AMBER if i == j else TEAL
        fill = rgb(76, 40, 47) if excluded else accent if i == j else rgb(24, 79, 81)
        poly = r.polygon
        if len(poly) >= 3 and (len(data) <= 48 or i == j):
            if len(data) <= 20 or i == j:
                shade(f, poly, fill)
            a, b = poly[-1]
            for u, v in poly:
                if abs(u - a) + abs(v - b) > 0:
                    f.line(a, b, u, v, accent, 2 if i == j else 1)
                a, b = u, v
        if len(data) > 30 and i != j:
            f.dot(x, y, 4, accent)
            continue
        if i == j:
            f.dot(x, y, 16, accent)
        else:
            f.dot(x, y, 14, fill)
        label = str(i + 1)
        w = len(label) * 13 + 2
        f.text(
            x - w // 2,
            y - 13,
            w,
            27,
            label,
            RAIL if i == j else FG,
            accent if i == j else fill,
            0,
            1,
        )
        if excluded:
            f.line(x - 12, y + 12, x + 12, y - 12, RED, 3)
    if not confirming:
        f.hit((88, 64, 396, 402), ("pick",), "Bed map")


def object_screen(f, c):
    s = c.s
    items = s.regions
    checking = c.confirm is not None
    if not items:
        f.region("no_objects")
        f.text(93, 176, 686, 69, "No objects reported", SUB, BG, 1, 1)
        f.button(182, 315, 500, 90, "Back", ("back",), TEAL)
        return
    j = c.selected(s)
    r = items[j]
    bed(f, c, j, checking)
    skipped = r.name in s.excluded
    left = len(set(s.objects) - set(s.excluded))
    locked = not c.enabled or not s.ready or not s.working or "EXCLUDE_OBJECT" not in s.capabilities
    allowed = not (locked or skipped or left <= 1) and bool(
        re.fullmatch(r"[A-Za-z0-9_.-]+", r.name)
    )
    f.region("object_label")
    f.rect(496, 64, 290, 226, CARD, 10)
    f.text(503, 72, 276, 48, f"Part {j + 1} / {len(items)}", RED if checking else AMBER, CARD, 1, 1)
    lines = wrap(readable(r.name), 20, 3)
    for i, line in enumerate(lines):
        f.text(506, 122 + i * 35, 270, 35, line, FG, CARD, 0, 1)
    status = (
        "Skip this part?"
        if checking
        else "Skipped"
        if skipped
        else "Last part"
        if left <= 1
        else "View only"
        if locked
        else "Printing now"
        if s.current_object == r.name
        else "Selected"
        if allowed
        else "Name unsupported"
    )
    f.text(505, 237, 272, 42, status, RED if checking or skipped else TEAL, CARD, 0, 1)
    f.region("object_controls")
    if checking:
        f.button(496, 383, 290, 83, "Go back", ("back",))
        f.button(
            496,
            300,
            290,
            73,
            "Skip part " + str(j + 1),
            ("yes",) if allowed and r.name == c.confirm.action.key else None,
            base=RED,
        )
    else:
        f.button(
            496,
            300,
            140,
            73,
            "< Prev",
            ("choose", (j - 1) % len(items)) if len(items) > 1 else None,
        )
        f.button(
            646,
            300,
            140,
            73,
            "Next >",
            ("choose", (j + 1) % len(items)) if len(items) > 1 else None,
        )
        f.button(
            496, 383, 290, 83, "Skip object", ("exclude", r.name) if allowed else None, base=AMBER
        )
