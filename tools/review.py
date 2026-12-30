"""Local publication checks. Never transmit files or print matching text.

Use from a clean, dedicated checkout. This complements manual review and
Gitleaks. It cannot establish provenance, find every secret or inspect pixels.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import stat
import struct
import subprocess
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIST = ROOT / "tools/release-files.txt"
RULES = {
    "local path": r"(?i)(?:\b[a-z]:[/\\]|/(?:Users|home)/[\w.-]+[/\\]|\\\\[a-z0-9_-]+\\|OneDrive[/\\])",
    "network address": r"(?i)(?:\b(?:\d{1,3}\.){3}\d{1,3}\b|\b(?:[a-f0-9]{2}[:-]){5}[a-f0-9]{2}\b|\b(?:[a-f0-9]{1,4}:){3,})",
    "local domain": r"(?i)\b[\w-]+\.(?:lan|home\.arpa|localdomain|internal|local)\b(?![_\w])",
    "email": r"(?i)[\w.+-]+@[\w.-]+\.[a-z]{2,}\b",
    "identifier": r"(?i)\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b",
    "key material": r"-----BEGIN [\w ]*PRIVATE KEY-----|(?:ssh-rsa|ssh-ed25519) AAAA",
    "private setting": r"""(?i)\b(?:ssid|serial_number|hostname|password|bearer|api[_-]?key|token|secret)\b["']?\s*[:=]\s*["'][^'"\n]{3,}["']""",
    "encoded data": r"[0-9a-zA-Z_+/=~-]{96,}",
    "Git LFS pointer": r"(?m)^version https://git-lfs[.]github",
    "format controls": r"[\x00-\x08\x0b\x0c\x0e-\x1f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]",
}
PUBLIC = {
    "github.com",
    "www.klipper3d.org",
    "moonraker.readthedocs.io",
    "wiki.tjc1688.com",
    "dotcolon.net",
    "docs.python.org",
    "www.tcl-lang.org",
    "www.openssh.com",
    "spdx.org",
    "choosealicense.com",
    "docs.github.com",
    "docs.armbian.com",
    "www.gnu.org",
}
PNG = b"\x89PNG\r\n\x1a\n"
MAX_FILE = 2 * 1024 * 1024


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def git(*args):
    return subprocess.run(
        ["git", "--no-pager", *args], cwd=ROOT, stdout=subprocess.PIPE, check=True
    ).stdout


def check_text(name, data):
    if name == "LICENSE":
        # Exact unmodified GPLv3 text. Only this file may use the FSF domain.
        require(
            hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()
            == "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986",
            "License text changed",
        )
    # This exact systemd instance is a service name. It contains no contact data.
    text = data.decode("utf-8").replace('"serial-getty@ttyS1.service"', '"serial console unit"')
    for label, pattern in RULES.items():
        found = re.search(pattern, text)
        if found:
            line = text.count("\n", 0, found.start()) + 1
            raise ValueError(f"{name}, line {line}, review {label}")
    for url in re.finditer(r"https?://([a-z0-9.-]+)(?=[/?# )>\n]|$)", text, flags=re.I):
        domain = url[1].lower()
        require(
            domain in PUBLIC or (name == "LICENSE" and domain == "fsf.org"),
            f"{name}, unreviewed URL domain",
        )


def check_picture(data):
    require(data.startswith(PNG), "Invalid PNG signature")
    cursor = 8
    kinds = []
    stream = bytearray()
    while cursor < len(data):
        size, kind = struct.unpack_from(">I4s", data, cursor)
        end = cursor + 8 + size
        require(end + 4 <= len(data), "Short PNG chunk")
        payload = data[cursor + 8 : end]
        require(zlib.crc32(kind + payload) == int.from_bytes(data[end : end + 4], "big"), "PNG CRC")
        kinds.append(kind)
        if kind == b"IHDR":
            require(
                payload == struct.pack(">2I5B", 800, 480, 8, 2, 0, 0, 0), "Unexpected PNG format"
            )
        elif kind == b"IDAT":
            stream.extend(payload)
        else:
            require(
                kind == b"IEND" and not size and end + 4 == len(data),
                "PNG metadata or trailing bytes",
            )
        cursor = end + 4
    require(kinds == [b"IHDR"] + [b"IDAT"] * (len(kinds) - 2) + [b"IEND"], "PNG order")
    z = zlib.decompressobj()
    amount = 480 * (1 + 3 * 800)
    require(
        len(z.decompress(stream, amount + 1)) == amount and z.eof and not z.unused_data,
        "PNG payload",
    )


def check_blob(name, data):
    require(len(data) <= MAX_FILE, "Oversize file")
    if name.endswith(".png"):
        check_picture(data)
    else:
        require(not zipfile.is_zipfile(io.BytesIO(data)), "Unexpected embedded archive")
        check_text(name, data)


def canonical(name, data):
    return data if name.endswith(".png") else data.replace(b"\r\n", b"\n")


def checkout():
    entries = LIST.read_text(encoding="utf8").splitlines()
    allowed = set(entries)
    require(entries == sorted(allowed), "Release list must be sorted and unique")
    actual = set()
    for top, dirs, files in os.walk(ROOT):
        if Path(top) == ROOT and ".git" in dirs:
            dirs.remove(".git")
        for name in dirs + files:
            p = Path(top) / name
            require(
                not p.is_symlink() and not getattr(p, "is_junction", lambda: False)(),
                "Unexpected link",
            )
        for name in files:
            p = Path(top) / name
            require(p.is_file() and p.stat().st_size <= MAX_FILE, "Unexpected file type or size")
            actual.add(p.relative_to(ROOT).as_posix())
    require(
        actual == allowed,
        f"Unexpected or missing files ({len(actual ^ allowed)}). Check ignored files too",
    )
    result = {}
    for name in sorted(allowed):
        check_text("filename", name.encode())
        data = (ROOT / name).read_bytes()
        check_blob(name, data)
        result[name] = canonical(name, data)
    print(
        "Checkout reviewed",
        len(result),
        "files including",
        sum(n.endswith(".png") for n in allowed),
        "PNGs",
    )
    return result


def history(files):
    require(
        Path(git("rev-parse", "--show-toplevel").decode().strip()).resolve() == ROOT,
        "Wrong repository",
    )
    require(
        git("rev-parse", "--is-shallow-repository").strip() == b"false", "Full history required"
    )
    require(not git("replace", "-l").strip(), "Git object replacements present")
    staged = git("ls-files", "--stage", "-z").split(b"\0")[:-1]
    seen = set()
    for line in staged:
        meta, name = line.decode().split("\t", 1)
        mode, oid, stage = meta.split()
        require(
            mode == "100644" and stage == "0" and name in files, "Unexpected staged file or mode"
        )
        require(
            git("cat-file", "blob", oid) == files[name], "Staged content differs from working copy"
        )
        seen.add(name)
    require(seen == set(files), "Stage the exact reviewed files")
    git("diff", "--cached", "--check")
    git("diff", "--exit-code")
    check_text("ref names", git("for-each-ref", "--format=%(refname)"))
    objects = git(
        "cat-file", "--batch-all-objects", "--batch-check=%(objectname) %(objecttype) %(objectsize)"
    )
    counts = {}
    for row in objects.decode().splitlines():
        oid, kind, size = row.split()
        require(int(size) <= MAX_FILE, "Large object in local Git database")
        counts[kind] = counts.get(kind, 0) + 1
        if kind == "tree":
            for entry in git("ls-tree", "-z", oid).split(b"\0")[:-1]:
                meta, path = entry.split(b"\t", 1)
                require(meta.split()[0] in (b"040000", b"100644"), "Unexpected tree entry")
                check_text("historical path", path)
        elif kind == "blob":
            data = git("cat-file", kind, oid)
            label = "historical.png" if data.startswith(PNG) else "historical blob"
            check_blob("LICENSE" if data == files.get("LICENSE") else label, data)
        elif kind in ("commit", "tag"):
            # Keep contact details out of diagnostics. Review public identities separately.
            raw = git("cat-file", kind, oid)
            check_text(
                kind, re.sub(rb"(?m)^((?:author|committer|tagger) [^<\n]+) <[^>\n]+>", rb"\1", raw)
            )
        else:
            raise ValueError("Unexpected Git object")
    print(
        "Index matches. Local Git objects",
        counts,
        "reachable commits",
        int(git("rev-list", "--all", "--count")),
    )


def bundle_bytes(files, runtime=False):
    """Pack exactly the reviewed files. Stable ZipInfo also excludes arbitrary metadata."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as z:
        for name, data in sorted(files.items()):
            if name.endswith(".cmd"):
                data = data.replace(b"\n", b"\r\n")
            entry = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            if runtime:
                z.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
            else:
                z.writestr(entry, data)
    return output.getvalue()


def archive(path, files):
    """No nested archives are allowed, even if a container has a misleading name."""
    runtime = {
        name: data
        for name, data in files.items()
        if name.startswith("qpanel/") or name in ("deploy/__init__.py", "deploy/manager.py")
    }
    runtime["__main__.py"] = b"from deploy.manager import main\nmain()\n"
    require(path.stat().st_size <= 5 * MAX_FILE, "Oversized archive")
    payload = path.read_bytes()
    require(
        payload.startswith(b"PK\x03\x04")
        and payload[-22:-18] == b"PK\x05\x06"
        and payload[-2:] == b"\0\0",
        "Archive wrapper or comment",
    )
    bundle = path.suffix == ".pyz"
    require(bundle or path.suffix == ".zip", "Unapproved archive type")
    if bundle:
        meta = {"files": {name: hashlib.sha256(data).hexdigest() for name, data in runtime.items()}}
        version = re.search(rb'^__version__ = "([^"]+)"$', files["qpanel/__init__.py"], re.M)
        require(version, "Missing release version")
        meta["version"] = version[1].decode("ascii")
        runtime["manifest.json"] = json.dumps(meta, sort_keys=True, separators=(",", ":")).encode()
    expected = runtime if bundle else files
    seen = set()
    with zipfile.ZipFile(io.BytesIO(payload)) as z:
        require(not z.comment and len(z.infolist()) <= 100, "Archive limits")
        require(sum(item.file_size for item in z.infolist()) <= 5 * MAX_FILE, "Expansion limit")
        for item in z.infolist():
            name = item.filename
            require(
                not item.comment
                and not item.extra
                and not (item.flag_bits & 1)
                and not stat.S_ISLNK(item.external_attr >> 16),
                "Unexpected archive metadata",
            )
            if item.is_dir():
                require(
                    not item.file_size and any(s.startswith(name) for s in expected),
                    "Unknown directory",
                )
                continue
            require(
                name not in seen and item.file_size <= MAX_FILE,
                "Duplicate or oversize archive entry",
            )
            require(name in expected, "Unlisted archive member")
            raw = z.read(item)
            require(not zipfile.is_zipfile(io.BytesIO(raw)), "Nested archive rejected")
            check_blob(name, raw)
            require(canonical(name, raw) == expected[name], "Archive differs from reviewed source")
            seen.add(name)
    require(seen == set(expected), "Incomplete archive")
    require(
        payload == bundle_bytes(expected, bundle),
        "Archive metadata or build differs. Rebuild locally",
    )
    print(
        "Archive reviewed",
        path.suffix,
        len(seen),
        "files, SHA-256",
        hashlib.sha256(payload).hexdigest(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files-only", action="store_true", help="Pre-stage check only")
    parser.add_argument("--export", type=Path, help="New source ZIP outside the checkout")
    parser.add_argument("artifacts", type=Path, nargs="*")
    args = parser.parse_args()
    content = checkout()
    if not args.files_only:
        history(content)
    if args.export:
        target = args.export.resolve()
        require(
            not args.files_only and not target.is_relative_to(ROOT) and target.suffix == ".zip",
            "Source export requires an index check and a new external ZIP path",
        )
        with target.open("xb") as stream:
            stream.write(bundle_bytes(content))
        archive(target, content)
    for file in args.artifacts:
        archive(file, content)
    print("Automated checks finished. Manual review and explicit approval are still required.")
