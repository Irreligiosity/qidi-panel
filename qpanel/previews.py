"""Preview lookup, slicer metadata, a bounded cache and cancellable toolpath rendering."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import zlib
from dataclasses import replace
from pathlib import Path, PurePosixPath

from .machine import Blocked, Details, gcode_path, number, safe_path
from .moon import Unavailable
from .thumbnail import MAX_IMAGE, embedded, picture
from .toolpath import MAX_BYTES, MAX_PARTS, PreviewCancelled

SIZE = (314, 308)
BUDGET = 8200
CACHE_FORMAT = "qpanel-3"
MAX_CACHE = 12 * 1024 * 1024
MAX_ENTRY = 1_000_000


def local_path(root, name):
    if not root or not safe_path(name):
        return None
    root = Path(root).resolve()
    try:
        candidate = (root / name).resolve(strict=True)
        candidate.relative_to(root)
        if candidate.is_file():
            return candidate
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def same_file(path, f):
    if path is None:
        return False
    try:
        st = path.stat()
    except OSError:
        return False
    return (not f.size or st.st_size == f.size) and (
        not f.modified or abs(st.st_mtime - f.modified) < 1.05
    )


def paths(meta, f):
    out = []
    for t in meta.get("thumbnails") or []:
        if not isinstance(t, dict):
            continue
        name = t.get("thumbnail_path")
        if not name and safe_path(t.get("relative_path")):
            name = str(PurePosixPath(f.path).parent / t["relative_path"])
        if not safe_path(name) or not name.lower().endswith((".png", ".jpg", ".jpeg")):
            continue
        pixels = number(t.get("width")) * number(t.get("height"))
        if number(t.get("size")) <= MAX_IMAGE:
            out.append((pixels, name))
    return sorted(out, reverse=True)[:5]


def gcode_summary(path):
    """Look only at bounded header/footer chunks, chiefly for Orca layer counts."""
    if not path:
        return {}
    fields = {}
    with path.open("rb") as fp:
        data = fp.read(128 * 1024)
        size = path.stat().st_size
        if size > len(data):
            fp.seek(max(len(data), size - 128 * 1024))
            data += b"\n" + fp.read(128 * 1024)
    for line in data.splitlines():
        if not line.startswith(b";") or len(line) > 256:
            continue
        row = line[1:].strip().decode("ascii", "ignore")
        pair = re.split("[:=]", row, maxsplit=1)
        if len(pair) != 2:
            continue
        k, v = (s.strip() for s in pair)
        k = k.lower()
        key = {
            "layer_count": "layer_count",
            "total layer number": "layer_count",
            "max_z_height": "object_height",
            "layer_height": "layer_height",
            "filament_type": "filament_type",
            "filament used [g]": "filament_weight_total",
            "total filament used [g]": "filament_weight_total",
        }.get(k)
        if key:
            fields[key] = v
        if k in (
            "estimated printing time (normal mode)",
            "estimated printing time",
            "estimated print time",
        ):
            fields["estimated_time"] = sum(
                int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit]
                for n, unit in re.findall(r"(\d+)\s*([dhms])", v.lower())
            )
    return fields


def describe(f, m):
    h = number(m.get("object_height"))
    layer = number(m.get("layer_height"))
    n = int(number(m.get("layer_count") or m.get("total_layer")))
    if not n and h and layer > 0:
        n = 1 + max(0, round((h - number(m.get("first_layer_height"), layer)) / layer))
    material = m.get("filament_type") or ""
    if isinstance(material, list):
        material = ", ".join(str(x) for x in material[:3])
    return Details(
        f,
        max(0, int(number(m.get("estimated_time")))),
        number(m.get("filament_weight_total")),
        h,
        n,
        layer,
        str(material)[:60],
        loading=True,
    )


def dimensions(blob):
    if blob.startswith(b"\x89PNG") and len(blob) >= 24:
        return int.from_bytes(blob[16:20], "big") * int.from_bytes(blob[20:24], "big")
    return 1


def valid(im):
    if not isinstance(im, dict) or not isinstance(im.get("boxes"), list):
        return False
    w, h = im.get("w"), im.get("h")
    if any(type(v) is not int or not 1 <= v <= 512 for v in (w, h)):
        return False
    if not 0 < len(im["boxes"]) <= 16000:
        return False
    for row in im["boxes"]:
        if not isinstance(row, list) or len(row) != 5 or not all(type(v) is int for v in row):
            return False
        x, y, a, b, c = row
        if not (0 <= x < x + a <= w and 0 <= y < y + b <= h and 0 <= c <= 65535):
            return False
    return True


class Cache:
    def __init__(self, folder):
        self.folder = Path(folder) if folder else None

    def path(self, f):
        digest = hashlib.sha256(
            json.dumps([CACHE_FORMAT, SIZE, BUDGET, f.key], separators=(",", ":")).encode()
        ).hexdigest()
        return self.folder / (digest + ".qpt")

    def load(self, f):
        if not self.folder or not f.modified or not f.size:
            return None
        try:
            path = self.path(f)
            if path.stat().st_size > MAX_ENTRY:
                return None
            z = zlib.decompressobj()
            data = z.decompress(path.read_bytes(), MAX_ENTRY + 1)
            if not z.eof or len(data) > MAX_ENTRY:
                return None
            source, image = json.loads(data)
            if valid(image) and isinstance(source, str):
                return source[:24], image
        except (OSError, zlib.error, TypeError, KeyError, ValueError, RecursionError):
            pass
        return None

    def save(self, f, source, image):
        if not self.folder or not f.modified or not f.size or not valid(image):
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            path = self.path(f)
            data = json.dumps((source, image), separators=(",", ":")).encode()
            if len(data) > MAX_ENTRY:
                return
            tmp = path.with_suffix(".temp")
            tmp.write_bytes(zlib.compress(data, 3))
            tmp.replace(path)
            total = 0
            for file in sorted(
                self.folder.glob("*.qpt"), key=lambda f: f.stat().st_mtime, reverse=True
            ):
                total += file.stat().st_size
                if total > MAX_CACHE:
                    file.unlink(missing_ok=True)
        except OSError:
            pass


def projection(path, stop, *, parts=False):
    """Use a separate low-priority process so long files cannot delay taps."""
    if not path or not 0 < path.stat().st_size <= MAX_BYTES:
        return None
    mode = "--parts" if parts else "--toolpath"
    cmd = [sys.executable, "-B", "-m", "qpanel.previews", mode, str(path)]
    with subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=Path(__file__).resolve().parent.parent,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as proc:
        start = time.monotonic()
        try:
            while True:
                if stop():
                    raise PreviewCancelled()
                if time.monotonic() - start > 80:
                    return None
                try:
                    raw, _ = proc.communicate(timeout=0.12)
                    break
                except subprocess.TimeoutExpired:
                    pass
            if not proc.returncode and 0 < len(raw) <= MAX_ENTRY:
                img = json.loads(raw)
                if parts:
                    if (
                        isinstance(img, dict)
                        and len(img) <= MAX_PARTS
                        and all(
                            re.fullmatch(r"[A-Z0-9_.-]{1,240}", k)
                            and valid(v)
                            and v["w"] <= 264
                            and v["h"] <= 122
                            and len(v["boxes"]) <= 960
                            for k, v in img.items()
                        )
                    ):
                        return img
                elif valid(img):
                    return img
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                proc.kill()
    return None


class Previews:
    def __init__(self, api, root, cache, toolpath=True):
        self.api = api
        self.root = root
        self.cache = Cache(cache)
        self.toolpath = toolpath

    def parts(self, f, stop=lambda: False):
        """Never substitute the whole plate or a different file for a part."""
        if not self.toolpath or not gcode_path(f.path) or not (f.size > 0 and f.modified > 0):
            return {}
        path = local_path(self.root, f.path)
        if not path or not same_file(path, f) or stop():
            return {}
        before = path.stat()
        result = projection(path, stop, parts=True)
        after = path.stat()
        if (
            stop()
            or before.st_mtime_ns != after.st_mtime_ns
            or before.st_ino != after.st_ino
            or not same_file(path, f)
        ):
            return {}
        return result or {}

    def load(self, f, notify=lambda d: None, stop=lambda: False):
        if not gcode_path(f.path):
            return Details(f, source="Unsupported file")
        path = local_path(self.root, f.path)
        if path and not same_file(path, f):
            return Details(f, source="File has changed")
        try:
            meta = self.api.metadata(f)
        except (Unavailable, Blocked):
            meta = {}
        if stop():
            raise PreviewCancelled()
        desc = gcode_summary(path)
        desc.update((k, v) for k, v in meta.items() if v not in (None, "", 0))
        d = describe(f, desc)
        cached = self.cache.load(f)
        if cached:
            return replace(d, image=cached[1], source=cached[0], loading=False)
        notify(replace(d, source="Loading preview"))
        found = []
        if path:
            for data in embedded(path):
                if len(data) <= MAX_IMAGE:
                    found.append((dimensions(data), 0, "Slicer preview", data))
        rows = paths(meta, f)
        if not rows and not found:
            try:
                rows = paths(
                    {"thumbnails": self.api.get("/server/files/thumbnails", filename=f.path)}, f
                )
            except (Unavailable, TypeError):
                pass
        for pixels, name in rows:
            found.append((pixels, 1, "Moonraker preview", name))
        img = None
        source = "No image available"
        for _, remote, kind, data in sorted(found, key=lambda z: (-z[0], z[1])):
            if stop():
                raise PreviewCancelled()
            try:
                if remote:
                    candidate = local_path(self.root, data)
                    if candidate and candidate.stat().st_size <= MAX_IMAGE:
                        data = candidate.read_bytes()
                    else:
                        data = self.api.thumbnail(data)
                img = picture(data, SIZE, BUDGET)
                if not valid(img):
                    img = None
                    continue
                source = kind
                break
            except (ValueError, TypeError, IndexError, OSError, zlib.error, Unavailable):
                continue
        if img is None and self.toolpath and path:
            if stop():
                raise PreviewCancelled()
            notify(replace(d, source="Reading toolpath"))
            img = projection(path, stop)
            if img:
                source = "G-code projection"
        if stop():
            raise PreviewCancelled()
        if path and not same_file(path, f):
            return Details(f, source="File has changed")
        if img:
            self.cache.save(f, source, img)
        return replace(d, image=img, source=source, loading=False)


def part_models(path):
    from .toolpath import raster_points, segments
    from .thumbnail import fit_pixels

    groups = segments(path, split=True)
    budget = min(960, 22000 // max(1, len(groups)))
    images = {}
    for name, edges in groups.items():
        if len(edges) < 18:
            continue
        try:
            pixels = raster_points(edges, 174, elevated=True)
            model = fit_pixels(*pixels, (264, 122), budget)
            if valid(model) and len(model["boxes"]) <= budget:
                images[name] = model
        except (ValueError, ArithmeticError):
            continue
    return images


def render_one(path, parts=False):
    if hasattr(os, "nice"):
        os.nice(15)
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (65, 70))
        resource.setrlimit(resource.RLIMIT_AS, (192 * 1024**2, 192 * 1024**2))
    if parts:
        sys.stdout.write(json.dumps(part_models(path), separators=(",", ":")))
        return
    from .toolpath import project

    image = project(path, SIZE, BUDGET)
    if not valid(image):
        raise ValueError("Invalid preview")
    sys.stdout.write(json.dumps(image, separators=(",", ":")))


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("--toolpath", "--parts"):
        raise SystemExit(2)
    render_one(Path(sys.argv[2]), sys.argv[1] == "--parts")
