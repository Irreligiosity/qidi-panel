"""Exercise the same serial and service code using actual Linux pseudo terminals."""

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from bench.demo import Demo
from qpanel.link import END, LinkError, Panel
from qpanel.serialio import Raw
from qpanel.service import Health, read_settings, serve_once, status_file
from tests.fake import TJC, touch


class Terminal:
    def __enter__(self):
        import pty
        import tty

        self.master, self.slave = pty.openpty()
        tty.setraw(self.slave)
        self.path = os.ttyname(self.slave)
        self.panel = TJC()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.reader, daemon=True)
        self.thread.start()
        return self

    def reader(self):
        import select

        buf = b""
        while not self.stop.is_set():
            if not select.select([self.master], [], [], 0.08)[0]:
                continue
            buf += os.read(self.master, 16384)
            out = b""
            while END in buf:
                b, _, buf = buf.partition(END)
                if b:
                    out += self.panel.answer(b.decode("ascii"))
            if out:
                os.write(self.master, out)

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join(1)
        os.close(self.master)
        os.close(self.slave)


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux PTY tests")
class LinuxUART(unittest.TestCase):
    def test_both_rates(self):
        import termios

        with Terminal() as t:
            before = termios.tcgetattr(t.slave)
            for rate in (115200, 921600):
                with Raw(t.path) as io:
                    with self.assertRaises(OSError):
                        with Raw(t.path):
                            pass
                    p = Panel(io)
                    try:
                        p.take_screen()
                        p.change_rate(rate)
                        self.assertEqual(p.num("baud"), rate)
                        os.write(t.master, touch(255, 255, True) + touch(255, 255, False))
                        p.batch(["fill 10,20,500,30,3142"] * 165)
                        self.assertEqual(len(p.events), 2)
                        self.assertEqual(p.nak, 0)
                    finally:
                        p.restore(True)
                self.assertEqual(termios.tcgetattr(t.slave), before)
                self.assertEqual(t.panel.values, TJC().values)

    def test_service_lifecycle(self):
        with tempfile.TemporaryDirectory() as d, Terminal() as t:
            root = Path(d)
            stop = threading.Event()
            h = Health(root, "test")
            demo = Demo(False)
            demo.mode = "VIEW"
            demo.detach = lambda: None
            errors = []

            def task():
                try:
                    with Raw(t.path) as io:
                        serve_once(io, demo, h, stop)
                except Exception as e:
                    errors.append(e)

            worker = threading.Thread(target=task)
            worker.start()
            try:
                end = time.monotonic() + 25
                while (
                    status_file(h.path).get("display") != "ready"
                    and worker.is_alive()
                    and time.monotonic() < end
                ):
                    time.sleep(0.1)
                self.assertFalse(errors)
                self.assertEqual(status_file(h.path).get("mode"), "VIEW")
                os.write(t.master, touch(555, 414, True) + touch(555, 414, False))
                while not h.total and time.monotonic() < end:
                    time.sleep(0.1)
                self.assertEqual(h.total, 1)
            finally:
                stop.set()
                worker.join(12)
            self.assertFalse(errors)
            self.assertEqual(status_file(h.path).get("display"), "stopped")
            self.assertEqual(t.panel.values, TJC().values)
            self.assertTrue(t.panel.tap)

    def test_no_physical_port(self):
        with self.assertRaises(LinkError):
            with Raw("/dev/null"):
                pass
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(read_settings(Path(d))[1].controls)
