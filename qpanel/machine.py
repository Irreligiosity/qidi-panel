"""State projection and printer commands. No command is sent by this module."""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from .objectmap import regions

HEATERS = ("extruder", "heater_bed", "heater_generic chamber")
H_NAMES = ("Nozzle", "Bed", "Chamber")
H_TARGETS = ("extruder", "heater_bed", "chamber")
FANS = (
    "fan_generic part_cooling_fan",
    "fan_generic cartographer_fan",
    "fan_generic chamber_exhaust_fan",
)
F_NAMES = ("Part", "Cartographer", "Exhaust")
MATERIALS = {"PLA": (205, 60, 0), "PETG": (240, 80, 0), "ASA": (255, 100, 50)}
VIEW = (
    (
        "print_stats",
        "display_status",
        "virtual_sdcard",
        "pause_resume",
        "idle_timeout",
        "webhooks",
        "toolhead",
        "gcode_move",
        "bed_mesh",
        "cartographer",
        "filament_switch_sensor fila",
        "temperature_fan chamber",
        "output_pin caselight",
        "fan",
        "exclude_object",
    )
    + HEATERS
    + FANS
)


class Blocked(Exception):
    pass


def number(v, default=0):
    try:
        n = float(v)
        return n if math.isfinite(n) else default
    except (TypeError, ValueError):
        return default


def safe_path(s):
    if (
        not isinstance(s, str)
        or not s
        or len(s) > 512
        or "\\" in s
        or s.startswith("/")
        or any(ord(c) < 32 for c in s)
    ):
        return False
    return not any(i in ("..", ".", "") for i in s.split("/"))


def gcode_path(s):
    return safe_path(s) and s.lower().endswith((".gcode", ".gco", ".g"))


def vec(a, size=3):
    return tuple(number(x) for x in ((list(a or []) + [0] * size)[:size]))


def clamp(n, lo=0, hi=100):
    return min(hi, max(lo, n))


def motion(have="xyz"):
    return frozenset(i for i in have if i in "xyz")


def _names(models):
    if isinstance(models, str):
        models = models.split(",")
    return tuple(
        sorted(
            {
                str(m).strip()
                for m in (models or [])
                if re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", str(m).strip())
            }
        )
    )


@dataclass(frozen=True)
class File:
    path: str
    size: int = 0
    modified: float = 0

    @property
    def name(self):
        return PurePosixPath(self.path).stem

    @property
    def key(self):
        return (self.path, self.size, self.modified)


@dataclass(frozen=True)
class Details:
    file: File
    duration: int = 0
    filament_g: float = 0
    height: float = 0
    layers: int = 0
    layer: float = 0
    material: str = ""
    image: dict | None = field(default=None, repr=False, compare=False)
    source: str = ""
    loading: bool = False


@dataclass(frozen=True)
class Status:
    seen: float = 0.0
    epoch: int = 0
    name: str = "X-Plus 3"
    link: str = "offline"
    state: str = "standby"
    busy: bool = False
    filename: str = ""
    progress: float = 0.0
    elapsed: float = 0.0
    layer: int = 0
    layers: int = 0
    temps: tuple = (None, None, None)
    targets: tuple = (0, 0, 0)
    heater_targets_off: bool = False
    limits: tuple = (0, 0, 0)
    power: tuple = (0.0, 0.0, 0.0)
    homed: frozenset = frozenset()
    pos: tuple = (0.0, 0.0, 0.0)
    coord: tuple = (0.0, 0.0, 0.0)
    lower: tuple = (0.0, 0.0, 0.0)
    upper: tuple = (0.0, 0.0, 0.0)
    can_extrude: bool = False
    min_extrude: float = 170
    fans: tuple = (None, None, None)
    basic_fan: bool = False
    blower_verified: bool = False
    probe_temps: tuple = (None, None)
    light: bool | None = None
    speed: int = 100
    flow: int = 100
    offset: float = 0.0
    fila: bool | None = None
    model: str = ""
    models: tuple = ()
    mesh: tuple = ()
    mesh_name: str = ""
    macros: tuple = ()
    capabilities: frozenset = frozenset()
    spool: int | None = None
    remaining_g: float | None = None
    objects: tuple = ()
    regions: tuple = ()
    current_object: str = ""
    excluded: tuple = ()
    message: str = ""

    @property
    def working(self):
        return self.state in ("paused", "printing")

    @property
    def fresh(self):
        return self.seen > 0 and time.monotonic() - self.seen < 5

    @property
    def ready(self):
        return self.link == "ready" and self.fresh

    @property
    def idle(self):
        return self.ready and not self.busy and not self.working

    @property
    def label(self):
        if not self.fresh:
            return "Offline"
        if self.link != "ready":
            return self.link.title()
        if self.state in ("printing", "paused", "error"):
            return self.state.title()
        return "Busy" if self.busy else "Ready"

    @classmethod
    def from_objects(cls, o, cfg, cap=(), macros=(), spool=None, remaining=None):
        def get(obj, key, default=None):
            return (o.get(obj) or {}).get(key, default)

        state = get("print_stats", "state", "standby")
        if get("pause_resume", "is_paused"):
            state = "paused"
        busy = (
            state in ("paused", "printing")
            or get("idle_timeout", "state") == "Printing"
            or bool(get("virtual_sdcard", "is_active"))
        )
        info = get("print_stats", "info") or {}
        progress = number(
            get("virtual_sdcard", "progress"), number(get("display_status", "progress"))
        )
        temps = tuple(number(get(h, "temperature"), None) for h in HEATERS)
        targets = tuple(round(number(get(h, "target"))) for h in HEATERS)
        limits = tuple(
            max(0, min(m, int(number(cfg.get(h, {}).get("max_temp"))) - margin))
            for h, m, margin in zip(HEATERS, (335, 120, 65), (10, 5, 0))
        )
        power = tuple(number(get(h, "power")) for h in HEATERS)
        basic = FANS[0] not in o and "fan" in o
        fan_ids = (("fan",) + FANS[1:]) if basic else FANS
        fans = tuple(round(number(get(f, "speed")) * 100) if f in o else None for f in fan_ids)
        probe = [None, None]
        for obj in o:
            normalized = obj.casefold().replace("_", " ")
            if normalized.startswith("temperature sensor ") and "carto" in normalized:
                if "coil" in normalized:
                    probe[0] = number(get(obj, "temperature"), None)
                elif "mcu" in normalized:
                    probe[1] = number(get(obj, "temperature"), None)
        blower = (cfg.get(FANS[1]) or {}).get("pin") == "PA8" and FANS[1] in o
        lc = get("output_pin caselight", "value")
        cart = get("cartographer", "scan") or {}
        mesh = get("bed_mesh", "probed_matrix") or get("bed_mesh", "mesh_matrix") or []
        if len(mesh) > 120 or any(len(row) > 120 or len(row) != len(mesh[0]) for row in mesh):
            mesh = []
        fila = (
            get("filament_switch_sensor fila", "filament_detected")
            if get("filament_switch_sensor fila", "enabled")
            else None
        )
        areas = regions(get("exclude_object", "objects") or [])
        objects = tuple(r.name for r in areas)
        if probe[0] is None:
            probe[0] = number(
                ((get("cartographer", "mcu") or {}).get("last_sample") or {}).get("temperature"),
                None,
            )
        return cls(
            seen=time.monotonic(),
            link=get("webhooks", "state", "offline"),
            state=state,
            busy=busy,
            filename=get("print_stats", "filename", ""),
            progress=clamp(progress, 0.0, 1.0),
            elapsed=number(get("print_stats", "print_duration")),
            layer=int(number(info.get("current_layer"))),
            layers=int(number(info.get("total_layer"))),
            temps=temps,
            targets=targets,
            # A rounded display value or missing telemetry must never arm controls.
            heater_targets_off=all(
                type(get(h, "target")) in (int, float)
                and get(h, "target") == 0
                and number(get(h, "temperature"), None) is not None
                for h in HEATERS
            ),
            limits=limits,
            power=power,
            homed=motion(get("toolhead", "homed_axes", "")),
            pos=vec(get("toolhead", "position")),
            coord=vec(get("gcode_move", "gcode_position")),
            lower=vec(get("toolhead", "axis_minimum")),
            upper=vec(get("toolhead", "axis_maximum")),
            can_extrude=bool(get("extruder", "can_extrude")),
            min_extrude=number(cfg.get("extruder", {}).get("min_extrude_temp"), 170),
            fans=fans,
            basic_fan=basic,
            blower_verified=blower,
            probe_temps=tuple(probe),
            light=None if lc is None else bool(lc),
            speed=round(100 * number(get("gcode_move", "speed_factor"), 1)),
            flow=round(100 * number(get("gcode_move", "extrude_factor"), 1)),
            offset=vec(get("gcode_move", "homing_origin"))[2],
            fila=fila,
            model=str(cart.get("current_model") or ""),
            models=_names(cart.get("models")),
            mesh=tuple(tuple(number(v) for v in row) for row in mesh),
            mesh_name=str(get("bed_mesh", "profile_name") or ""),
            macros=tuple(macros),
            capabilities=frozenset(cap),
            spool=spool,
            remaining_g=remaining,
            objects=objects,
            regions=areas,
            current_object=get("exclude_object", "current_object", ""),
            excluded=tuple(get("exclude_object", "excluded_objects") or []),
            message=str(get("display_status", "message") or get("print_stats", "message") or "")[
                :100
            ],
        )


@dataclass(frozen=True)
class Action:
    op: str
    key: str = ""
    value: float = 0.0
    target: tuple = ()
    binding: tuple = ()


def bind_to(a, s):
    """State the operator actually saw. Deliberately omit changing telemetry."""
    if a.op == "estop":
        return ()
    value = (s.epoch, s.link, s.filename, s.state)
    if a.op == "fan" and a.key in F_NAMES:
        return value + (s.fans[F_NAMES.index(a.key)], s.blower_verified)
    if a.op == "exclude":
        return value + (s.objects, s.excluded)
    if a.op in ("speed", "flow", "light"):
        return value + (getattr(s, a.op),)
    if a.op == "zoffset":
        return value + (s.offset,)
    if a.op in ("temperature", "preset", "cool"):
        return value + (s.targets,)
    if a.op == "carto":
        return value + (s.model,)
    if a.op in ("home", "move"):
        return value + (s.homed, s.pos)
    return value


@dataclass(frozen=True)
class Request:
    endpoint: str
    body: dict = field(default_factory=dict)


def require(test, why):
    if not test:
        raise Blocked(why)


def plan(a, s, files=()):
    """Build a request from a fixed vocabulary after refreshing printer state."""
    op, k, v = a.op, a.key, a.value
    if op == "estop":
        return Request("/printer/emergency_stop")
    require(s.fresh, "Printer data expired")
    require(not a.binding or a.binding == bind_to(a, s), "State changed. Try again")
    if op == "firmware_restart":
        require(
            s.link in ("shutdown", "error", "ready") and not s.busy and not s.working,
            "Printer is busy",
        )
        return Request("/printer/firmware_restart")
    require(s.ready, "Klipper is not ready")
    require(isinstance(v, (int, float)) and math.isfinite(v), "Invalid number")

    def gc(text):
        return Request("/printer/gcode/script", {"script": text})

    def idle():
        require(s.idle, "Wait for the printer to be idle")

    def heater(i, t):
        require(s.temps[i] is not None and s.limits[i] > 0, "No matching heater")
        require(t == int(t) and (t == 0 or 15 <= t <= s.limits[i]), "Outside heater limits")
        return f"SET_HEATER_TEMPERATURE HEATER={H_TARGETS[i]} TARGET={int(t)}"

    if op == "light":
        require(s.light is not None, "Light is unavailable")
        require(v in (0, 1), "Invalid light value")
        return gc(f"SET_PIN PIN=caselight VALUE={int(v)}")
    if op == "temperature":
        require(k in H_NAMES, "Unknown heater")
        return gc(heater(H_NAMES.index(k), v))
    if op == "preset":
        idle()
        require(k in MATERIALS, "Unknown material")
        return gc(
            "\n".join(
                heater(i, t) for i, t in enumerate(MATERIALS[k]) if t or s.temps[i] is not None
            )
        )
    if op == "cool":
        idle()
        return gc("TURN_OFF_HEATERS")
    if op == "home":
        idle()
        require(k in ("XYZ", "X", "Y", "Z", "XY"), "Unknown axis")
        if k == "Z":
            require({"x", "y"} <= s.homed, "Home X and Y first")
        return gc("G28" if k == "XYZ" else "G28 " + " ".join(k))
    if op == "move":
        idle()
        require(k in ("X", "Y", "Z") and k.lower() in s.homed, "Home first")
        require(abs(v) in (0.1, 1, 5, 10, 25), "Unexpected movement")
        i = "XYZ".index(k)
        require(max(0, s.lower[i]) <= s.pos[i] + v <= s.upper[i], "Axis limit")
        return gc(
            f"SAVE_GCODE_STATE NAME=QP_MOVE\nG91\nG1 {k}{v:g} F{480 if k == 'Z' else 3000}\nRESTORE_GCODE_STATE NAME=QP_MOVE"
        )
    if op == "extrude":
        require(s.idle or s.state == "paused", "Pause first")
        require(
            s.can_extrude and s.temps[0] is not None and s.temps[0] >= s.min_extrude,
            "Heat the nozzle first",
        )
        require(abs(v) in (1, 5, 10, 25) and k in ("1", "2", "4"), "Invalid extrusion")
        return gc(
            f"SAVE_GCODE_STATE NAME=QP_FEED\nM83\nG1 E{v:g} F{int(k) * 60}\nRESTORE_GCODE_STATE NAME=QP_FEED"
        )
    if op == "fan":
        require(k in F_NAMES and v == int(v) and 0 <= v <= 100, "Invalid fan setting")
        i = F_NAMES.index(k)
        require(s.fans[i] is not None, "No matching fan")
        if i == 1:
            require(s.blower_verified, "Cartographer output unverified")
            require(s.idle, "Probe blower locked during a job")
        if s.basic_fan and i == 0:
            return gc(f"M106 S{round(v * 255 / 100)}")
        return gc(f"SET_FAN_SPEED FAN={FANS[i].split()[1]} SPEED={v / 100:.3f}")
    if op in ("speed", "flow"):
        require(10 <= v <= 200 and int(v) == v, "Outside adjustment limits")
        return gc(("M220" if op == "speed" else "M221") + f" S{int(v)}")
    if op == "zoffset":
        require("z" in s.homed and s.working, "Use during a print")
        require(abs(v) in (0.01, 0.025, 0.05) and abs(s.offset + v) <= 1.0, "Offset limit")
        require(s.lower[2] <= s.pos[2] + v <= s.upper[2], "Axis limit")
        return gc(f"SET_GCODE_OFFSET Z_ADJUST={v:.3f} MOVE=1 MOVE_SPEED=2")
    if op == "carto":
        idle()
        require(
            "CARTOGRAPHER_SCAN_MODEL" in s.capabilities and k in s.models and k in _names([k]),
            "Profile unavailable",
        )
        return gc("CARTOGRAPHER_SCAN_MODEL LOAD=" + k)
    if op == "macro":
        idle()
        require(
            k in s.macros and k in s.capabilities and re.fullmatch(r"[A-Z][A-Z0-9_]{0,60}", k),
            "Macro unavailable",
        )
        return gc(k)
    if op == "start":
        idle()
        require(
            gcode_path(k)
            and any(
                f.path == k and f.key == a.target and f.size > 0 and f.modified > 0 for f in files
            ),
            "File changed. Select again",
        )
        require(s.fila is not False, "Filament sensor is empty")
        return Request("/printer/print/start", {"filename": k})
    if op in ("pause", "resume", "cancel", "exclude"):
        require(s.working and a.target == (s.filename,), "Print has changed")
        if op == "pause":
            require(s.state == "printing", "Already paused")
        if op == "resume":
            require(s.state == "paused", "Not paused")
            require(s.fila is not False, "Filament sensor is empty")
        if op == "exclude":
            require(s.objects.count(k) == 1, "Object name changed")
            require(
                "EXCLUDE_OBJECT" in s.capabilities
                and k in s.objects
                and k not in s.excluded
                and re.fullmatch(r"[A-Za-z0-9_.-]+", k),
                "Object unavailable",
            )
            require(len(set(s.objects) - set(s.excluded)) > 1, "Last object. Use cancel")
            return gc("EXCLUDE_OBJECT NAME=" + k)
        return Request("/printer/print/" + op)
    raise Blocked("Unknown action")
