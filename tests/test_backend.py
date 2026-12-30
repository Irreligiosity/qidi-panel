"""Moonraker-shaped responses on an ephemeral loopback server. No LAN access."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

from bench.fixtures import sample_png
from qpanel.backend import MoonBackend
from qpanel.machine import (
    FANS,
    HEATERS,
    Action,
    Blocked,
    File,
    Request,
    Status,
    plan,
)
from qpanel.moon import COMMAND_ROUTES, LOOPBACK, LocalAPI, Printer, Unavailable
from qpanel.previews import Previews, local_path, paths


def settings():
    cfg = {
        "printer": {"kinematics": "corexy"},
        "virtual_sdcard": {"path": "~/printer_data/gcodes"},
        "output_pin caselight": {},
        "gcode_macro beep": {},
        "gcode_macro print_start": {},
    }
    for x in "xyz":
        cfg["stepper_" + x] = {"position_max": 280}
    for h, limit in zip(HEATERS, [360, 125, 65]):
        cfg[h] = {"max_temp": limit}
    cfg["extruder"]["min_extrude_temp"] = 170
    for fan, pin in zip(FANS, ["PD14", "PA8", "PA9"]):
        cfg[fan] = {"pin": pin}
    return cfg


def objects():
    state = {
        "webhooks": {"state": "ready"},
        "print_stats": {"state": "standby", "filename": "", "info": {}},
        "toolhead": {
            "homed_axes": "xyz",
            "position": [135.0, 140.0, 15.0, 0.0],
            "axis_minimum": [-11, -24, -6, 0],
            "axis_maximum": [280, 280, 280, 0],
        },
        "gcode_move": {
            "gcode_position": [135.0, 140.0, 15.0, 0],
            "speed_factor": 1,
            "extrude_factor": 1,
            "homing_origin": [0, 0, 0, 0],
        },
        "cartographer": {
            "scan": {"current_model": "default", "models": "default,cold"},
            "mcu": {"last_sample": {"temperature": 47.2}},
        },
        "temperature_sensor cartographer_mcu": {"temperature": 48.6},
        "temperature_sensor cartographer_coil": {"temperature": 47.2},
        "filament_switch_sensor fila": {"enabled": True, "filament_detected": True},
        "output_pin caselight": {"value": 1},
        "virtual_sdcard": {"is_active": False, "progress": 0},
        "idle_timeout": {"state": "Ready"},
        "pause_resume": {"is_paused": False},
        "bed_mesh": {"profile_name": "kamp", "probed_matrix": [[0.0, 0.15], [-0.1, 0.1]]},
        "exclude_object": {"objects": [{"name": "Part"}, {"name": "Tab"}], "excluded_objects": []},
    }
    for name, v in zip(HEATERS, (205, 55, 32)):
        state[name] = {"temperature": v, "target": 0, "power": 0.0}
    state["extruder"]["can_extrude"] = True
    for fan, rpm in zip(FANS, (0.6, 0.25, 0.0)):
        state[fan] = {"speed": rpm}
    return state


class Sim:
    def __init__(self):
        self.data = objects()
        self.cfg = settings()
        self.status = "ready"
        self.file = "Orca jobs/Ring #4 & 3+.gcode"
        self.files = [
            {"path": self.file, "size": 3201, "modified": 1700000100.5},
            {"path": "../not.gcode", "size": 5},
            {"path": "sub/a.txt", "size": 23},
            {"path": "Old file.gcode", "size": 892, "modified": 1700000000},
        ]
        self.commands = []
        self.requests = []
        self.http_errors = {}
        self.png = sample_png(1)
        self.meta = {
            "estimated_time": 11493,
            "object_height": 47.2,
            "layer_height": 0.2,
            "filament_weight_total": 78.5,
            "filament_type": "ASA",
            "size": 3201,
            "thumbnails": [
                {
                    "width": 320,
                    "height": 320,
                    "size": len(self.png),
                    "relative_path": ".thumbs/Ring #4 & 3+.png",
                }
            ],
        }

    def dispatch(self, path, q, body):
        if path == "/server/info":
            return {"klippy_state": self.status}
        if path == "/printer/objects/list":
            return {"objects": list(self.data) + ["configfile"]}
        if path == "/printer/objects/query":
            if "configfile" in q:
                return {"status": {"configfile": {"settings": self.cfg}}}
            return {"eventtime": 1002.1, "status": {k: self.data[k] for k in q if k in self.data}}
        if path == "/printer/gcode/help":
            return {
                k: "Help"
                for k in ("BEEP", "PRINT_START", "CARTOGRAPHER_SCAN_MODEL", "EXCLUDE_OBJECT")
            }
        if path == "/server/spoolman/status":
            return {"spool_id": 7}
        if path == "/server/spoolman/proxy":
            if body == {"request_method": "GET", "path": "/v1/spool/7"}:
                return {"response": {"remaining_weight": 133.55}}
            raise ValueError()
        if path == "/server/files/list":
            return self.files
        if path == "/server/files/metadata" and q.get("filename") == [self.file]:
            return self.meta
        if path == "/server/files/gcodes/Orca jobs/.thumbs/Ring #4 & 3+.png":
            return self.png
        if path.startswith("/printer/") and body is not None:
            self.commands.append((path, body))
            return "ok"
        raise ValueError()


class Handler(BaseHTTPRequestHandler):
    def service(self):
        sim = self.server.stub
        parsed = urlsplit(self.path)
        route = unquote(parsed.path)
        q = parse_qs(parsed.query, keep_blank_values=True)
        sim.requests.append((self.command, route))
        body = (
            json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            if self.command == "POST"
            else None
        )
        if route in sim.http_errors:
            self.send_error(sim.http_errors[route])
            return
        try:
            x = sim.dispatch(route, q, body)
        except ValueError:
            self.send_error(404)
            return
        packet = x if isinstance(x, bytes) else json.dumps({"result": x}).encode()
        self.send_response(200)
        self.send_header(
            "Content-Type", "image/png" if isinstance(x, bytes) else "application/json"
        )
        self.send_header("Content-Length", str(len(packet)))
        self.end_headers()
        self.wfile.write(packet)

    do_GET = service
    do_POST = service

    def log_message(self, *_):
        pass


def wait_until(predicate, timeout=4.0):
    end = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > end:
            raise AssertionError("Timed out waiting for local stub")
        time.sleep(0.025)


class Loopback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer((LOOPBACK, 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(2)

    def setUp(self):
        self.sim = self.server.stub = Sim()
        self.api = LocalAPI(self.server.server_port, controls=True)
        self.printer = Printer(self.api, ("BEEP", "BEEP_OFF"))

    def test_snapshot(self):
        s = self.printer.snapshot()
        self.assertTrue(s.ready)
        self.assertTrue(s.idle)
        self.assertEqual(s.model, "default")
        self.assertEqual(s.models, ("cold", "default"))
        self.assertEqual(s.macros, ("BEEP",))
        self.assertTrue(s.blower_verified)
        self.assertEqual(s.probe_temps, (47.2, 48.6))
        self.assertEqual(s.limits, (335, 120, 65))
        self.assertEqual(self.api.spool(), (7, 133.55))
        self.assertFalse(self.sim.commands)

    def test_arming_needs_real_heater_telemetry(self):
        self.assertTrue(self.printer.snapshot().heater_targets_off)
        for key in HEATERS:
            original = self.sim.data[key].copy()
            for target in (None, False, "0", 0.1, 20):
                self.sim.data[key]["target"] = target
                self.assertFalse(self.printer.snapshot().heater_targets_off)
            self.sim.data[key] = {"target": 0}
            self.assertFalse(self.printer.snapshot().heater_targets_off)
            self.sim.data[key] = original
        self.assertFalse(self.sim.commands)

    def test_files_and_artwork(self):
        rows = self.api.files()
        self.assertEqual(len(rows), 2)
        f = rows[0]
        self.assertEqual(f.path, self.sim.file)
        with tempfile.TemporaryDirectory() as d:
            p = Previews(self.api, d, Path(d) / "cache")
            info = p.load(f)
            self.assertTrue(info.image)
            self.assertEqual(info.source, "Moonraker preview")
            self.assertEqual(info.layers, 236)
            self.sim.png = b"broken"
            self.assertEqual(info.image, p.load(f).image)
            self.assertIsNone(p.load(replace(f, modified=f.modified + 1)).image)
        self.assertFalse(self.sim.commands)

    def test_discovery_mismatch(self):
        self.sim.cfg["stepper_x"]["position_max"] = 320
        self.assertEqual(self.printer.snapshot().link, "mismatch")
        self.sim.data.pop("print_stats")
        self.assertRaises(Unavailable, self.printer.snapshot, True)
        self.assertFalse(self.sim.commands)

    def test_view_only(self):
        api = LocalAPI(self.api.port, controls=False)
        p = Printer(api)
        s = p.snapshot()
        for a in (Action("light", value=0), Action("estop"), Action("home", "XYZ")):
            self.assertRaises(Blocked, p.execute, a, s, p.epoch)
            self.assertRaises(Blocked, api.send, plan(a, s))
        self.assertFalse(self.sim.commands)

    def test_queued_control_cancelled(self):
        p = self.printer
        s = p.snapshot()
        a = Action("home", "XYZ")
        self.assertRaises(Blocked, p.execute, a, s, p.epoch, lambda: False)
        self.sim.data["print_stats"]["state"] = "printing"
        self.assertRaises(Blocked, p.execute, a, s, p.epoch)
        self.assertFalse(self.sim.commands)

    def test_job_file_changed(self):
        p = self.printer
        s = p.snapshot()
        f = self.api.files()[0]
        a = Action("start", f.path, target=f.key)
        self.sim.files[0]["modified"] += 1
        self.assertRaises(Blocked, p.execute, a, s, p.epoch)
        self.assertFalse(self.sim.commands)
        self.sim.files[0]["modified"] -= 1
        p.execute(a, s, p.epoch)
        self.assertEqual(self.sim.commands, [("/printer/print/start", {"filename": self.sim.file})])

    def test_real_fan_map(self):
        p = self.printer
        s = p.snapshot()
        a = Action("fan", "Cartographer", 30)
        p.execute(a, s, p.epoch)
        self.assertEqual(
            self.sim.commands.pop(),
            ("/printer/gcode/script", {"script": "SET_FAN_SPEED FAN=cartographer_fan SPEED=0.300"}),
        )
        self.sim.cfg[FANS[1]]["pin"] = "PA9"
        self.assertRaises(Blocked, p.execute, a, s, p.epoch)
        self.sim.data["fan_generic auxiliary_cooling_fan"] = self.sim.data.pop(FANS[1])
        self.sim.cfg["fan_generic auxiliary_cooling_fan"] = self.sim.cfg.pop(FANS[1])
        s = p.snapshot(True)
        self.assertIsNone(s.fans[1])
        self.assertFalse(s.blower_verified)
        self.assertRaises(Blocked, p.execute, a, s, p.epoch)
        self.assertFalse(self.sim.commands)

    def test_job_switch_and_offline(self):
        p = self.printer
        self.sim.data["print_stats"].update(state="printing", filename=self.sim.file)
        s = p.snapshot()
        self.assertRaises(Blocked, plan, Action("fan", "Cartographer", 0), s)
        p.execute(Action("pause", target=(s.filename,)), s, p.epoch)
        self.sim.data["print_stats"]["filename"] = "other.gcode"
        self.assertRaises(Blocked, p.execute, Action("cancel", target=(s.filename,)), s, p.epoch)
        self.sim.status = "disconnected"
        self.assertRaises(Blocked, p.execute, Action("light", value=0), s, p.epoch)
        p.execute(Action("estop"), s, p.epoch)
        self.assertEqual(
            [cmd[0] for cmd in self.sim.commands],
            ["/printer/print/pause", "/printer/emergency_stop"],
        )

    def test_no_retry(self):
        p = self.printer
        s = p.snapshot()
        self.sim.http_errors["/printer/gcode/script"] = 500
        self.assertRaises(Unavailable, p.execute, Action("light", value=0), s, p.epoch)
        self.assertEqual(self.sim.requests.count(("POST", "/printer/gcode/script")), 1)

    def test_threads(self):
        with tempfile.TemporaryDirectory() as d:
            b = MoonBackend(self.api, d, None, interval=0.12)
            b.start()
            try:
                wait_until(lambda: b.status.ready and b.files and b.status.spool)
                f = b.files[0]
                b.detail(f)
                wait_until(lambda: b.detail(f).image)
                b.submit(Action("fan", "Part", 55))
                wait_until(lambda: b.results)
                self.assertTrue(b.results.popleft()[0])
                self.sim.http_errors["/server/info"] = 503
                wait_until(lambda: not b.status.ready)
                self.assertRaises(Blocked, b.submit, Action("home", "XYZ"))
                self.assertEqual(len(self.sim.commands), 1)
            finally:
                b.close()


class Safety(unittest.TestCase):
    def setUp(self):
        self.s = Status.from_objects(
            objects(), settings(), {"EXCLUDE_OBJECT", "CARTOGRAPHER_SCAN_MODEL", "BEEP"}, ("BEEP",)
        )

    def test_view_blocks_all_command_routes_before_opening_a_socket(self):
        api = LocalAPI()
        self.assertFalse(api.controls)
        with patch("qpanel.moon.HTTPConnection") as connection:
            for route in sorted(COMMAND_ROUTES):
                with self.subTest(route=route):
                    self.assertRaises(Blocked, api.send, Request(route))
                    self.assertRaises(Blocked, api._request, route, {})
                    self.assertRaises(Blocked, api._request, route + "?test")
            self.assertRaises(
                Blocked, api._request, "/server/spoolman/proxy", {"request_method": "GET"}
            )
            connection.assert_not_called()

    def test_limits(self):
        s = self.s
        for bad in [
            Action("move", "Z", -25),
            Action("move", "Y", 50),
            Action("temperature", "Chamber", 66),
            Action("temperature", "Nozzle", 336),
            Action("temperature", "Bed", 121),
            Action("temperature", "Bed", float("nan")),
            Action("move", "XY", 5),
            Action("home", "Z\nG28"),
            Action("extrude", "2", 50),
            Action("extrude", "10", 1),
            Action("fan", "Cartographer", 105),
            Action("fan", "Auxiliary", 0),
            Action("macro", "PRINT_START"),
            Action("speed", value=300),
            Action("flow", value=-1),
            Action("zoffset", value=0.05),
            Action("carto", "a\nM112"),
        ]:
            with self.subTest(bad=bad):
                self.assertRaises(Blocked, plan, bad, s)
        self.assertRaises(Blocked, plan, Action("move", "X", 5), replace(s, homed=frozenset()))
        self.assertRaises(Blocked, plan, Action("extrude", "2", 1), replace(s, can_extrude=False))
        self.assertRaises(Blocked, plan, Action("preset", "ASA"), replace(s, busy=True))
        self.assertRaises(Blocked, plan, Action("home", "XYZ"), replace(s, seen=s.seen - 6))

    def test_plans(self):
        s = self.s
        for action, term in [
            (Action("move", "X", 1), "G1 X1 F3000"),
            (Action("home", "XYZ"), "G28"),
            (Action("fan", "Exhaust", 40), "chamber_exhaust_fan"),
            (Action("carto", "cold"), "LOAD=cold"),
            (Action("speed", value=90), "M220 S90"),
            (Action("flow", value=102), "M221 S102"),
            (Action("macro", "BEEP"), "BEEP"),
            (Action("cool"), "TURN_OFF_HEATERS"),
            (Action("preset", "ASA"), "chamber TARGET=50"),
            (Action("light", value=1), "caselight VALUE=1"),
            (Action("extrude", "2", -5), "G1 E-5 F120"),
        ]:
            self.assertIn(term, plan(action, s).body["script"])
        s = replace(s, state="printing", busy=True, filename="x.gcode")
        self.assertIn("Z_ADJUST=-0.025", plan(Action("zoffset", value=-0.025), s).body["script"])
        self.assertIn(
            "NAME=Part", plan(Action("exclude", "Part", target=(s.filename,)), s).body["script"]
        )

    def test_path(self):
        for name in [
            "../no.gcode",
            "/etc/q.gcode",
            "a\\b.gcode",
            "sub/file\n.gcode",
            "test.cfg",
            "x/./p.gcode",
        ]:
            f = File(name)
            self.assertRaises(Blocked, plan, Action("start", name, target=f.key), self.s, [f])
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(local_path(d, "../file"))
        self.assertEqual(
            paths({"thumbnails": [{"relative_path": "../p.png"}]}, File("d/filename.gcode")), []
        )
