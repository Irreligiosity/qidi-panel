"""Linux raw UART transport. The service accepts the stock LCD port only."""

from __future__ import annotations

import os
import select
import stat
import time
from pathlib import Path

from .link import END, LinkError

PORT = "/dev/ttyS1"
RATES = (115200, 921600)


def console(port):
    name = Path(port).name
    words = Path("/proc/cmdline").read_text().split()
    active = Path("/sys/class/tty/console/active")
    return any(w.split(",")[0] == "console=" + name for w in words) or (
        active.exists() and name in active.read_text().split()
    )


def check_port(port=PORT):
    if port != PORT:
        raise LinkError("Only the stock X-Plus 3 LCD port is allowed")
    path = Path(port)
    if path.is_symlink() or not path.is_char_device():
        raise LinkError("Stock serial device missing")
    if console(port):
        raise LinkError("Serial console owns the LCD connector")
    if not os.access(port, os.R_OK | os.W_OK):
        raise LinkError("LCD port requires read/write access")


class Raw:
    def __init__(self, port=PORT, rate=115200):
        self.path = port
        self.rate = rate
        self.fd = None
        self.restore = None
        self.exclusive = False

    def __enter__(self):
        import fcntl
        import termios

        if not self.path.startswith("/dev/pts/"):
            check_port(self.path)
        self.fd = os.open(
            self.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOFOLLOW
        )
        try:
            if not stat.S_ISCHR(os.fstat(self.fd).st_mode) or not os.isatty(self.fd):
                raise LinkError("Expected a serial TTY")
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.ioctl(self.fd, termios.TIOCEXCL)
            self.exclusive = True
            self.restore = termios.tcgetattr(self.fd)
            self.set_rate(self.rate)
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def set_rate(self, rate):
        import termios

        if rate not in RATES:
            raise ValueError("Unsupported rate")
        speed = getattr(termios, "B" + str(rate))
        opts = termios.tcgetattr(self.fd)
        opts[:6] = [0, 0, termios.CREAD | termios.CLOCAL | termios.CS8, 0, speed, speed]
        opts[6][termios.VMIN] = 0
        opts[6][termios.VTIME] = 0
        try:
            termios.tcsetattr(self.fd, termios.TCSANOW, opts)
        except termios.error as e:
            raise LinkError("UART configuration unavailable") from e
        if termios.tcgetattr(self.fd)[4:6] != [speed, speed]:
            raise LinkError("UART did not accept rate")
        termios.tcflush(self.fd, termios.TCIFLUSH)
        self.rate = rate

    def send(self, commands):
        buf = memoryview(b"".join(cmd + END for cmd in commands))
        cutoff = time.monotonic() + 1.0 + len(buf) * 12 / self.rate
        while buf:
            left = cutoff - time.monotonic()
            if left <= 0 or not select.select([], [self.fd], [], left)[1]:
                raise LinkError("UART send timeout")
            try:
                n = os.write(self.fd, buf)
            except BlockingIOError:
                continue
            if not n:
                raise LinkError("UART closed during send")
            buf = buf[n:]

    def read(self, timeout):
        if not select.select([self.fd], [], [], max(0, timeout))[0]:
            return b""
        try:
            out = os.read(self.fd, 8192)
        except BlockingIOError:
            return b""
        if not out:
            raise LinkError("UART disconnected")
        return out

    def __exit__(self, *args):
        import fcntl
        import termios

        if self.fd is None:
            return
        try:
            if self.restore:
                try:
                    termios.tcsetattr(self.fd, termios.TCSANOW, self.restore)
                except (OSError, termios.error):
                    pass
            if self.exclusive:
                try:
                    fcntl.ioctl(self.fd, termios.TIOCNXCL)
                except OSError:
                    pass
        finally:
            os.close(self.fd)
            self.fd = None
