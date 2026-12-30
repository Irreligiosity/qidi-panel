"""A small, local-only Moonraker client. Read-only unless explicitly armed."""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from dataclasses import replace
from http.client import HTTPConnection, HTTPException
from urllib.parse import quote, urlencode

from .machine import (
    F_NAMES,
    FANS,
    HEATERS,
    VIEW,
    Blocked,
    File,
    Status,
    gcode_path,
    number,
    plan,
    require,
    safe_path,
)
from .serialio import PORT
from .thumbnail import MAX_IMAGE


LOOPBACK = socket.inet_ntoa(socket.INADDR_LOOPBACK.to_bytes(4, "big"))


class Unavailable(Exception):
    pass


COMMAND_ROUTES = frozenset(
    (
        "/printer/gcode/script",
        "/printer/print/start",
        "/printer/print/pause",
        "/printer/print/resume",
        "/printer/print/cancel",
        "/printer/emergency_stop",
        "/printer/firmware_restart",
    )
)


class LocalAPI:
    def __init__(self, port=7125, api_key="", controls=False):
        self.port = int(port)
        self._token = api_key
        self.controls = controls

    def _request(self, route, payload=None, timeout=2.0, limit=4 * 1024 * 1024, raw=False):
        if not route.startswith(("/printer/", "/server/")):
            raise ValueError("Unknown API path")
        if payload is not None:
            require(self.controls, "View only")
            if route == "/server/spoolman/proxy":
                require(payload.get("request_method") == "GET", "Read only proxy")
            else:
                require(self.controls and route in COMMAND_ROUTES, "View only")
        elif route.split("?", 1)[0] in COMMAND_ROUTES:
            raise Blocked("Unsupported command method")
        headers = {"Accept": "image/*" if raw else "application/json", "Connection": "close"}
        body = None
        if self._token:
            headers["X-Api-Key"] = self._token
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, allow_nan=False).encode("utf-8")
        con = HTTPConnection(LOOPBACK, self.port, timeout=timeout)
        try:
            con.request("POST" if body is not None else "GET", route, body=body, headers=headers)
            response = con.getresponse()
            if response.status != 200:
                if response.status in (401, 403):
                    raise Unavailable("Moonraker authorization required")
                raise Unavailable(f"Moonraker HTTP {response.status}")
            data = response.read(limit + 1)
            if len(data) > limit:
                raise Unavailable("Response too large")
            if raw:
                return data
            result = json.loads(data)
            if not isinstance(result, dict) or "error" in result or "result" not in result:
                raise Unavailable("Moonraker returned an error")
            return result["result"]
        except (OSError, HTTPException, ValueError, RecursionError):
            raise Unavailable("Moonraker connection failed") from None
        finally:
            con.close()

    def get(self, route, **params):
        return self._request(route + ("?" + urlencode(params) if params else ""))

    def query(self, objects):
        route = "/printer/objects/query?" + "&".join(quote(k, safe="=,") for k in objects)
        answer = self.get(route)
        if not isinstance(answer, dict) or not isinstance(answer.get("status"), dict):
            raise Unavailable("Missing printer status")
        return answer["status"]

    def files(self):
        rows = self.get("/server/files/list", root="gcodes")
        if not isinstance(rows, list):
            raise Unavailable("File list unavailable")
        records = [
            File(f["path"], int(number(f.get("size"))), number(f.get("modified")))
            for f in rows
            if isinstance(f, dict) and gcode_path(f.get("path")) and number(f.get("size")) > 0
        ]
        return tuple(sorted(records, key=lambda f: (-f.modified, f.path.casefold())))

    def metadata(self, f):
        require(gcode_path(f.path), "Unsupported file")
        info = self.get("/server/files/metadata", filename=f.path)
        if not isinstance(info, dict):
            raise Unavailable("Missing metadata")
        if f.size and info.get("size", f.size) != f.size:
            raise Unavailable("File has changed")
        return info

    def thumbnail(self, path):
        if not safe_path(path) or not path.lower().endswith((".png", ".jpg", ".jpeg")):
            raise Unavailable("Unsupported thumbnail path")
        return self._request(
            "/server/files/gcodes/" + quote(path, safe="/"), raw=True, limit=MAX_IMAGE
        )

    def spool(self):
        try:
            status = self.get("/server/spoolman/status")
            sid = status.get("spool_id")
            if not isinstance(sid, int) or sid <= 0:
                return None, None
        except (Unavailable, TypeError, AttributeError):
            return None, None
        if not self.controls:
            return sid, None
        try:
            info = self._request(
                "/server/spoolman/proxy", {"request_method": "GET", "path": f"/v1/spool/{sid}"}
            )
            if isinstance(info.get("response"), dict):
                info = info["response"]
            return sid, number(info.get("remaining_weight"), None)
        except (Unavailable, TypeError, AttributeError):
            return sid, None

    def send(self, request):
        require(self.controls and request.endpoint in COMMAND_ROUTES, "View only")
        # Deliberately never retry a POST. Even a timeout might have executed.
        return self._request(
            request.endpoint,
            request.body,
            timeout=3 if request.endpoint.endswith("emergency_stop") else 45,
        )


def identity(cfg):
    """Recognise this modified X-Plus 3 using configuration, not USB IDs."""
    if (cfg.get("printer") or {}).get("kinematics") != "corexy":
        return False
    for key, values in cfg.items():
        if key == "mcu" or key.startswith("mcu "):
            port = values.get("serial")
            if port and os.path.realpath(port) == os.path.realpath(PORT):
                return False
    for axis in "xyz":
        high = number((cfg.get("stepper_" + axis) or {}).get("position_max"))
        if not 275 <= high <= 290:
            return False
    return all(
        k in cfg
        for k in (
            "extruder",
            "heater_bed",
            "virtual_sdcard",
            "heater_generic chamber",
            "output_pin caselight",
            "fan_generic part_cooling_fan",
        )
    )


class Printer:
    """Status discovery and a new validation for each deliberate command."""

    def __init__(self, api, allowed_macros=()):
        self.api = api
        self.allowed = tuple(allowed_macros)
        self.names = ()
        self.config = {}
        self.have = frozenset()
        self.macros = ()
        self.last_scan = 0.0
        self.profile_ok = False
        self.spool = (None, None)
        self.lock = threading.RLock()
        self.epoch = 0
        self.last_state = ""
        self.last_status = None

    def discover(self):
        listing = self.api.get("/printer/objects/list")["objects"]
        if not isinstance(listing, list):
            raise Unavailable("Invalid printer object list")
        self.names = tuple(name for name in VIEW if name in listing)
        self.names += tuple(
            name
            for name in listing
            if name.startswith("temperature_sensor ")
            and "carto" in name.lower()
            and ("mcu" in name.lower() or "coil" in name.lower())
        )
        cfg = self.api.query(("configfile=settings",))["configfile"]["settings"]
        self.profile_ok = identity(cfg)
        self.config = {
            k: {param: (cfg.get(k) or {}).get(param) for param in ("max_temp", "min_extrude_temp")}
            for k in HEATERS
        }
        self.config[FANS[1]] = {"pin": (cfg.get(FANS[1]) or {}).get("pin")}
        help_table = self.api.get("/printer/gcode/help")
        self.have = frozenset(help_table)
        allowed = {m.upper() for m in self.allowed}
        self.macros = tuple(
            sorted(m for m in allowed if m in self.have and "gcode_macro " + m.lower() in cfg)
        )
        self.last_scan = time.monotonic()

    def snapshot(self, force=False):
        with self.lock:
            info = self.api.get("/server/info")
            state = info.get("klippy_state", "offline")
            if state != self.last_state:
                self.epoch += 1
                self.last_scan = 0
            self.last_state = state
            if state != "ready":
                return Status(
                    epoch=self.epoch,
                    link=state
                    if state in ("error", "startup", "shutdown", "disconnected")
                    else "offline",
                    seen=time.monotonic(),
                )
            if force or not self.last_scan or time.monotonic() - self.last_scan > 120:
                self.discover()
            result = self.api.query(self.names)
            required = {
                "webhooks": "state",
                "print_stats": "state",
                "idle_timeout": "state",
                "toolhead": "homed_axes",
                "gcode_move": "gcode_position",
                "virtual_sdcard": "is_active",
                "pause_resume": "is_paused",
            }
            if not all(key in (result.get(obj) or {}) for obj, key in required.items()):
                raise Unavailable("Incomplete safety status")
            status = Status.from_objects(result, self.config, self.have, self.macros, *self.spool)
            if status.link != "ready":
                self.last_scan = 0
            if status.state not in (
                "standby",
                "complete",
                "cancelled",
                "error",
                "printing",
                "paused",
            ):
                raise Unavailable("Unknown printer state")
            if not self.profile_ok:
                return replace(status, link="mismatch", epoch=self.epoch)
            old = self.last_status
            if old and (
                old.filename != status.filename
                or old.working != status.working
                or (status.working and old.elapsed > status.elapsed + 1)
            ):
                self.epoch += 1
            self.last_status = replace(status, epoch=self.epoch)
            return self.last_status

    def disconnected(self):
        with self.lock:
            self.last_scan = 0.0
            self.last_state = "offline"
            self.epoch += 1

    def execute(self, a, expected, stamp, valid=lambda: True):
        require(self.api.controls, "View only")
        if a.op == "estop":
            require(self.profile_ok, "Printer not verified")
            return self.api.send(plan(a, expected))
        require(expected.fresh, "Printer data expired")
        with self.lock:
            files = self.api.files() if a.op == "start" else ()
            current = self.snapshot(
                force=a.op in ("home", "macro", "carto", "start", "temperature", "preset", "fan")
            )
            require(self.profile_ok, "Printer not verified")
            require(expected.fresh, "Printer data expired")
            require(
                stamp == self.epoch == expected.epoch and current.link == expected.link,
                "Printer reconnected. Check again",
            )
            require(
                (expected.working, expected.filename, expected.state)
                == (current.working, current.filename, current.state),
                "Print changed. Try again",
            )
            if a.op in ("speed", "flow", "light"):
                require(
                    getattr(expected, a.op) == getattr(current, a.op), "Value changed. Try again"
                )
            if a.op == "fan":
                i = F_NAMES.index(a.key)
                require(expected.fans[i] == current.fans[i], "Fan changed. Try again")
            if a.op == "zoffset":
                require(expected.offset == current.offset, "Offset changed. Try again")
            req = plan(a, current, files)
        require(valid(), "Screen reconnected")
        return self.api.send(req)
