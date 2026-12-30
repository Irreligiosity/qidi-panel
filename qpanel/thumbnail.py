"""Read preview images without executing slicer content. No printer writes."""

from __future__ import annotations

import base64
import binascii
import io
import math
import re
import struct
import zlib
from pathlib import Path

MAX_IMAGE = 4 * 1024 * 1024
MAX_PIXELS = 1_500_000
PNG = b"\x89PNG\r\n\x1a\n"

HEADER = re.compile(
    rb"^;\s*thumbnail(?:_(?:png|jpg|jpeg)|[ _](?:png|jpg))?\s+begin\s+(\d{1,4})x(\d{1,4})\s+(\d{1,8})",
    re.I,
)


def embedded(file, limit=5 * 1024 * 1024):
    """Orca/Prusa thumbnail blocks near the start of a G-code file."""
    remaining = limit
    images = []
    pending = None
    pixels = 0
    with Path(file).open("rb") as stream:
        while remaining > 0:
            line = stream.readline(min(remaining, MAX_IMAGE + 32))
            if not line:
                break
            remaining -= len(line)
            if pending is not None:
                if b" end" in line.lower() and b"thumbnail" in line.lower():
                    try:
                        blob = base64.b64decode(pending, validate=True)
                        if blob.startswith((PNG, b"\xff\xd8\xff")):
                            images.append((pixels, blob))
                    except (ValueError, binascii.Error):
                        pass
                    pending = None
                elif line.startswith(b";") and len(pending) < MAX_IMAGE:
                    pending.extend(line[1:].strip())
                else:
                    pending = None
                continue
            if line.startswith(b";"):
                m = HEADER.match(line)
                if m:
                    w, h, length = map(int, m.groups())
                    if 0 < w * h <= MAX_PIXELS and 0 < length < MAX_IMAGE:
                        pixels = w * h
                        pending = bytearray()
            elif line.startswith((b"G0 ", b"G1 ", b"M73 ", b"PRINT_START")):
                break
    return [b for _, b in sorted(images, key=lambda t: -t[0])]


def png_pixels(blob):
    """Portable PNG reader for noninterlaced 8-bit RGB/RGBA/gray and indexed PNG."""
    if len(blob) > MAX_IMAGE or not blob.startswith(PNG):
        raise ValueError("Bad PNG")
    p = 8
    data = bytearray()
    palette = b""
    transparency = b""
    mode = None
    while p + 12 <= len(blob):
        size, kind = struct.unpack_from(">I4s", blob, p)
        p += 8
        if p + size + 4 > len(blob):
            raise ValueError("Truncated PNG")
        raw = blob[p : p + size]
        p += size
        if binascii.crc32(raw, binascii.crc32(kind)) != struct.unpack_from(">I", blob, p)[0]:
            raise ValueError("PNG checksum")
        p += 4
        if kind == b"IHDR":
            if size != 13:
                raise ValueError("Bad IHDR")
            w, h, depth, mode, cm, filt, inter = struct.unpack(">IIBBBBB", raw)
            if not 0 < w * h <= MAX_PIXELS or max(w, h) > 2048 or cm or filt or inter:
                raise ValueError("Unsupported PNG")
            if depth != 8 and not (mode == 3 and depth in (1, 2, 4)):
                raise ValueError("PNG depth")
            n = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(mode)
            if not n:
                raise ValueError("PNG color type")
        if kind == b"IDAT":
            data.extend(raw)
        if kind == b"PLTE":
            palette = raw
        if kind == b"tRNS":
            transparency = raw
        if kind == b"IEND":
            break
    if mode is None:
        raise ValueError("Missing header")
    stride = (w * n * depth + 7) // 8
    dec = zlib.decompressobj()
    src = dec.decompress(data, (stride + 1) * h + 1)
    if len(src) != (stride + 1) * h or not dec.eof:
        raise ValueError("Unexpected PNG size")
    out = bytearray()
    prev = bytearray(stride)
    i = 0
    for _ in range(h):
        fl = src[i]
        i += 1
        if fl > 4:
            raise ValueError("Filter")
        row = bytearray(src[i : i + stride])
        i += stride
        if fl:
            for j in range(stride):
                a = row[j - n] if j >= n else 0
                b = prev[j]
                if fl == 1:
                    x = a
                elif fl == 2:
                    x = b
                elif fl == 3:
                    x = (a + b) // 2
                else:
                    c = prev[j - n] if j >= n else 0
                    pa = abs(b - c)
                    pb = abs(a - c)
                    pc = abs(a + b - 2 * c)
                    x = a if pa <= pb and pa <= pc else b if pb <= pc else c
                row[j] = (row[j] + x) & 255
        prev = row
        if mode == 6:
            out.extend(row)
            continue
        for x in range(w):
            k = x * n
            if mode == 2:
                r, g, b = row[k : k + 3]
                a = 0 if transparency == bytes((0, r, 0, g, 0, b)) else 255
            elif mode == 3:
                idx = (row[(x * depth) // 8] >> (8 - depth - (x * depth) % 8)) & ((1 << depth) - 1)
                r, g, b = palette[3 * idx : 3 * idx + 3]
                a = transparency[idx] if idx < len(transparency) else 255
            else:
                r = g = b = row[k]
                a = row[k + 1] if mode == 4 else 255
            out.extend((r, g, b, a))
    return w, h, bytes(out)


def decode(blob):
    if not 0 < len(blob) <= MAX_IMAGE:
        raise ValueError("Oversize preview")
    try:
        from PIL import Image
    except ImportError:
        return png_pixels(blob)
    with Image.open(io.BytesIO(blob), formats=("PNG", "JPEG")) as im:
        if im.width * im.height > MAX_PIXELS or max(im.size) > 2048:
            raise ValueError("Size limit")
        return im.width, im.height, im.convert("RGBA").tobytes()


def rgb(r, g, b):
    return (r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)


def expand(c):
    return ((c >> 11) * 255 // 31, ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31)


def _boxes(rows):
    """Merge equally colored horizontal runs vertically. Transparent = -1."""
    result = []
    prev = {}
    for y, row in enumerate(rows):
        x = 0
        cur = {}
        while x < len(row):
            c = row[x]
            left = x
            x += 1
            while x < len(row) and row[x] == c:
                x += 1
            if c == -1:
                continue
            key = (left, x, c)
            if key in prev:
                idx = prev[key]
                result[idx][3] += 1
            else:
                idx = len(result)
                result.append([left, y, x - left, 1, c])
            cur[key] = idx
        prev = cur
    return result


def _map(rows, budget):
    """Bound pathological high-detail images without an unbounded UART transfer."""
    original = rows
    h = len(rows)
    w = len(rows[0])
    while True:
        boxes = _boxes(rows)
        if len(boxes) <= budget or min(len(rows), len(rows[0])) <= 24:
            break
        scale = min(0.91, math.sqrt(budget / len(boxes)) * 0.98)
        nx = max(1, round(len(rows[0]) * scale))
        ny = max(1, round(len(rows) * scale))
        rows = [
            [
                original[min(h - 1, int((y + 0.5) * h / ny))][min(w - 1, int((x + 0.5) * w / nx))]
                for x in range(nx)
            ]
            for y in range(ny)
        ]
    boxes.sort(key=lambda b: -b[2] * b[3])
    return dict(w=len(rows[0]), h=len(rows), boxes=boxes)


MODEL_BG = rgb(24, 34, 46)


def _bounds(src, w, h):
    """Ignore a solid matte and the transparent margins in slicer thumbnails."""
    corners = [src[i : i + 4] for i in (0, 4 * (w - 1), 4 * w * (h - 1), 4 * (w * h - 1))]
    bg = corners[0] if len(set(corners)) == 1 and corners[0][3] == 255 else b""
    buf = bytearray(src)
    left = w
    top = h
    right = bottom = 0
    hist = [0] * 256
    for i in range(0, len(buf), 4):
        if bg and src[i : i + 4] == bg:
            buf[i + 3] = 0
        if buf[i + 3] < 20:
            continue
        y, x = divmod(i // 4, w)
        if x < left:
            left = x
        if y < top:
            top = y
        if x >= right:
            right = x + 1
        if y >= bottom:
            bottom = y + 1
        hist[max(buf[i], buf[i + 1], buf[i + 2])] += 1
    if left >= right or top >= bottom:
        raise ValueError("No model pixels")
    # Keep the shadows legible on a backlit dark panel, especially black PETG.
    remain = sum(hist) * 0.995
    peak = 0
    for value, freq in enumerate(hist):
        peak = value
        remain -= freq
        if remain <= 0:
            break
    if peak < 125:
        lut = bytes(min(255, round(27 + v * 176 / max(peak, 32))) for v in range(256))
        for c in (0, 1, 2):
            buf[c::4] = buf[c::4].translate(lut)
    return bytes(buf), (left, top, right, bottom)


def _portable_fit(src, w, crop, nx, ny, matte):
    left, top, right, bottom = crop
    scale_x = (right - left) / nx
    scale_y = (bottom - top) / ny

    def weights(i, offset, stop, scale):
        p = max(offset, min(stop - 1, offset + (i + 0.5) * scale - 0.5))
        a = int(p)
        return a, min(stop - 1, a + 1), p - a

    columns = [weights(x, left, right, scale_x) for x in range(nx)]
    out = bytearray()
    for y in range(ny):
        y1, y2, dy = weights(y, top, bottom, scale_y)
        for x1, x2, dx in columns:
            r = g = b = a = 0.0
            for p, z in (
                ((y1 * w + x1) * 4, (1 - dy) * (1 - dx)),
                ((y1 * w + x2) * 4, (1 - dy) * dx),
                ((y2 * w + x1) * 4, dy * (1 - dx)),
                ((y2 * w + x2) * 4, dy * dx),
            ):
                s = src[p + 3] * z / 255
                a += s
                r += src[p] * s
                g += src[p + 1] * s
                b += src[p + 2] * s
            out.extend(
                (
                    round(r + (1 - a) * matte[0]),
                    round(g + (1 - a) * matte[1]),
                    round(b + (1 - a) * matte[2]),
                )
            )
    return bytes(out)


def picture(blob, size=300, budget=8200, background=MODEL_BG):
    """Crop in source coordinates and resample to actual screen pixels once."""
    w, h, src = decode(blob)
    return fit_pixels(w, h, src, size, budget, background)


def fit_pixels(w, h, src, size, budget, background=MODEL_BG):
    src, crop = _bounds(src, w, h)
    sw = crop[2] - crop[0]
    sh = crop[3] - crop[1]
    sx, sy = (size, size) if isinstance(size, int) else size
    ratio = min(sx / sw, sy / sh)
    nx = max(1, round(sw * ratio))
    ny = max(1, round(sh * ratio))
    bg = expand(background)
    try:
        from PIL import Image
    except ImportError:
        Image = None
    if Image:
        raw = Image.frombytes("RGBA", (w, h), src).crop(crop)
        resample = getattr(Image, "Resampling", Image)
        scaled = raw.resize((nx, ny), resample.BOX if ratio < 0.67 else resample.BILINEAR)
        flat = Image.new("RGB", (nx, ny), bg)
        flat.paste(scaled, mask=scaled.getchannel("A"))
        buf = flat.tobytes()
    else:
        buf = _portable_fit(src, w, crop, nx, ny, bg)
    # Use the unquantized matte to keep edges shaded, with no background fill.
    matte = bytes(bg)
    mask = [buf[i : i + 3] != matte for i in range(0, len(buf), 3)]
    for ncol in (36, 24, 16, 10):
        if Image:
            quant = flat.quantize(colors=ncol, method=0, dither=0)
            pal = quant.getpalette()
            colors = [rgb(*pal[i : i + 3]) for i in range(0, len(pal), 3)]
            vals = [
                colors[k] if show and colors[k] != background else -1
                for k, show in zip(quant.tobytes(), mask)
            ]
        else:
            step = {36: 9, 24: 12, 16: 17, 10: 26}[ncol]
            lut = bytes(min(255, round(i / step) * step) for i in range(256))
            vals = [
                rgb(lut[buf[i]], lut[buf[i + 1]], lut[buf[i + 2]]) if m else -1
                for i, m in zip(range(0, len(buf), 3), mask)
            ]
        rows = [vals[j : j + nx] for j in range(0, len(vals), nx)]
        boxes = _boxes(rows)
        if len(boxes) <= budget:
            break
    if len(boxes) > budget:
        return _map(rows, budget)
    # Draw the silhouette first and refine it, avoiding a slow top-to-bottom wipe.
    boxes.sort(key=lambda b: -b[2] * b[3])
    return dict(w=nx, h=ny, boxes=boxes)


def commands(image, x, y, w, h):
    """Fit in an arbitrary display rectangle; all output is solid-color drawing."""
    if not image:
        return
    nx, ny = image["w"], image["h"]
    scale = min(w / nx, h / ny)
    ox = x + (w - round(scale * nx)) // 2
    oy = y + (h - round(scale * ny)) // 2
    for u, v, a, b, col in image["boxes"]:
        x0 = round(scale * u)
        x1 = round(scale * (u + a))
        y0 = round(scale * v)
        y1 = round(scale * (v + b))
        if x1 > x0 and y1 > y0:
            yield f"fill {ox + x0},{oy + y0},{x1 - x0},{y1 - y0},{col}"
