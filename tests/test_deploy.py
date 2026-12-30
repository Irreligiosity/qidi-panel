"""Isolated release tests. All writes stay under temporary test directories."""

import sys
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from deploy.build import build
from deploy.manager import UNIT, UNIT_NAME, Refused, Store, change, package, unit_for, uninstall
from qpanel.service import read_settings


class IsolatedSystem:
    def __init__(self, store):
        self.installed = False
        self.running = False
        self.fail = None
        self.calls = []
        self.store = store

    def active(self):
        return self.running

    def managed(self):
        return self.installed

    def create(self):
        self.installed = True

    def control(self, verb):
        self.calls.append(verb)
        if verb == "stop":
            self.running = False

    def restart(self, release, live):
        if self.store.name() != release or self.store.live() != live:
            raise AssertionError("Release or mode mismatch")
        self.calls.append(("restart", release, live))
        if release == self.fail:
            raise Refused("Test LCD not ready")
        self.running = True
        return dict(baud=921600, mode="LIVE" if live else "VIEW", klipper="Ready")

    def remove_unit(self):
        if self.running or not self.installed:
            raise AssertionError("Unexpected unit removal")
        self.control("disable")
        self.installed = False

    def undo_create(self):
        self.installed = False


class Package(TestCase):
    def test_package(self):
        with TemporaryDirectory() as tmp:
            path, digest = build(Path(tmp))
            self.assertEqual(build(Path(tmp))[1], digest)
            version, files = package(path)
            self.assertTrue(version.startswith("0."))
            for filename in files:
                self.assertFalse("bench" in filename or not filename.endswith((".py", ".json")))
            with zipfile.ZipFile(path, "a") as z:
                z.writestr("../unexpected.txt", b"no")
            self.assertRaises(Refused, package, path)

    def test_systemd(self):
        self.assertIn("User=printuser", unit_for("printuser"))
        for bad in ("root", "", "../service", "extra\nDirective=value", "name%u"):
            self.assertRaises(Refused, unit_for, bad)
        self.assertIn("DeviceAllow=/dev/ttyS1 rw", UNIT)
        self.assertNotIn("sudo", UNIT)
        self.assertNotIn("ExecStartPre=", UNIT)
        self.assertNotIn("ExecStartPost=", UNIT)
        self.assertNotIn("Requires=", UNIT)
        self.assertEqual(UNIT_NAME, "qidi-panel.service")


@skipUnless(sys.platform.startswith("linux"), "Linux symlinks and POSIX permissions")
class Deployment(TestCase):
    def setUp(self):
        self.work = TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        self.store = Store(self.root / "data", self.root / "settings")
        self.sys = IsolatedSystem(self.store)
        self.old = build(self.root / "a")[0]
        with patch("deploy.build.__version__", "0.2.0"):
            self.new = build(self.root / "b")[0]
        self.v1 = package(self.old)[0]
        self.v2 = package(self.new)[0]
        self.assertNotEqual(self.v1, self.v2)

    def test_first_install_clears_stale_permission_and_keeps_stock_speed(self):
        s = self.store
        s.mode(True)
        path = s.config / "settings.json"
        path.write_text('{"baud":115200}')
        self.assertTrue(read_settings(s.config)[1].controls)
        change(s, self.sys, "install", self.old)
        self.assertFalse(s.flag.exists())
        cfg, api = read_settings(s.config)
        self.assertEqual(cfg["baud"], 115200)
        self.assertFalse(api.controls)
        self.assertIn(("restart", self.v1, False), self.sys.calls)

    def test_bootstrap_failure(self):
        self.sys.fail = self.v1
        with self.assertRaises(Refused):
            change(self.store, self.sys, "install", self.old)
        self.assertFalse(self.sys.active())
        self.assertFalse(self.sys.managed())
        self.assertFalse(self.store.name())
        self.assertFalse(self.store.live())

    def test_end_to_end(self):
        s = self.store
        system = self.sys
        with s.lock():
            change(s, system, "install", self.old)
        self.assertEqual(s.name(), self.v1)
        self.assertFalse(s.live())
        self.assertFalse(read_settings(s.config)[1].controls)
        path = s.config / "settings.json"
        path.write_text('{"baud":115200}')
        change(s, system, "update", self.new)
        self.assertEqual(s.name(), self.v2)
        self.assertEqual(s.name("previous"), self.v1)
        self.assertEqual(read_settings(s.config)[0]["baud"], 115200)
        change(s, system, "rollback")
        self.assertEqual(s.name(), self.v1)
        self.assertEqual(s.name("previous"), self.v2)
        change(s, system, "enable")
        self.assertTrue(read_settings(s.config)[1].controls)
        system.fail = self.v2
        with self.assertRaises(Refused):
            change(s, system, "update", self.new)
        self.assertEqual(s.name(), self.v1)
        self.assertTrue(s.live())
        self.assertTrue(system.running)
        self.assertEqual(path.read_text(), '{"baud":115200}')
        self.assertEqual(system.calls[-1], ("restart", self.v1, True))

    def test_uninstall_and_reinstall(self):
        s, system = self.store, self.sys
        change(s, system, "install", self.old)
        change(s, system, "enable")
        system.installed = False
        self.assertRaises(Refused, uninstall, s, system)
        self.assertTrue(system.running)
        system.installed = True
        config = (s.config / "settings.json").read_bytes()
        uninstall(s, system)
        self.assertFalse(s.live() or s.name() or s.name("previous"))
        self.assertFalse(system.running or system.installed)
        self.assertTrue(s.verify(self.v1).is_dir())
        self.assertEqual((s.config / "settings.json").read_bytes(), config)
        change(s, system, "install", self.new)
        self.assertFalse(s.live())
        self.assertTrue(system.running)

    def test_unexpected_code_is_refused(self):
        name = self.store.stage(self.old)
        (self.store.releases / name / "qpanel/extra.py").write_text("# unrelated module")
        self.assertRaises(Refused, self.store.switch, "current", name)
        self.assertIsNone(self.store.name())

    def test_integrity(self):
        with self.store.lock():
            with self.assertRaises(Refused):
                with self.store.lock():
                    pass
            name = self.store.stage(self.old)
            path = self.store.releases / name / "qpanel/link.py"
            path.write_bytes(b"modified")
            self.assertRaises(Refused, self.store.switch, "current", name)
            self.assertIsNone(self.store.name())
