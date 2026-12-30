"""Run the packaged service with a Linux PTY and an in-process loopback Moonraker."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from deploy.manager import Store
from qpanel.moon import LOOPBACK

from .fake import TJC, touch
from .test_backend import Handler, Sim
from .test_linux import Terminal

# Inject the PTY through the transport argument. No physical display or system unit.
START = r"""
import os,signal,sys,threading
from pathlib import Path
from qpanel.service import run,Health,read_settings
from qpanel.serialio import Raw
from qpanel.backend import MoonBackend
tty,base=sys.argv[1:]
assert tty.startswith('/dev/pts/')
root=Path(base)
cfg,client=read_settings(root/'config')
assert not client.controls
stop=threading.Event()
signal.signal(signal.SIGTERM,lambda *_:stop.set())
backend=MoonBackend(client,root/'gcodes',root/'cache',cfg['macros'])
run(backend,Health(root),stop,cfg['baud'],lambda _,rate:Raw(tty,rate))
"""


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux PTY integration")
class PackagedService(unittest.TestCase):
    def test_view_mode_end_to_end(self):
        server = ThreadingHTTPServer((LOOPBACK, 0), Handler)
        server.stub = Sim()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as td, Terminal() as t:
            root = Path(td)
            store = Store(root / "data", root / "config")
            release = store.stage(Path(__file__).resolve().parents[1] / "dist/qidi-panel.pyz")
            store.switch("current", release)
            store.create_settings()
            (store.config / "settings.json").write_text(json.dumps({"port": server.server_port}))
            env = dict(os.environ)
            for var in ("PYTHONHOME", "PYTHONPATH"):
                env.pop(var, None)
            process = subprocess.Popen(
                [sys.executable, "-B", "-u", "-c", START, t.path, str(root)],
                cwd=store.base / "current",
                env=env,
            )

            def wait_for(check, msg):
                end = time.monotonic() + 40
                while not check():
                    if time.monotonic() > end or process.poll() is not None:
                        raise AssertionError(msg)
                    time.sleep(0.10)

            def health():
                path = root / "health.json"
                return json.loads(path.read_bytes()) if path.exists() else {}

            try:
                wait_for(
                    lambda: health().get("display") == "ready"
                    and health().get("klipper") == "Ready",
                    "LCD and Moonraker readiness",
                )
                status = health()
                self.assertEqual(status["release"], release)
                self.assertEqual(status["mode"], "VIEW")
                self.assertEqual(status["baud"], 921600)

                def tap(x, y):
                    os.write(t.master, touch(x, y, True) + touch(x, y, False))

                tap(608, 415)
                wait_for(lambda: any("Ring #4 & 3+" in s for s in t.panel.log), "files visible")
                time.sleep(0.35)
                tap(275, 87)
                wait_for(lambda: any("View only" in s for s in t.panel.log), "preview is locked")
                time.sleep(0.35)
                tap(590, 428)
                wait_for(lambda: health().get("taps", 0) >= 2, "touch heartbeat")
                self.assertFalse(any(method == "POST" for method, _ in server.stub.requests))
                self.assertFalse(server.stub.commands)
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise
            self.assertEqual(process.returncode, 0)
            self.assertEqual(t.panel.values, TJC().values)
            self.assertTrue(t.panel.tap)
            self.assertEqual(health().get("display"), "stopped")
