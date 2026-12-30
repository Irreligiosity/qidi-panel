"""Unprivileged Linux service. Does not start, stop, or restart Klipper at boot."""

from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path

from . import __version__
from .backend import MoonBackend
from .link import MODEL, LinkError, Panel
from .moon import LocalAPI
from .runtime import DisplayLoop
from .serialio import PORT, RATES, Raw

HOME = Path.home()
CONFIG = HOME / ".config/qidi-panel"
DATA = HOME / ".local/share/qidi-panel"
RUNTIME = Path("/run/qidi-panel")
CACHE = Path("/var/cache/qidi-panel")
DEFAULTS = {
    "port": 7125,
    "baud": 921600,
    "macros": ["BEEP", "BEEP_ON", "BEEP_OFF"],
    "toolpath": True,
}
ENABLE = "qidi-panel-controls-v1"
LOG = logging.getLogger("qidi-panel")


def read_settings(directory=CONFIG):
    path = directory / "settings.json"
    cfg = dict(DEFAULTS)
    if path.is_file():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict) or not set(loaded) <= set(DEFAULTS):
            raise ValueError("Invalid settings")
        cfg.update(loaded)
    if type(cfg["port"]) is not int or not 1 <= cfg["port"] <= 65535:
        raise ValueError("Invalid port")
    if cfg["baud"] not in RATES or type(cfg["toolpath"]) is not bool:
        raise ValueError("Invalid display options")
    if not isinstance(cfg["macros"], list) or any(not isinstance(m, str) for m in cfg["macros"]):
        raise ValueError("Invalid macro names")
    token = directory / "moonraker.key"
    if token.is_file() and token.stat().st_mode & 0o077:
        raise ValueError("Protect moonraker.key with chmod 600")
    key = token.read_text(encoding="ascii").strip() if token.is_file() else ""
    enabled = directory / "controls.enabled"
    live = enabled.is_file() and enabled.read_text(encoding="utf-8").strip() == ENABLE
    return cfg, LocalAPI(cfg["port"], key, live)


def status_file(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or abs(time.monotonic() - float(data["uptime"])) > 10:
            return {}
        return data
    except (KeyError, ValueError, TypeError, OSError):
        return {}


class Health:
    def __init__(self, runtime=RUNTIME, release=None):
        self.path = runtime / "health.json"
        self.release = release or Path(__file__).resolve().parent.parent.name
        self.last = 0.0
        self.total = 0

    def mark(self, state, backend, p=None, force=False):
        now = time.monotonic()
        if not force and now - self.last < 2.5:
            return
        self.last = now
        s = backend.status
        message = dict(
            uptime=round(now, 2),
            version=__version__,
            release=self.release,
            display=state,
            mode=backend.mode,
            klipper=s.label,
            baud=p.io.rate if p else 0,
            pages_ok=bool(p and p.took),
            taps=self.total,
            pid=os.getpid(),
        )
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(message, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self.path)


class FastLinkError(LinkError):
    """This screen identified correctly but failed after fast mode was selected."""


def attach(p, rate):
    """Only a positively identified screen on the stock startup page is taken over."""
    model, version, initial = p.take_screen()
    if p.io.rate == 921600:
        # Recover a previous instance interrupted before graceful shutdown.
        p.original_rate = 115200
    if initial["bkcmd"] == 3 and initial["sendxy"] == 1:
        p.initial.update(bkcmd=2, sendxy=0, dim=100)
    if rate == 921600 and p.io.rate != rate:
        # Prove the local Linux driver accepts this speed before changing the LCD.
        try:
            p.local_rate(rate)
        finally:
            p.local_rate(115200)
    if rate != p.io.rate:
        p.change_rate(rate)
    if p.page() != 66 or p.num("sendxy") != 1:
        raise LinkError("Lost the display after changing speed")
    return version


def serve_once(io, backend, health, stop, rate=921600):
    p = Panel(io)
    try:
        version = attach(p, rate)
        LOG.info(
            "LCD %s firmware %s connected at %d in %s mode", MODEL, version, io.rate, backend.mode
        )

        def event(kind, *args):
            if kind == "touch":
                health.total += 1

        loop = DisplayLoop(p, backend, event)
        loop.update()
        loop.guard(force=True)
        health.mark("ready", backend, p, True)
        while not stop.is_set():
            loop.step()
            health.mark("ready", backend, p)
    except (LinkError, OSError) as e:
        if p.took and rate == 921600 and not p.rebooted:
            raise FastLinkError("Fast serial session failed") from e
        raise
    finally:
        backend.detach()
        if p.took and not p.rebooted:
            try:
                p.restore(True)
            except Exception:
                LOG.warning("LCD did not answer during release")
        health.mark("stopped" if stop.is_set() else "waiting", backend, force=True)


def run(backend, health, stop, rate, open_port=Raw):
    backend.start()
    trials = 0
    fast_failures = 0
    try:
        while not stop.is_set():
            health.mark("waiting", backend, force=True)
            # Standard baud first. A previous instance may have left volatile fast mode.
            candidate = 921600 if trials % 3 == 2 else 115200
            try:
                with open_port(PORT, candidate) as io:
                    serve_once(io, backend, health, stop, rate)
            except (LinkError, OSError) as e:
                if isinstance(e, FastLinkError):
                    fast_failures += 1
                    if fast_failures >= 2:
                        rate = 115200
                        LOG.warning(
                            "Using the stock 115200 baud rate until the next service restart"
                        )
                if trials < 3 or trials % 12 == 0:
                    LOG.warning(
                        "Waiting for stock LCD (%s)",
                        str(e) if isinstance(e, LinkError) else type(e).__name__,
                    )
                trials += 1
            if not stop.is_set():
                stop.wait(min(5.0, 1.0 + trials / 3.0))
    finally:
        backend.close()
        health.mark("stopped", backend, force=True)


def main():
    if not sys.platform.startswith("linux") or os.geteuid() == 0:
        raise SystemExit("Run as the non-root Linux print user")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    cfg, api = read_settings()
    backend = MoonBackend(
        api, HOME / "printer_data/gcodes", CACHE, macros=cfg["macros"], toolpath=cfg["toolpath"]
    )
    run(backend, Health(), stop, cfg["baud"])


if __name__ == "__main__":
    main()
