"""Image decoding, no-picture fallback, and cache corruption tests."""

from __future__ import annotations

import base64
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from bench.fixtures import sample_png
from qpanel.link import wire
from qpanel.machine import File
from qpanel.moon import Unavailable
from qpanel.previews import Cache, Previews, paths, projection, valid
from qpanel.thumbnail import (
    commands,
    decode,
    embedded,
    picture,
    png_pixels,
)
from qpanel.toolpath import PreviewCancelled, segments

FIXTURE = b"""; total layer number: 2
; max_z_height: 0.4
G90
M83
;LAYER_CHANGE
;TYPE:Outer wall
G0 X2 Y2 Z0.2
G1 X32 E1
G1 Y32 E1
G1 X2 E1
G1 Y2 E1
;LAYER_CHANGE
G0 Z0.4
G3 X32 Y2 I15 J0 E1
G1 Y32 E1
G1 X2 E1
G1 Y2 E1
; filament_type = ASA
; layer_height = 0.2
; total filament used [g] = 2.50
; estimated printing time (normal mode) = 15m 00s
"""


class Empty:
    def metadata(self, f):
        return {}

    def get(self, *args, **kw):
        raise Unavailable("No thumbnail")


class Pictures(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "gear.gcode"

    def file(self):
        stat = self.path.stat()
        return File(self.path.name, stat.st_size, stat.st_mtime)

    def test_png_portable(self):
        for index in range(3):
            data = sample_png(index)
            self.assertEqual(png_pixels(data), decode(data))
            with patch.dict(sys.modules, {"PIL": None}):
                preview = picture(data, (314, 308))
            self.assertTrue(valid(preview))
            self.assertGreater(max(preview["w"], preview["h"]), 282)
            self.assertLessEqual(len(preview["boxes"]), 8200)
            for c in commands(preview, 99, 76, 314, 308):
                wire(c)
            self.assertRaises(ValueError, png_pixels, data[:-15])

    def test_thumbnail_block(self):
        blob = sample_png(0)
        b64 = base64.b64encode(blob)
        header = b"; thumbnail begin 320x320 " + str(len(b64)).encode()
        self.path.write_bytes(
            header
            + b"\n"
            + b"".join(b"; " + b64[i : i + 76] + b"\n" for i in range(0, len(b64), 76))
            + b"; thumbnail end\n"
            + FIXTURE
        )
        self.assertEqual(embedded(self.path), [blob])
        out = Previews(Empty(), self.root, None).load(self.file())
        self.assertEqual(out.source, "Slicer preview")
        self.assertTrue(valid(out.image))

    def test_invalid_and_oversize_png_blocks(self):
        for header, payload in (
            (b"320x320", b"!!!"),
            (b"4096x4096", base64.b64encode(sample_png(1))),
        ):
            self.path.write_bytes(
                b"; thumbnail begin " + header + b" 64\n; " + payload + b"\n; thumbnail end\n"
            )
            self.assertEqual(embedded(self.path), [])
        raw = sample_png(0)
        self.assertRaises(ValueError, png_pixels, raw[:20])
        self.assertRaises(ValueError, png_pixels, raw[:8] + b"\xff" * 32 + raw[40:])

    def test_projection_and_cache(self):
        self.path.write_bytes(FIXTURE)
        f = self.file()
        cache = self.root / "cache"
        pr = Previews(Empty(), self.root, cache)
        result = pr.load(f)
        self.assertEqual(result.source, "G-code projection")
        self.assertEqual(
            (result.layers, result.height, result.material, result.filament_g, result.duration),
            (2, 0.4, "ASA", 2.50, 900),
        )
        self.assertTrue(valid(result.image))
        with patch(
            "qpanel.previews.projection", side_effect=AssertionError("unexpected second pass")
        ):
            self.assertEqual(pr.load(f).image, result.image)
        cached = Cache(cache)
        cached.path(f).write_bytes(
            zlib.compress(b'["bad", {"boxes":[[100,2,3,4,5]],"w":10,"h":10}]')
        )
        self.assertIsNone(cached.load(f))
        self.path.write_bytes(b"G28\n")
        self.assertEqual(pr.load(f).source, "File has changed")
        self.assertRaises(ValueError, segments, self.path)

    def test_cancel_and_unknown(self):
        self.path.write_bytes(FIXTURE)
        self.assertRaises(PreviewCancelled, segments, self.path, lambda: True)
        self.assertRaises(PreviewCancelled, projection, self.path, lambda: True)
        self.assertEqual(
            paths(
                {"thumbnails": [dict(relative_path=".thumbs/part.png", width=280, height=280)]},
                File("sub/job.gcode"),
            ),
            [(78400, "sub/.thumbs/part.png")],
        )
        self.assertFalse(valid({"w": 10, "h": 10, "boxes": [[0, 0, 10, 12, 0]]}))
        self.assertFalse(valid({"w": 10, "h": 10, "boxes": [[0, 0, 9, 9, 65536]]}))
