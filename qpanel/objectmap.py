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
from .thumbnail import _boxes, commands, expand, rgb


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


def mini(image, large=False):
    """Downsample a model to two shades so the UART can paint a whole plate."""
    w, h = image["w"], image["h"]
    scale = min(42 / w, 29 / h) if large else min(22 / w, 17 / h)
    nx, ny = max(1, round(w * scale)), max(1, round(h * scale))
    rows = [[-1] * nx for _ in range(ny)]
    for x, y, width, height, color in image["boxes"]:
        x1, x2 = round(x * nx / w), round((x + width) * nx / w)
        y1, y2 = round(y * ny / h), round((y + height) * ny / h)
        if x1 == x2 or y1 == y2:
            continue
        r, g, b = expand(color)
        for line in rows[y1:y2]:
            line[x1:x2] = [int(max(r, g, b) >= 145)] * (x2 - x1)
    boxes = _boxes(rows)
    if large and len(boxes) > 210:
        return mini(image)
    return (nx, ny, boxes) if 1 <= len(boxes) <= 210 else None


@lru_cache(maxsize=4)
def badge_slots(data):
    """Use icons only if the footprints and the number targets fit without overlaps."""
    if (
        len(data) > 12
        or len({r.name.upper() for r in data}) != len(data)
        or any(not re.fullmatch(r"[A-Za-z0-9_.-]{1,240}", r.name) for r in data)
    ):
        return ()
    slots, bounds = [], []
    for r in data:
        if not r.center or len(r.polygon) < 3:
            return ()
        x, y = r.center
        xs, ys = zip(*r.polygon)
        a, b, u, v = min(xs), min(ys), max(xs), max(ys)
        size = min(x - a, u - x, y - b, v - y, 54)
        if size < 22 or v > 410 or not inside(r.polygon, x, y):
            return ()
        bottom = v + 33
        if any(
            a <= right + 3 and u + 3 >= left and b <= base + 3 and bottom + 3 >= top
            for left, top, right, base in bounds
        ):
            return ()
        bounds.append((a, b, u, bottom))
        slots.append((size, v + 17))
    return tuple(slots)


def draw_icon(f, slot, index, region, icon, accent, selected, skipped, checking):
    size, baseline = slot
    x, y = region.center
    nx, ny, boxes = icon
    colors = (rgb(139, 88, 44), AMBER) if selected else (rgb(36, 133, 141), TEAL)
    if skipped or (selected and checking):
        colors = (rgb(126, 62, 67), RED)
    image = dict(w=nx, h=ny, boxes=[(a, b, w, h, colors[c]) for a, b, w, h, c in boxes])
    span = round(size * 1.53)
    for cmd in commands(image, x - span // 2, y - span // 2, span, span):
        f.add(cmd)
    badge = accent if selected else CARD
    f.rect(x - 18, baseline - 14, 36, 28, badge, 7)
    f.text(x - 16, baseline - 14, 32, 28, str(index + 1), RAIL if selected else FG, badge, 0, 1)
    if skipped:
        f.line(x - 14, y + 14, x + 14, y - 14, RED, 3)
    if not checking:
        f.hit((x - 21, baseline - 17, 42, 34), ("choose", index), "Part " + str(index + 1))


def detail_card(f, c, r, j, status, skipped, checking):
    images = c.part_images
    name = r.name.upper()
    image = (images or {}).get(name)
    if (
        not re.fullmatch(r"[A-Za-z0-9_.-]{1,240}", r.name)
        or sum(key.upper() == name for key in c.s.objects) != 1
    ):
        image = None
    poly = r.polygon
    source = (
        ("Model" if c.mode == "DEMO" else "G-code")
        if image
        else ("Loading" if images is None else "Outline" if len(poly) >= 3 else "")
    )
    lines = wrap(readable(r.name), 20, 3)
    height = 122 - max(0, len(lines) - 1) * 27
    top, bottom = 102, 102 + height
    f.region("object_header")
    f.rect(496, 64, 290, 38, CARD, 10)
    f.rect(496, 84, 290, 18, CARD)
    f.text(508, 67, 169, 33, f"Part {j + 1} / {len(c.s.objects)}", RED if checking else AMBER, CARD)
    f.text(681, 67, 92, 33, source, SUB, CARD, 0, 2)
    f.region("photo" if image else "part_outline")
    f.photo_zone = (496, top, 290, height)
    f.rect(*f.photo_zone, CARD)
    if image:
        f.photo = (
            (c.s.epoch, c.s.filename, r.name),
            "part",
            id(image),
            image,
            (509, top, 264, height),
        )
    elif len(poly) >= 3:
        xs, ys = zip(*poly)
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        scale = min(
            234 / max(max(xs) - min(xs), 0.01), (height - 12) / max(max(ys) - min(ys), 0.01)
        )
        points = tuple(
            (641 + round((x - cx) * scale), top + height // 2 - round((y - cy) * scale))
            for x, y in poly
        )
        shade(f, points, rgb(24, 79, 81))
        for a, b in zip(points[-1:] + points, points):
            f.line(*a, *b, TEAL, 2)
    else:
        f.text(
            507,
            top,
            268,
            height,
            "Reading paths" if images is None else "No part preview",
            SUB,
            CARD,
            0,
            1,
        )
    f.region("object_label")
    f.rect(496, bottom, 290, 290 - bottom, CARD, 10)
    f.rect(496, bottom, 290, 15, CARD)
    for i, line in enumerate(lines):
        f.text(506, bottom + 2 + i * 27, 270, 27, line, FG, CARD, 0, 1)
    f.text(505, 253, 272, 30, status, RED if checking or skipped else TEAL, CARD, 0, 1)


def bed(f, c, j, confirming=False):
    s = c.s
    data = layout(s.regions, s.upper)
    f.region(("bed", data))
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
    if not confirming:
        f.hit((88, 64, 396, 402), ("pick",), "Bed map")
    slots = badge_slots(data)
    if slots and (
        not all(r.name.upper() in c.part_icons for r in data)
        or sum(len(c.part_icons[r.name.upper()][2]) for r in data) > 530
    ):
        slots = ()
    # Selected footprint draws last, especially where outlines overlap.
    for i in [a for a in range(len(data)) if a != j] + [j]:
        r = data[i]
        if not r.center:
            continue
        x, y = r.center
        excluded = r.name in s.excluded
        accent = RED if excluded or (i == j and confirming) else AMBER if i == j else TEAL
        fill = rgb(76, 40, 47) if excluded else accent if i == j else rgb(24, 79, 81)
        if slots:
            f.region(("marker", i))
            fill = (
                rgb(64, 34, 43)
                if excluded or (i == j and confirming)
                else (rgb(63, 48, 36) if i == j else rgb(18, 46, 56))
            )
        poly = r.polygon
        if len(poly) >= 3 and (len(data) <= 48 or i == j):
            if len(data) <= 20 or i == j:
                shade(f, poly, fill)
            a, b = poly[-1]
            for u, v in poly:
                if abs(u - a) + abs(v - b) > 0:
                    f.line(a, b, u, v, accent, 2 if i == j or slots else 1)
                a, b = u, v
        if slots:
            draw_icon(
                f,
                slots[i],
                i,
                r,
                c.part_icons[r.name.upper()],
                accent,
                i == j,
                excluded,
                confirming,
            )
            continue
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
    allowed = not (locked or skipped or left <= 1 or s.objects.count(r.name) != 1) and bool(
        re.fullmatch(r"[A-Za-z0-9_.-]+", r.name)
    )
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
    detail_card(f, c, r, j, status, skipped, checking)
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
