"""A constrained TJC display protocol. No upload, EEPROM, clock or persistent settings."""

import re
import time
from collections import deque
from dataclasses import dataclass

END = b"\xff\xff\xff"
MODEL = "TJC8048X250_011R"
OK = {1}
RET = {0, 1, 2, 3, 4, 5, 6, 9, 0x11, 0x12, 0x1A, 0x1B, 0x1C, 0x1D, 0x1E, 0x1F, 0x20, 0x23, 0x24}
FIXED = {0x65: 4, 0x66: 2, 0x67: 6, 0x68: 6, 0x71: 5}
SAFE = re.compile(
    r"(?:connect|sendme|get (?:dp|dim|bkcmd|baud|sendxy|sleep|ussp|thsp|tch[0-3]|thup|spax|spay|wup|sys[0-2]|rtc[0-6])"
    r"|dim=(?:[1-9][0-9]?|100)|baud=(?:115200|921600)|bkcmd=[0-3]|sendxy=[01]|tsw 255,[01]|ref 0|page 66|ref_stop|ref_star"
    r"|(?:cls|fill|line|draw|cir|cirs) [0-9]+(?:,[0-9]+){0,5}"
    r'|xstr (?:[0-9]+,){10}"[ A-Za-z0-9._+=<>#%&$@?!:(),*~/|^'
    '-]{0,100}"'
    r")\Z"
)


def wire(s):
    if len(s) > 220 or not SAFE.fullmatch(s):
        raise ValueError("Unsupported display operation: " + s.partition(" ")[0][:16])
    return s.encode("ascii")


class LinkError(RuntimeError):
    pass


class Decode:
    def __init__(self):
        self.buf = bytearray()

    def feed(self, b):
        self.buf.extend(b)
        if len(self.buf) > 24000:
            self.buf.clear()
            raise LinkError("Unframed UART stream")
        while self.buf:
            n = FIXED.get(self.buf[0])
            if n is not None:
                if len(self.buf) < n + 3:
                    return
                if self.buf[n : n + 3] != END:
                    n = None
            if n is None:
                n = self.buf.find(END)
                if n < 0:
                    return
            p = bytes(self.buf[:n])
            del self.buf[: n + 3]
            if p:
                yield p


@dataclass(frozen=True)
class Touch:
    x: int
    y: int
    down: bool
    when: float


def coordinate(p, now):
    if len(p) != 6 or p[0] != 0x67 or p[-1] not in (0, 1):
        return None
    x = int.from_bytes(p[1:3], "big")
    y = int.from_bytes(p[3:5], "big")
    if x >= 800 or y >= 480:
        return None
    return Touch(x, y, bool(p[-1]), now)


class Panel:
    def __init__(self, transport):
        self.io = transport
        self.decoder = Decode()
        self.events = deque(maxlen=64)
        self.replies = deque(maxlen=2048)
        self.sent = 0
        self.bytes = 0
        self.nak = 0
        self.unknown = 0
        self.rebooted = False
        self.initial = {}
        self.original_rate = None
        self.took = False

    def local_rate(self, rate):
        self.io.set_rate(rate)
        self.decoder = Decode()
        self.replies.clear()

    def change_rate(self, rate):
        old = self.io.rate
        if old == rate:
            return
        if self.original_rate is None:
            self.original_rate = old
        self.send("baud=" + str(rate))
        time.sleep(0.12)
        self.local_rate(rate)
        if self.num("baud") == rate:
            return
        self.local_rate(old)
        if self.num("baud") == old:
            raise LinkError("Speed change declined by panel")
        self.local_rate(rate)
        if self.num("baud") != rate:
            raise LinkError("No reply at either speed")

    def send(self, *commands):
        cmds = list(map(wire, commands))
        self.io.send(cmds)
        self.sent += len(commands)
        self.bytes += sum(len(c) + 3 for c in cmds)

    def poll(self, timeout=0):
        data = self.io.read(timeout)
        for frame in self.decoder.feed(data):
            touch = coordinate(frame, time.monotonic())
            if touch:
                self.events.append(touch)
            elif frame == b"\x00\x00\x00" or frame[0] in (0x86, 0x87, 0x88, 0x89):
                self.rebooted = True
            elif frame[0] in (0x65, 0x68):
                continue
            elif (
                (len(frame) == 1 and frame[0] in RET)
                or frame[0] in (0x66, 0x70, 0x71)
                or frame.startswith(b"comok ")
            ):
                self.replies.append(frame)
                if len(frame) == 1 and frame != b"\x01":
                    self.nak += 1
            else:
                self.unknown += 1
        return bool(data)

    def wait(self, seconds=0.05):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.poll(min(end - time.monotonic(), 0.05))

    def until(self, check, timeout=0.45):
        end = time.monotonic() + timeout
        while True:
            while self.replies:
                f = self.replies.popleft()
                if check(f):
                    return f
            if time.monotonic() >= end:
                return None
            self.poll(min(0.035, end - time.monotonic()))

    def clear(self):
        for _ in range(8):
            if not self.poll():
                break
        self.replies.clear()

    def query(self, cmd, kind, timeout=0.45):
        self.clear()
        self.send(cmd)
        return self.until(lambda x: x.startswith(kind) or (len(x) == 1 and x[0] != 1), timeout)

    def identify(self):
        for _ in range(3):
            response = self.query("connect", b"comok ", 0.65)
            if response and response.startswith(b"comok "):
                break
            self.wait(0.08)
        else:
            raise LinkError(
                f"No TJC identification reply (errors={self.nak}, incomplete bytes={len(self.decoder.buf)}, other={self.unknown})"
            )
        parts = response.split(b",")
        if len(parts) < 4 or parts[2] != MODEL.encode():
            raise LinkError("Unexpected panel, stopping")
        if parts[3] != b"156":
            raise LinkError("Unverified panel firmware, stopping")
        return MODEL, 156

    def num(self, name, timeout=0.34):
        p = self.query("get " + name, b"\x71", timeout)
        if p and len(p) == 5 and p[0] == 0x71:
            return int.from_bytes(p[1:], "little")
        return None

    def page(self):
        f = self.query("sendme", b"\x66")
        return f[1] if f and len(f) == 2 and f[0] == 0x66 else None

    def ack(self, cmd, timeout=0.3):
        self.clear()
        self.send(cmd)
        f = self.until(lambda x: len(x) == 1 and x[0] in RET, timeout)
        return f[0] if f else None

    def require(self, cmd):
        status = self.ack(cmd)
        if status != 1:
            raise LinkError("Panel rejected " + cmd.partition(" ")[0] + " code " + str(status))

    def batch(self, commands, progress=None):
        """Bound the total bytes in flight and require each drawing ACK."""
        self.clear()
        cmds = []
        used = 0

        def flush(lines):
            self.send(*lines)
            deadline = time.monotonic() + 0.65 + sum(len(s) + 3 for s in lines) / 8000.0
            for text in lines:
                f = self.until(lambda x: len(x) == 1 and x[0] in RET, deadline - time.monotonic())
                if f != b"\x01":
                    raise LinkError(
                        "LCD acknowledgement {} on {}".format(
                            f[0] if f else "timeout", text.split()[0]
                        )
                    )

        fast = self.io.rate >= 921600
        for c in commands:
            size = len(c) + 3
            if used + size > (806 if fast else 360) or len(cmds) >= (36 if fast else 12):
                flush(cmds)
                if progress and not progress():
                    return False
                cmds = []
                used = 0
            cmds.append(c)
            used += size
        if cmds:
            flush(cmds)
        return True

    def take_screen(self):
        model, fw, ini = self.baseline()
        if ini["page"] != 66 or ini["bkcmd"] not in range(4) or ini["sendxy"] not in (0, 1):
            raise LinkError("Stock startup page 66 and known initial settings required")
        self.took = True
        self.set_ok()
        self.require("tsw 255,0")
        self.require("sendxy=1")
        if self.num("sendxy") != 1:
            raise LinkError("Touch reporting unavailable")
        self.rebooted = False
        self.events.clear()
        return model, fw, ini

    def baseline(self):
        model, version = self.identify()
        if not self.initial:
            self.initial = {
                "page": self.page(),
                "bkcmd": self.num("bkcmd"),
                "dim": self.num("dim"),
                "sendxy": self.num("sendxy"),
            }
        return model, version, self.initial.copy()

    def set_ok(self):
        self.send("bkcmd=3")
        self.wait(0.05)
        if self.num("bkcmd") != 3:
            raise LinkError("Cannot enable temporary acknowledgements")

    def restore(self, redraw=False):
        if not self.initial:
            return
        ini = self.initial
        if redraw:
            self.send("ref_star", "sendxy=0", "tsw 255,1")
            self.wait(0.07)
            if ini["page"] == 66 and self.page() == 66:
                self.send("page 66")
                self.wait(0.24)
        if ini["dim"] and 1 <= ini["dim"] <= 100 and self.num("dim") != ini["dim"]:
            self.send("dim=" + str(ini["dim"]))
        if ini["sendxy"] in (0, 1):
            self.send("sendxy=" + str(ini["sendxy"]))
        if ini["bkcmd"] in range(4):
            self.send("bkcmd=" + str(ini["bkcmd"]))
        self.wait(0.10)
        if self.original_rate and self.io.rate != self.original_rate:
            self.change_rate(self.original_rate)
        self.took = False
