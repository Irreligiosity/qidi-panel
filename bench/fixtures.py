"""Procedural plates and thumbnails. No print files or on-disk inputs."""

import math
import struct
import zlib
from functools import lru_cache


def footprint_plate(index):
    if index == 0:
        return [(140, 140, 92)]
    if index == 1:
        return [(40 + 50 * i, y, 20) for y in (185, 95) for i in range(5)]
    if index == 3:
        return [(87, 202, 55), (208, 202, 34), (153, 71, 40)]
    return [(82, 140, 48), (198, 140, 48)]


def footprints(index):
    items = []
    for i, (x, y, radius) in enumerate(footprint_plate(index)):
        theta = [k * math.tau / 24 for k in range(24)]
        items.append(
            {
                "name": ("Turbine_wheel", "Spacer", "Guide_roller")[i]
                if index == 3
                else ("Wheel", "Spacer", "Roller")[index] + "_" + str(i + 1),
                "center": [x, y],
                "polygon": [[x + radius * math.cos(a), y + radius * math.sin(a)] for a in theta],
            }
        )
    return items


def _chunk(name, data):
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def _face(index, x, y, height):
    """An oblique view of fluted rings, with a chamfer and a through hole."""
    dx, dy = x, y / 0.74
    radius = math.hypot(dx, dy)
    hole = (0.18, 0.52, 0.31)[index]
    angle = math.atan2(dy, dx)
    if radius <= 1:
        if radius < hole:
            if dx * dx + (dy - height / 0.74) ** 2 < hole**2 and dy > 0:
                return 0
            if dy > 0 and math.sqrt(hole**2 - dx**2) + dy > height / 0.74:
                return 0
            return 0.30 + 0.10 * dx
        if radius < hole + 0.038 or radius > 0.963:
            return 0.88 - 0.24 * math.sin(angle + 0.68)
        if index == 0:
            if 0.34 < radius < 0.87:
                phase = ((angle + 0.85 * radius) * 16 / math.tau) % 1
                if phase < 0.18:
                    return 0.20
                return 0.55 + 0.24 * phase - 0.17 * math.cos(angle + 0.4)
            if 0.305 < radius < 0.34 or 0.87 <= radius < 0.9:
                return 0.38
        return 0.85 - 0.09 * (x + y)
    if dy > 0 and abs(dx) < 1 and dy - height / 0.74 <= math.sqrt(1 - dx**2):
        return 0.48 - 0.22 * dx + 0.04 * math.sin(2 * angle)
    return 0


@lru_cache(maxsize=8)
def sample_png(index, single=False):
    side = 320
    rgba = bytearray(side * side * 4)
    plate = [(140, 140, 92)] if single else footprint_plate(index)
    for i, (x, y, radius) in enumerate(plate):
        shape = i if index == 3 else index
        ink = ((68, 207, 239), (254, 167, 71), (97, 224, 177))[shape]
        height = (0.32, 0.45, 0.58)[shape]
        scale = 1.45 if single else (1.57, 1.08, 1.40, 1.02)[index]
        r = radius * scale
        cx = side / 2 + (x - 140) * scale
        cy = side / 2 - (y - 140) * scale - height * r / 2
        for row in range(int(cy - 0.74 * r), int(cy + (0.74 + height) * r) + 1):
            for col in range(int(cx - r), int(cx + r) + 1):
                light = _face(shape, (col - cx) / r, (row - cy) / r, height)
                if light:
                    pos = 4 * (side * row + col)
                    rgba[pos : pos + 4] = bytes([min(255, round(c * light)) for c in ink] + [255])
    rows = b"".join(b"\0" + rgba[i : i + side * 4] for i in range(0, len(rgba), side * 4))
    header = struct.pack(">2I5B", side, side, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(rows))
        + _chunk(b"IEND", b"")
    )
