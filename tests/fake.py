"""In-memory TJC panel for isolated tests and Linux PTY trials."""

from __future__ import annotations

import time

from qpanel.link import END, MODEL


def number(value):
    return b"\x71" + int(value).to_bytes(4, "little") + END


def touch(x, y, down):
    return b"\x67" + x.to_bytes(2, "big") + y.to_bytes(2, "big") + bytes([int(down)]) + END


class TJC:
    def __init__(self):
        self.values = {"dim": 100, "sendxy": 0, "bkcmd": 2, "baud": 115200, "dp": 66}
        self.rate = 115200
        self.model = MODEL
        self.buf = bytearray()
        self.log = []
        self.fail = None
        self.limit = 65536
        self.allow = True
        self.tap = True

    def answer(self, cmd):
        self.log.append(cmd)
        if not self.allow:
            return b""
        if cmd == self.fail:
            return b"\x1a" + END
        if cmd == "connect":
            return b"comok 1,101," + self.model.encode() + b",156,1,0,1" + END
        if cmd == "sendme":
            return bytes([0x66, self.values["dp"]]) + END
        if cmd.startswith("get "):
            return number(self.values[cmd[4:]])
        if cmd.startswith("tsw "):
            self.tap = cmd[-1] == "1"
        if cmd.startswith(("bkcmd=", "dim=", "baud=", "sendxy=")):
            k, v = cmd.split("=")
            self.values[k] = int(v)
        return b"\x01" + END if self.values["bkcmd"] == 3 else b""

    def send(self, commands):
        for cmd in commands:
            if self.rate == self.values["baud"]:
                self.buf.extend(self.answer(cmd.decode("ascii")))

    def set_rate(self, rate):
        self.rate = rate

    def read(self, timeout):
        if not self.buf and timeout > 0:
            time.sleep(min(0.001, timeout))
        out = bytes(self.buf[: self.limit])
        del self.buf[: self.limit]
        return out

    def push(self, x, y):
        self.buf.extend(touch(x, y, True) + touch(x, y, False))
