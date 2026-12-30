"""Render the exact drawing stream to a software display for layout tests.
Text uses a local approximation of the two fonts in the QIDI firmware.
"""

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from qpanel.link import wire
from qpanel.thumbnail import expand


@lru_cache(maxsize=8)
def font(fid):
    # Pillow supplies a scalable default face. No system-specific font paths.
    return ImageFont.load_default(size=[22, 30][fid])


class Display:
    def __init__(self):
        self.im = Image.new("RGB", (800, 480))
        self.d = ImageDraw.Draw(self.im)
        self.warnings = []
        self.count = 0
        self.nbytes = 0

    def paint(self, items):
        for cmd in items:
            wire(cmd)
            self.count += 1
            self.nbytes += len(cmd) + 3
            op, _, args = cmd.partition(" ")
            if op == "xstr":
                vals = args.split(",", 10)
                x, y, w, h, f, t, b, horiz, vert, sta = map(int, vals[:10])
                message = vals[-1][1:-1]
                if sta == 1:
                    self.d.rectangle([x, y, x + w - 1, y + h - 1], fill=expand(b))
                if not message:
                    continue
                ft = font(f)
                left, top, right, bottom = self.d.textbbox((0, 0), message, font=ft)
                tw = right - left
                th = bottom - top
                if tw > w + 2 or th > h + 1:
                    self.warnings.append((message, tw, w, th, h))
                dx = (0, (w - tw) // 2, w - tw)[horiz]
                dy = (0, (h - th) // 2, h - th)[vert]
                self.d.text((x + dx - left, y + dy - top), message, font=ft, fill=expand(t))
                continue
            values = list(map(int, args.split(",")))
            c = expand(values[-1])
            if op == "cls":
                self.d.rectangle((0, 0, 799, 479), fill=c)
            elif op == "fill":
                x, y, w, h = values[:4]
                assert 0 <= x < x + w <= 800 and 0 <= y < y + h <= 480, (op, values)
                self.d.rectangle([x, y, x + w - 1, y + h - 1], fill=c)
            elif op in ("cir", "cirs"):
                x, y, r = values[:3]
                self.d.ellipse(
                    [x - r, y - r, x + r, y + r], outline=c, fill=c if op == "cirs" else None
                )
            elif op == "draw":
                self.d.rectangle(values[:4], outline=c)
            elif op == "line":
                self.d.line(values[:4], fill=c)
            else:
                raise ValueError(op)
        return self

    def save(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.im.save(path)
        return path
