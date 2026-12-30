"""Offline test objects. No print file, printer, serial port or network required."""

from dataclasses import replace
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from qpanel.backend import MoonBackend, worker
from qpanel.machine import File
from qpanel.moon import LocalAPI
from qpanel.previews import Previews, part_models, valid
from qpanel.toolpath import PreviewCancelled, segments


def plate(layers=14):
    """A short bushing and a tall L bracket. Deliberately interleave their layers."""
    rows = [
        "; artificial paths",
        "G90",
        "M83",
        "EXCLUDE_OBJECT_DEFINE NAME=Bushing",
        "EXCLUDE_OBJECT_DEFINE NAME=Bracket",
    ]
    for n in range(layers):
        rows.extend([";LAYER_CHANGE", ";TYPE:Outer wall", f"G0 Z{(n + 1) * 0.25}"])
        # An unrelated path outside both markers must not appear on either part.
        rows.extend(["G0 X5 Y5", "G1 X270 E0.1"])
        if n < 36:
            rows.append("EXCLUDE_OBJECT_START NAME=Bushing")
            for radius in (22, 11):
                rows.append(f"G0 X{80 + radius} Y180")
                rows.append(f"G3 X{80 + radius} Y180 I{-radius} J0 E0.8")
            if n == 35:
                rows.append(";TYPE:Top surface")
                for radius in [11 + 0.4 * i for i in range(1, 28)]:
                    rows.extend(
                        [f"G0 X{80 + radius} Y180", f"G3 X{80 + radius} Y180 I{-radius} J0 E0.8"]
                    )
            rows.append("EXCLUDE_OBJECT_END NAME=Bushing")
        rows.extend(
            [
                ";TYPE:Outer wall",
                "EXCLUDE_OBJECT_START NAME=Bracket ; part two",
                "G0 X150 Y60",
                "G1 X210 E0.2",
                "G1 Y71 E0.2",
                "G1 X161 E0.2",
                "G1 Y112 E0.2",
                "G1 X150 E0.2",
                "G1 Y60 E0.2",
            ]
        )
        if n == layers - 1:
            rows.append(";TYPE:Top surface")
            for i in [k * 0.4 for k in range(1, 28)]:
                rows.extend(
                    [f"G0 X150 Y{60 + i}", "G1 X210 E0.2", f"G0 X{150 + i} Y71", "G1 Y112 E0.2"]
                )
        rows.append("EXCLUDE_OBJECT_END")
    return ("\n".join(rows) + "\n").encode("ascii")


class Models(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "plate.gcode"
        self.path.write_bytes(plate())
        info = self.path.stat()
        self.file = File(self.path.name, info.st_size, info.st_mtime)
        self.client = Previews(None, self.root, None)

    def test_arc_and_wall_isolation(self):
        data = segments(self.path, split=True)
        self.assertEqual(set(data), {"BUSHING", "BRACKET"})
        self.assertLess(max(data["BUSHING"][::6]), 110)
        self.assertGreater(min(data["BRACKET"][::6]), 140)
        self.assertEqual(len(set(data["BRACKET"][4::6])), 14)
        self.assertRaises(PreviewCancelled, segments, self.path, lambda: True, split=True)

    def test_named_parts_and_long_thumbnail(self):
        self.path.write_bytes(b";" + b"X" * 22000 + b"\n" + plate())
        images = part_models(self.path)
        self.assertEqual(set(images), {"BUSHING", "BRACKET"})
        self.assertNotEqual(images["BUSHING"], images["BRACKET"])
        self.assertTrue(all(valid(pic) and len(pic["boxes"]) <= 960 for pic in images.values()))

    def test_modal_positions_across_markers(self):
        self.path.write_bytes(
            b"G90\nM82\nG0 X11 Y16 Z3\nG92 E27\nEXCLUDE_OBJECT_START NAME=P\n"
            b"G91\nG1 X5 E28\nG1 Y7 E29\nG1 X-5 E30\nEXCLUDE_OBJECT_END\n"
        )
        self.assertEqual(
            list(segments(self.path, split=True)["P"][:12]),
            [11, 16, 16, 16, 3, 1, 16, 16, 16, 23, 3, 1],
        )

    def test_no_guess_for_ambiguous_or_missing_boundaries(self):
        self.path.write_bytes(b";EXCLUDE_OBJECT_START NAME=Fake\nG1 X20 E1\n")
        self.assertEqual(part_models(self.path), {})
        start = b"EXCLUDE_OBJECT_START NAME=A\n"
        for bad in [
            start,
            start + start,
            start + b"EXCLUDE_OBJECT_END NAME=B\n",
            start + b"EXCLUDE_OBJECT_END\nEXCLUDE_OBJECT_START NAME=a\nEXCLUDE_OBJECT_END\n",
            start + b"EXCLUDE_OBJECT_DEFINE RESET=1\nEXCLUDE_OBJECT_END\n",
            b"EXCLUDE_OBJECT_START NAME=A OTHER=B\n",
            b"".join(b"EXCLUDE_OBJECT_START NAME=P%d\nEXCLUDE_OBJECT_END\n" % i for i in range(49)),
        ]:
            self.path.write_bytes(bad)
            self.assertRaises(ValueError, segments, self.path, split=True)

    def test_file_guard(self):
        f = self.file
        disabled = Previews(None, self.root, None, toolpath=False)
        with patch(
            "qpanel.previews.projection", side_effect=AssertionError("No rendering expected")
        ):
            self.assertEqual(disabled.parts(f), {})
            for changed in [
                File(f.path),
                replace(f, size=f.size + 1),
                replace(f, path="../plate.gcode"),
                replace(f, modified=f.modified - 5),
                replace(f, path="plate.bgcode"),
            ]:
                self.assertEqual(self.client.parts(changed), {})

        def rewrite(*args, **kwargs):
            self.path.write_bytes(b"; replaced")
            return {"OLD": {}}

        with patch("qpanel.previews.projection", side_effect=rewrite):
            self.assertEqual(self.client.parts(f), {})

    def test_replacement_job_cancels_old_request(self):
        backend = MoonBackend(LocalAPI(), self.root, None)
        loaded = threading.Event()
        release = threading.Event()
        calls = []
        cancelled = []

        def load(f, stop):
            calls.append(f)
            if len(calls) == 1:
                loaded.set()
                release.wait(3)
                cancelled.append(stop())
                return {"OLD": {}}
            return {"NEW": {}}

        backend.previews.parts = load
        backend._threads = [worker("test", backend._render)]
        self.addCleanup(backend.close)
        self.assertIsNone(backend.part_previews(self.file, 1))
        self.assertTrue(loaded.wait(4))
        self.assertIsNone(backend.part_previews(self.file, 2))
        release.set()
        until = time.monotonic() + 4
        data = None
        while data is None and time.monotonic() < until:
            time.sleep(0.01)
            data = backend.part_previews(self.file, 2)
        self.assertEqual(data, {"NEW": {}})
        self.assertIs(data, backend.part_previews(self.file, 2))
        self.assertEqual(len(calls), 2)
        self.assertEqual(cancelled, [True])
        backend.detach()
        self.assertEqual(backend._part_result, (None, {}))


class Process(unittest.TestCase):
    def test_real_preview_worker(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "isolated.gcode"
            path.write_bytes(plate(68))
            info = path.stat()
            f = File(path.name, info.st_size, info.st_mtime)
            results = Previews(None, root, None).parts(f)
            self.assertEqual(set(results), {"BUSHING", "BRACKET"})
            self.assertTrue(all(valid(pic) for pic in results.values()))
