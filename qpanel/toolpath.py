"""A bounded isometric fallback for files with no slicer picture.
Reads local text only. Nothing in a G-code file is sent to the printer.
"""

from __future__ import annotations

import math
import re
from array import array
from pathlib import Path

from .thumbnail import MODEL_BG, fit_pixels

NUM = re.compile(rb"([XYZEFIJKR])\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))", re.I)
SHELL = (b"outer wall", b"external perimeter", b"overhang wall", b"wall-outer", b"outer perimeter")
TOP = (b"top surface", b"top solid", b"skin", b"bridge", b"bottom surface", b"solid surface")
OMIT = (
    b"custom",
    b"brim",
    b"skirt",
    b"support",
    b"prime",
    b"wipe",
    b"purge",
    b"travel",
    b"raft",
    b"ironing",
)
MAX_BYTES = 135 * 1024 * 1024
MAX_EDGES = 225000


class PreviewCancelled(Exception):
    pass


# Use explicit per-layer boundaries. A definition, comment, filename or numeric
# position on the bed never establishes which toolpath belongs to a part.
OBJECT = re.compile(rb"EXCLUDE_OBJECT_(START|END)(?:\s+NAME=([A-Za-z0-9_.-]{1,240}))?", re.I)
MAX_PARTS = 48


def segments(path, stop=lambda: False, *, split=False):
    """XYZ walls and surfaces, mm. Retain curves and positive extrusion moves."""
    path = Path(path)
    if not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError("Outside preview size range")
    with path.open("rb") as f:
        head = f.read(131072)
        levels = re.search(rb";\s*(?:total layer number:|LAYER_COUNT:)\s*(\d+)", head, re.I)
        count = int(levels[1]) if levels else 1
        if count > 200000:
            raise ValueError("Implausible layer count")
        sample = max(1, math.ceil(count / 240))
        layered = b";LAYER_CHANGE" in head or b";LAYER:" in head
        role = 0 if layered else 1
        f.seek(0)
        x = y = z = e = 0.0
        rel = False
        erel = False
        layer = -1
        points = array("f")
        spare = array("f")
        step = 1
        active = None
        names = {}
        spelling = {}
        owners = bytearray()
        backups = bytearray()

        def edge(x0, y0, x1, y1, z, role):
            if split and active is None:
                return
            if x1 == x0 and y1 == y0:
                return
            if max(abs(x0), abs(y0), abs(x1), abs(y1), abs(z)) > 2000:
                return
            if role < 0 or (role == 1 and layer % sample and layer != count - 1):
                return
            if role:
                dest = points
            elif len(spare) < 72000:
                dest = spare
            else:
                return
            dest.extend((x0, y0, x1, y1, z, role))
            if split:
                (owners if role else backups).append(names[active])

        for idx, line in enumerate(iter(lambda: f.readline(8192), b"")):
            if not idx % 4096 and stop():
                raise PreviewCancelled()
            if split:
                if len(line) == 8192 and not line.endswith(b"\n"):
                    if not line.lstrip().startswith(b";"):
                        raise ValueError("Overlong input line")
                    # Some slicers store a whole preview in one long comment.
                    while line and not line.endswith(b"\n"):
                        if stop():
                            raise PreviewCancelled()
                        line = f.readline(8192)
                    continue
                line = line.lstrip()
                if line[:15].upper().startswith(b"EXCLUDE_OBJECT_"):
                    marker = line.partition(b";")[0].strip()
                    if marker.upper().startswith(b"EXCLUDE_OBJECT_DEFINE "):
                        if b"RESET=" in marker.upper() or active is not None:
                            raise ValueError("Changing object definitions")
                        continue
                    match = OBJECT.fullmatch(marker)
                    if not match:
                        raise ValueError("Unrecognized object boundary")
                    name = match[2].decode("ascii").upper() if match[2] else None
                    if match[1].upper() == b"START":
                        if active is not None or not name:
                            raise ValueError("Nested or unnamed object")
                        if spelling.setdefault(name, match[2]) != match[2]:
                            raise ValueError("Ambiguous object name")
                        active = name
                        names.setdefault(name, len(names))
                        if len(names) > MAX_PARTS:
                            raise ValueError("Too many part previews")
                    else:
                        if active is None or (name and active != name):
                            raise ValueError("Mismatched object end")
                        active = None
                    continue
            if line.startswith((b";LAYER_CHANGE", b";LAYER:")):
                layer += 1
                role = 1
                continue
            if line.startswith((b";TYPE:", b";FEATURE:")):
                what = line.partition(b":")[2].strip().lower()
                role = (
                    1
                    if what.startswith(SHELL)
                    else 2
                    if what.startswith(TOP)
                    else -1
                    if what.startswith(OMIT)
                    else 0
                )
                continue
            if not line.startswith((b"G", b"M")):
                continue
            command = line.split(b";", 1)[0].strip().split(None, 1)
            if not command:
                continue
            cmd = command[0]
            if cmd == b"G90":
                rel = False
                continue
            if cmd == b"G91":
                rel = True
                continue
            if cmd == b"M82":
                erel = False
                continue
            if cmd == b"M83":
                erel = True
                continue
            if cmd not in (b"G0", b"G1", b"G2", b"G3", b"G92") or len(command) != 2:
                continue
            body = command[1]
            if b"E" not in body and not any(t in body for t in (b"X", b"Y", b"Z")):
                continue
            a = {k.upper(): float(v) for k, v in NUM.findall(body)}
            if cmd == b"G92":
                x = a.get(b"X", x)
                y = a.get(b"Y", y)
                z = a.get(b"Z", z)
                e = a.get(b"E", e)
                continue
            oldx, oldy = x, y
            x = x + a.get(b"X", 0) if rel else a.get(b"X", x)
            y = y + a.get(b"Y", 0) if rel else a.get(b"Y", y)
            z = z + a.get(b"Z", 0) if rel else a.get(b"Z", z)
            de = a.get(b"E", 0.0) if erel else a.get(b"E", e) - e
            e = e + de if erel else a.get(b"E", e)
            if de <= 0 or role < 0 or (layered and layer < 0):
                continue
            if role == 0 and len(spare) >= 72000:
                continue
            if len(points) >= MAX_EDGES * 6:
                # Keep a uniform selection of previous edges if detail is extreme.
                compact = array("f")
                for k in range(0, len(points), 12):
                    compact.extend(points[k : k + 6])
                points = compact
                if split:
                    owners = owners[::2]
                step *= 2
            if step > 1 and idx % step:
                continue
            if cmd in (b"G2", b"G3") and (b"I" in a or b"J" in a):
                cx = oldx + a.get(b"I", 0)
                cy = oldy + a.get(b"J", 0)
                radius = math.hypot(oldx - cx, oldy - cy)
                if not 0.001 < radius < 1000:
                    continue
                phi = math.atan2(oldy - cy, oldx - cx)
                delta = (math.atan2(y - cy, x - cx) - phi) % (2 * math.pi)
                if cmd == b"G2":
                    delta -= 2 * math.pi
                elif delta < 1e-7:
                    delta = 2 * math.pi
                parts = min(80, max(2, math.ceil(abs(delta) * math.sqrt(radius / 0.5))))
                for k in range(1, parts):
                    ang = phi + delta * k / parts
                    xx = cx + radius * math.cos(ang)
                    yy = cy + radius * math.sin(ang)
                    edge(oldx, oldy, xx, yy, z, role)
                    oldx, oldy = xx, yy
            edge(oldx, oldy, x, y, z, role)
        if split:
            if active is not None:
                raise ValueError("Unclosed object")
            # Compact the shared edge buffer only once for the whole plate.
            bins = [array("f") for _ in names]
            for data, ids in ((points, owners), (spare, backups)):
                missing = {i for i, group in enumerate(bins) if not group}
                for k, index in enumerate(ids):
                    if index in missing:
                        bins[index].extend(data[6 * k : 6 * k + 6])
            return {key: bins[i] for key, i in names.items() if bins[i]}
        if len(points) < 6:
            points = spare
        if not points:
            raise ValueError("No usable extrusion paths")
        return points


def raster(path, size=320, stop=lambda: False):
    """Project extrusions with a depth buffer and direction-based face shading."""
    return raster_points(segments(path, stop), size, stop)


def raster_points(points, size, stop=lambda: False, *, elevated=False):
    co = 0.828
    si = 0.561
    # With small individual parts, look down further to reveal holes and recesses.
    tilt, lift = (0.66, 0.7513) if elevated else (0.48, 0.877)
    xx, yy, zz = points[::6] + points[2::6], points[1::6] + points[3::6], points[4::6]
    x0, x1 = min(xx), max(xx)
    y0, y1 = min(yy), max(yy)
    z0, z1 = min(zz), max(zz)
    dx = x1 - x0
    dy = y1 - y0
    dz = z1 - z0
    cx = (x0 + x1) * 0.5
    cy = (y0 + y1) * 0.5
    cz = (z0 + z1) * 0.5
    scale = (size - 12) / max(co * dx + si * dy, tilt * (si * dx + co * dy) + lift * dz, 0.1)
    radius = min(4, max(1, int(scale * 0.32 + 0.5)))
    depth = array("f", [-1e9]) * (size * size)
    light = bytearray(size * size)
    middle = (size - 1) * 0.5
    passes = 0
    for k in range(0, len(points), 6):
        if not k % 6144 and stop():
            raise PreviewCancelled()
        a, b, c, d, z, s = points[k : k + 6]
        a -= cx
        b -= cy
        c -= cx
        d -= cy
        z -= cz
        u0 = middle + scale * (co * a + si * b)
        u1 = middle + scale * (co * c + si * d)
        h0 = si * a - co * b
        h1 = si * c - co * d
        v0 = middle + scale * (tilt * h0 - lift * z)
        v1 = middle + scale * (tilt * h1 - lift * z)
        d0 = lift * h0 + tilt * z
        d1 = lift * h1 + tilt * z
        n = max(1, min(3 * size, math.ceil(max(abs(u1 - u0), abs(v1 - v0)))))
        passes += n
        if passes > 8000000:
            break
        if s == 2 and z > -0.47 * dz:
            shade = 223
        else:
            # Flip the normal toward the camera so mirrored perimeter winding is OK.
            along = u1 - u0
            toward = scale * (h1 - h0)
            side = (-toward if along >= 0 else toward) / (math.hypot(along, toward) or 1)
            shade = round(135 - 54 * side + 22 * abs(along) / (math.hypot(along, toward) or 1))
        du = (u1 - u0) / n
        dv = (v1 - v0) / n
        dd = (d1 - d0) / n
        for j in range(n + 1):
            u = int(u0 + j * du + 0.5)
            v = int(v0 + j * dv + 0.5)
            q = d0 + j * dd
            if not (0 <= u < size and 0 <= v < size):
                continue
            m = v * size + u
            if q >= depth[m]:
                depth[m] = q
                light[m] = shade
    # Close just the sub-pixel gaps between adjacent layers.
    rings = min(3, max(radius, round(dz * scale / 380)))
    for _ in range(rings):
        before = light[:]
        zbuf = depth[:]
        for m in range(size + 1, len(light) - size - 1):
            if before[m] or m % size in (0, size - 1):
                continue
            neighbors = (m + size, m - 1, m + 1, m - size)
            v = max(neighbors, key=zbuf.__getitem__)
            if before[v]:
                light[m] = before[v]
                depth[m] = zbuf[v]
    pixels = bytearray(size * size * 4)
    for m, brightness in enumerate(light):
        if not brightness:
            continue
        if size <= m < len(light) - size:
            if not light[m - size]:
                brightness = min(246, brightness + 30)
            if not light[m + size]:
                brightness = max(68, brightness - 21)
        pixels[4 * m : 4 * m + 4] = bytes(
            (max(33, brightness - 62), min(242, brightness + 10), min(255, brightness + 30), 255)
        )
    return size, size, bytes(pixels)


def project(path, size=288, budget=7800, stop=lambda: False):
    return fit_pixels(*raster(path, 328, stop), size, budget, MODEL_BG)
