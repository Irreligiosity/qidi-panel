"""Build a reproducible package containing only the runtime and installer."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

from qpanel import __version__
from .manager import RUNTIME_FILES

BASE = Path(__file__).resolve().parent.parent


def build(folder=None):
    directory = Path(folder) if folder else BASE / "dist"
    directory.mkdir(parents=True, exist_ok=True)
    payload = {}
    for name in RUNTIME_FILES:
        file = BASE / name
        if file.is_symlink() or file.resolve() != file:
            raise ValueError("Unexpected source link")
        payload[name] = file.read_bytes().replace(b"\r\n", b"\n")
    payload["__main__.py"] = b"from deploy.manager import main\nmain()\n"
    for name, data in payload.items():
        compile(data, name, "exec")
    manifest = {path: hashlib.sha256(data).hexdigest() for path, data in payload.items()}
    payload["manifest.json"] = json.dumps(
        {"files": manifest, "version": __version__}, sort_keys=True, separators=(",", ":")
    ).encode()
    target = directory / "qidi-panel.pyz"
    tmp = target.with_suffix(".part")
    with zipfile.ZipFile(tmp, "w") as z:
        for path, data in sorted(payload.items()):
            zi = zipfile.ZipInfo(path, date_time=(2026, 1, 1, 0, 0, 0))
            zi.create_system = 3
            zi.external_attr = 0o100644 << 16
            z.writestr(zi, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    tmp.replace(target)
    sha = hashlib.sha256(target.read_bytes()).hexdigest()
    (directory / "qidi-panel.pyz.sha256").write_bytes((sha + "  qidi-panel.pyz\n").encode())
    return target, sha


if __name__ == "__main__":
    path, digest = build()
    print(f"QIDI Panel {__version__}  {path.stat().st_size} bytes  sha256 {digest}")
