"""Network/file jobs run outside the touch loop. No action is queued for reconnection."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict, deque

from .machine import Blocked, Details, Status, plan
from .moon import Printer, Unavailable
from .previews import PreviewCancelled, Previews


def worker(label, fn, *args):
    t = threading.Thread(name=label, target=fn, args=args, daemon=True)
    t.start()
    return t


class MoonBackend:
    def __init__(self, api, gcodes, cache, macros=(), toolpath=True, interval=0.95):
        self.mode = "LIVE" if api.controls else "VIEW"
        self.api = api
        self.printer = Printer(api, macros)
        self.previews = Previews(api, gcodes, cache, toolpath)
        self.status = Status()
        self.files = ()
        self.results = deque(maxlen=8)
        self.details = OrderedDict()
        self.wanted = None
        self._part_result = (None, {})
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._next_poll = threading.Event()
        self._refresh = threading.Event()
        self._preview = threading.Event()
        self._delay = interval
        self._running = False
        self._stopping = False
        self._threads = []
        self._actions = set()
        self._file_error = ""
        self._error = "Connecting to Moonraker"
        self.session = 0

    @property
    def pending(self):
        return self._running or self._stopping

    @property
    def error(self):
        return self._error or self._file_error

    def start(self):
        if self._threads:
            return
        self._threads = [
            worker("status", self._poll),
            worker("files", self._listing),
            worker("preview", self._render),
        ]

    def tick(self):
        pass

    def refresh(self):
        self._refresh.set()

    def close(self):
        self._stop.set()
        self.detach()
        self._next_poll.set()
        self._preview.set()
        self._refresh.set()
        deadline = time.monotonic() + 3
        with self._lock:
            threads = self._threads + list(self._actions)
        for t in threads:
            t.join(max(0, deadline - time.monotonic()))

    def detach(self):
        """Invalidate work that has not reached the dispatcher if the LCD is removed."""
        with self._lock:
            self.session += 1
            self.wanted = None
            self._part_result = (None, {})
            self.results.clear()

    def _poll(self):
        while not self._stop.is_set():
            self._next_poll.clear()
            try:
                s = self.printer.snapshot()
                self.status = s
                self._error = (
                    "Check X-Plus 3 configuration"
                    if s.link == "mismatch"
                    else ""
                    if s.ready
                    else "Klipper " + s.label.lower()
                )
            except Exception as exc:
                self.status = Status()
                self.printer.disconnected()
                self._error = (
                    str(exc) if isinstance(exc, Unavailable) else "Incomplete printer response"
                )
            self._next_poll.wait(self._delay if self.status.ready else 2.0)

    def _listing(self):
        while not self._stop.is_set():
            self._refresh.clear()
            try:
                self.files = self.api.files()
                self._file_error = ""
            except Exception:
                self._file_error = "Cannot read print files"
                self.files = ()
            try:
                self.printer.spool = self.api.spool()
            except Exception:
                self.printer.spool = (None, None)
            self._refresh.wait(20)

    def detail(self, f):
        with self._lock:
            if self.wanted != f:
                self.wanted = f
                if f.key not in self.details or self.details[f.key].loading:
                    self._preview.set()
            if f.key in self.details:
                self.details.move_to_end(f.key)
                return self.details[f.key]
            return Details(f, loading=True)

    def part_previews(self, f, epoch):
        """One in-memory plate per job. Never wait for the renderer on a tap."""
        request = (f, epoch)
        with self._lock:
            done, images = self._part_result
            if request != self.wanted:
                self.wanted = request
                if request != done:
                    self._preview.set()
            return images if request == done else None

    def _render(self):
        while not self._stop.is_set():
            self._preview.wait()
            self._preview.clear()
            f = self.wanted
            if self._stop.is_set():
                return
            if f is None:
                continue

            def cancel(f=f):
                return self.wanted != f or self._stop.is_set()

            if isinstance(f, tuple):
                try:
                    images = self.previews.parts(f[0], cancel)
                except PreviewCancelled:
                    continue
                except Exception:
                    images = {}
                with self._lock:
                    if not cancel():
                        self._part_result = (f, images)
                continue

            def save(d, f=f):
                with self._lock:
                    self.details[f.key] = d
                    self.details.move_to_end(f.key)
                    while len(self.details) > 4:
                        self.details.popitem(last=False)

            try:
                save(self.previews.load(f, save, cancel))
            except PreviewCancelled:
                continue
            except Exception:
                save(Details(f, source="Preview unavailable"))

    def submit(self, a):
        if self.mode != "LIVE" or self._stop.is_set():
            raise Blocked("View only")
        emergency = a.op == "estop"
        with self._lock:
            if self._stopping or (self._running and not emergency):
                raise Blocked("Command in progress")
            s = self.status
            plan(a, s, self.files)
            if emergency:
                self._stopping = True
                self.session += 1
            else:
                self._running = True
            # Start under lock to prevent accepting the next tap before admission.
            t = threading.Thread(
                name="dispatch",
                target=self._execute,
                args=(a, s, self.printer.epoch, self.session),
                daemon=True,
            )
            self._actions.add(t)
            t.start()

    def _execute(self, a, expected, stamp, session):
        emergency = a.op == "estop"
        result = (False, "Check printer before retrying", a.op)

        def valid():
            return self.session == session and not self._stop.is_set()

        try:
            if not valid():
                return
            self.printer.execute(a, expected, stamp, valid)
            result = (
                True,
                {
                    "start": "Print accepted",
                    "pause": "Pause requested",
                    "resume": "Resume requested",
                    "cancel": "Cancel requested",
                    "estop": "Emergency stop sent",
                    "move": "Move accepted",
                    "firmware_restart": "Restart requested",
                    "carto": "Scan model loaded",
                }.get(a.op, "Command accepted"),
                a.op,
            )
        except Blocked as e:
            result = (False, str(e), a.op)
        except Exception:
            pass
        finally:
            self._next_poll.set()
            with self._lock:
                if emergency:
                    self._stopping = False
                else:
                    self._running = False
                if valid():
                    self.results.append(result)
                self._actions.discard(threading.current_thread())
