"""Install and update a single unprivileged serial client. Never change printer services."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

from qpanel import __version__
from qpanel.link import LinkError
from qpanel.moon import Printer, Unavailable
from qpanel.serialio import PORT, check_port
from qpanel.service import (
    CONFIG,
    DATA,
    DEFAULTS,
    ENABLE,
    RUNTIME,
    read_settings,
    status_file,
)

UNIT_NAME = "qidi-panel.service"
UNIT_PATH = Path("/etc/systemd/system") / UNIT_NAME
UNIT = """# Managed by QIDI Panel v1
[Unit]
Description=QIDI original LCD client for Moonraker
After=moonraker.service
StartLimitIntervalSec=90
StartLimitBurst=6

[Service]
Type=simple
User={account}
SupplementaryGroups=dialout
WorkingDirectory=/home/{account}/.local/share/qidi-panel/current
ExecStart=/usr/bin/python3 -B -m qpanel
Environment=HOME=/home/{account}
Environment=PYTHONNOUSERSITE=1
Restart=on-failure
RestartSec=6
TimeoutStopSec=18
UMask=0077
Nice=5
RuntimeDirectory=qidi-panel
CacheDirectory=qidi-panel
NoNewPrivileges=yes
PrivateTmp=yes
ProtectHome=read-only
ProtectSystem=strict
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_UNIX
DevicePolicy=closed
DeviceAllow=/dev/ttyS1 rw
MemoryMax=196M
TasksMax=16

[Install]
WantedBy=multi-user.target
"""


MODULES = (
    "__init__ __main__ art backend controller link machine moon objectmap "
    "previews runtime serialio service thumbnail toolpath ui"
).split()
RUNTIME_FILES = tuple(f"qpanel/{name}.py" for name in MODULES) + (
    "deploy/__init__.py",
    "deploy/manager.py",
)


class Refused(RuntimeError):
    pass


def needs(ok, msg):
    if not ok:
        raise Refused(msg)


def unit_for(account):
    """Only the non-root print account with a standard home can own the unit."""
    needs(
        re.fullmatch(r"[a-z_][a-z0-9_-]{0,30}", account) and account != "root",
        "Unsupported print account",
    )
    return UNIT.format(account=account)


def checked(data):
    return hashlib.sha256(data).hexdigest()


def package(path):
    """Validate every member before copying only named Python modules."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        needs(len(set(names)) == len(names) and len(names) < 50, "Bad package contents")
        needs(sum(z.file_size for z in archive.infolist()) < 1600000, "Unexpected package size")
        manifest = archive.read("manifest.json")
        meta = json.loads(manifest)
        files = meta["files"]
        needs(set(names) == set(files) | {"manifest.json"}, "Unlisted package files")
        needs(
            re.fullmatch(r"\d+\.\d+\.\d+(?:-rc\.[1-9]\d*)?", meta["version"]),
            "Invalid package version",
        )
        needs(set(files) == set(RUNTIME_FILES) | {"__main__.py"}, "Unexpected runtime modules")
        items = {}
        for name, digest in files.items():
            needs(
                name in ("__main__.py", "deploy/manager.py", "deploy/__init__.py")
                or re.fullmatch(r"qpanel/[a-z_]+\.py", name),
                "Unexpected package file",
            )
            raw = archive.read(name)
            needs(checked(raw) == digest, "Package verification failed")
            compile(raw, name, "exec")
            items[name] = raw
        needs(
            {"qpanel/__main__.py", "qpanel/service.py", "qpanel/link.py", "qpanel/serialio.py"}
            <= items.keys(),
            "Incomplete release",
        )
        items["manifest.json"] = manifest
        return meta["version"] + "-" + checked(manifest)[:12], items


def atomic(path, data, mode=0o600):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
    t = Path(tmp.name)
    try:
        t.chmod(mode)
        t.replace(path)
    finally:
        t.unlink(missing_ok=True)


class Store:
    def __init__(self, base=DATA, config=CONFIG):
        self.base = base
        self.config = config
        self.releases = base / "releases"
        self.flag = config / "controls.enabled"

    @contextmanager
    def lock(self):
        import fcntl

        self.base.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (self.base / "install.lock").open("a") as fp:
            try:
                fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Refused("Another deployment is in progress") from None
            yield

    def name(self, link="current"):
        file = self.base / link
        if not file.is_symlink():
            needs(not file.exists(), "Existing non-panel directory at " + link)
            return None
        dest = file.resolve(strict=True)
        needs(dest.parent == self.releases.resolve() and dest.is_dir(), "Unexpected release link")
        return dest.name

    def verify(self, version):
        needs(
            version
            and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-rc\.[1-9]\d*)?-[0-9a-f]{12}", version),
            "Unknown release identifier",
        )
        root = self.releases / version
        needs(root.is_dir() and not root.is_symlink(), "Release not available")
        content = (root / "manifest.json").read_bytes()
        needs(checked(content)[:12] == version.split("-")[-1], "Changed release manifest")
        info = json.loads(content)
        expected = set(RUNTIME_FILES) | {"__main__.py", "manifest.json"}
        actual = set()
        for target in root.rglob("*"):
            needs(not target.is_symlink(), "Unexpected release link")
            if not target.is_dir():
                actual.add(target.relative_to(root).as_posix())
        needs(actual == expected, "Unexpected release contents")
        needs(set(info["files"]) == expected - {"manifest.json"}, "Unexpected runtime files")
        for path, digest in info["files"].items():
            target = root / path
            needs(
                target.resolve().is_relative_to(root.resolve())
                and target.is_file()
                and checked(target.read_bytes()) == digest,
                "Release files have changed",
            )
        return root

    def stage(self, path):
        name, files = package(path)
        self.releases.mkdir(mode=0o700, parents=True, exist_ok=True)
        dest = self.releases / name
        if not dest.exists():
            with tempfile.TemporaryDirectory(dir=self.releases, prefix=".stage-") as td:
                folder = Path(td)
                for rel, content in files.items():
                    target = folder / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)
                folder.rename(dest)
        self.verify(name)
        return name

    def switch(self, link, name):
        needs(link in ("current", "previous"), "Invalid release link")
        target = self.base / link
        self.name(link)
        if name is None:
            if target.is_symlink():
                target.unlink()
            return
        self.verify(name)
        tmp = self.base / ("." + link + "-" + str(os.getpid()))
        if tmp.is_symlink():
            tmp.unlink()
        tmp.symlink_to("releases/" + name, target_is_directory=True)
        tmp.replace(target)

    def create_settings(self):
        path = self.config / "settings.json"
        if not path.exists():
            atomic(path, (json.dumps(DEFAULTS, indent=2) + "\n").encode())

    def mode(self, live):
        if live:
            atomic(self.flag, (ENABLE + "\n").encode())
        else:
            self.flag.unlink(missing_ok=True)

    def live(self):
        return self.flag.is_file() and self.flag.read_text().strip() == ENABLE


def shell(*args, admin=False, capture=True, ok=(0,)):
    command = (["sudo"] + ([] if sys.stdin.isatty() else ["-n"]) if admin else []) + list(args)
    p = subprocess.run(command, capture_output=capture, text=True, timeout=65)
    if p.returncode not in ok:
        raise Refused("Command failed at " + args[0] + ". Check service permissions and logs.")
    return (p.stdout or "").strip()


class System:
    def __init__(self, account):
        self.unit = unit_for(account)
        self.health = RUNTIME / "health.json"
        self.created = False

    def active(self):
        return shell("systemctl", "is-active", UNIT_NAME, ok=(0, 3, 4)) == "active"

    def managed(self):
        return (
            UNIT_PATH.is_file()
            and not UNIT_PATH.is_symlink()
            and UNIT_PATH.read_text() == self.unit
        )

    def create(self):
        if UNIT_PATH.exists() or UNIT_PATH.is_symlink():
            needs(self.managed(), "A different system unit already exists")
            return
        existing = shell(
            "systemctl", "show", "-p", "FragmentPath", "--value", UNIT_NAME, ok=(0, 1, 3, 4)
        )
        needs(not existing, "A different service with that name already exists")
        with tempfile.NamedTemporaryFile(mode="w", prefix="qidi-panel-", suffix=".service") as fp:
            fp.write(self.unit)
            fp.flush()
            shell(
                "install",
                "-o",
                "root",
                "-g",
                "root",
                "-m",
                "0644",
                "--",
                fp.name,
                str(UNIT_PATH),
                admin=True,
                capture=False,
            )
        self.created = True
        shell("systemctl", "daemon-reload", admin=True, capture=False)
        needs(self.managed(), "Service failed readback")

    def control(self, verb):
        needs(self.managed(), "The QIDI Panel service is not installed or was modified")
        needs(verb in ("enable", "disable", "restart", "start", "stop"), "Invalid service action")
        shell("systemctl", verb, UNIT_NAME, admin=True, capture=False)

    def restart(self, version, live, timeout=95):
        self.control("restart")
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            d = status_file(self.health)
            if (
                d.get("release") == version
                and d.get("display") == "ready"
                and d.get("pages_ok")
                and d.get("mode") == ("LIVE" if live else "VIEW")
            ):
                return d
            time.sleep(1)
        raise Refused("LCD did not acknowledge the new release in time")

    def remove_unit(self):
        self.control("disable")
        needs(self.managed() and not self.active(), "Service must be unchanged and stopped")
        shell("unlink", str(UNIT_PATH), admin=True, capture=False)
        shell("systemctl", "daemon-reload", admin=True, capture=False)

    def undo_create(self):
        if self.created and self.managed():
            self.remove_unit()


def uninstall(store, system):
    """Retain settings and release data for a reversible, service-only removal."""
    needs(store.name() and system.managed(), "Panel missing or unit changed")
    store.name("previous")
    store.mode(False)
    system.control("stop")
    system.remove_unit()
    store.switch("previous", None)
    store.switch("current", None)
    print("Panel service removed. Settings, release files and cache retained.")


def change(store, system, action, source=None):
    """Switch on one filesystem. When any step fails, put the previous release back."""
    current = store.name()
    previous = store.name("previous")
    was_live = store.live()
    active = system.active()
    if current:
        store.verify(current)
    if action == "install":
        needs(not current and not active, "Already installed. Use update.")
        version = store.stage(source)
        store.create_settings()
    else:
        needs(current and system.managed(), "Install the panel first")
        version = (
            store.stage(source)
            if action == "update"
            else previous
            if action == "rollback"
            else current
        )
        needs(version, "No previous release")
    store.verify(version)
    live = action == "enable" or (was_live and action in ("update", "rollback", "start"))
    if action == "update" and version == current and active:
        print("Already on this release", current)
        return
    try:
        if action == "install":
            system.create()
        store.mode(live)
        store.switch("current", version)
        record = system.restart(version, live)
        if version != current:
            store.switch("previous", current)
        if action in ("install", "start"):
            system.control("enable")
        print("LCD connected", version, record["mode"], record["baud"], "baud", record["klipper"])
    except BaseException:
        print("Activation failed. Restoring prior release and mode.", flush=True)
        try:
            if system.managed():
                system.control("stop")
        finally:
            store.switch("current", current)
            store.switch("previous", previous)
            store.mode(was_live if action != "view" else False)
        if not current:
            system.undo_create()
        elif active:
            system.restart(current, store.live())
        raise


FUNCTIONS = (
    "check",
    "install",
    "update",
    "rollback",
    "status",
    "enable",
    "view",
    "stop",
    "start",
    "disable",
    "uninstall",
    "logs",
)


def check_machine():
    needs(
        sys.platform.startswith("linux") and sys.version_info >= (3, 9),
        "Linux Python 3.9+ required",
    )
    import pwd

    user = pwd.getpwuid(os.geteuid())
    unit_for(user.pw_name)
    home = Path("/home") / user.pw_name
    needs(
        user.pw_uid != 0
        and Path(user.pw_dir) == Path.home() == home == home.resolve()
        and home.stat().st_uid == user.pw_uid,
        "Use the non-root print account with its standard home",
    )
    needs(
        Path("/run/systemd/system").is_dir() and Path("/usr/bin/python3").is_file(),
        "Expected Linux systemd host",
    )
    return user.pw_name


def inspect(system, action):
    needs((Path.home() / "printer_data/gcodes").is_dir(), "Missing G-code directory")
    cfg, api = read_settings()
    # Inspection is read-only even if an earlier release has controls enabled.
    api.controls = False
    printer = Printer(api, cfg["macros"])
    s = printer.snapshot()
    print(
        "Moonraker online. Klipper",
        s.label,
        "Profile",
        ("X-Plus 3" if printer.profile_ok else "not verified"),
    )
    if s.ready:
        print(
            "Probe blower on PA8",
            s.blower_verified,
            "Object exclusion",
            "EXCLUDE_OBJECT" in s.capabilities,
            "Fans",
            tuple(x is not None for x in s.fans),
            "Scan models",
            len(s.models),
        )
    needs(s.link != "mismatch", "Unexpected printer profile")
    needs(
        s.ready
        or (s.link in ("error", "shutdown", "disconnected") and action in ("check", "view")),
        "Klipper is not ready",
    )
    needs(not s.working and not s.busy, "Printer busy. Leave the current panel running.")
    if action == "enable":
        needs(
            s.idle and printer.profile_ok and s.heater_targets_off,
            "Require idle printer with heaters off",
        )
    check_port()
    competing = shell(
        "systemctl",
        "list-units",
        "--no-legend",
        "--plain",
        "--state=active,activating",
        "serial-getty@ttyS1.service",
        "xindi*.service",
        "freedi*.service",
        "FreeDi*.service",
        "Xindi*.service",
    )
    needs(
        not competing.strip(),
        "Another display or getty service is running. No services were stopped.",
    )
    needs(shutil.which("fuser"), "fuser is required for an LCD port ownership check")
    # Native serial clients may run as root. Check with privilege before installation.
    cmd = ["fuser", PORT]
    if action != "check":
        shell("true", admin=True, capture=False)
        cmd = ["sudo", "-n"] + cmd
    proc = subprocess.run(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=50
    )
    needs(
        proc.returncode in (0, 1) and (proc.returncode == 0 or not proc.stderr.strip()),
        "Could not check LCD ownership",
    )
    pids = {n for n in proc.stdout.split() if n.isdigit()}
    if system.active() and system.managed():
        pids.discard(shell("systemctl", "show", "-p", "MainPID", "--value", UNIT_NAME))
    needs(not pids, "Stock LCD port already in use")
    print("LCD port checked. No changes to Klipper or printer configuration.")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=FUNCTIONS + ("verify",))
    ap.add_argument("--carriage-ready", action="store_true")
    args = ap.parse_args()
    if args.action == "enable" and not args.carriage_ready:
        ap.error("Enable requires an assembled, calibrated printer and --carriage-ready")
    try:
        source = Path(sys.argv[0]).resolve()
        version, _ = package(source)
        needs(version.startswith(__version__ + "-"), "Release version does not match")
        if args.action == "verify":
            print("Package verified", version)
            return
        system = System(check_machine())
        store = Store()
        action = args.action
        if action == "check":
            inspect(system, action)
            return
        if action == "status":
            print(
                "Current",
                store.name(),
                "Previous",
                store.name("previous"),
                "Running",
                system.active(),
            )
            h = status_file(system.health)
            print(
                "LCD",
                h.get("display", "offline"),
                "Mode",
                h.get("mode", "--"),
                "Baud",
                h.get("baud", 0),
                "Klipper",
                h.get("klipper", "unknown"),
                "Touches",
                h.get("taps", 0),
            )
            return
        if action == "logs":
            shell("journalctl", "-u", UNIT_NAME, "-n", "40", "--no-pager", capture=False)
            return
        with store.lock():
            if action == "stop":
                system.control("stop")
                return
            if action == "uninstall":
                uninstall(store, system)
                return
            if action == "disable":
                needs(store.name() and system.managed(), "Panel is not installed")
                store.mode(False)
                system.control("stop")
                system.control("disable")
                print("Panel stopped. Controls locked and automatic startup disabled.")
                return
            if action == "view" and store.name() and system.managed():
                # An explicit lock request must still work if Moonraker is offline.
                store.mode(False)
                system.control("stop")
                system.restart(store.name(), False)
                print("View-only mode active")
                return
            inspect(system, action)
            change(store, system, action, source)
    except (
        KeyError,
        ValueError,
        OSError,
        zipfile.BadZipFile,
        Refused,
        Unavailable,
        LinkError,
        subprocess.TimeoutExpired,
    ) as e:
        raise SystemExit(
            "Panel operation stopped - "
            + (str(e) if isinstance(e, (Refused, Unavailable, LinkError)) else type(e).__name__)
        ) from None


if __name__ == "__main__":
    main()
