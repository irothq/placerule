# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Placerule → robot navigation and sensor policy, without importing ROS (PLAN B4).

The ROS 2 node in ros/placerule_ros is a thin adapter around this module, so the translation is
tested here without a ROS installation:

- Nav2 keepout filter mask (CostmapFilterInfo type 0, base 0, multiplier 1; 100 = keep out, 0 = free),
- Nav2 speed filter mask (type 2, absolute m/s: limit = base + multiplier * value; 0 = no limit),
- sensor policy per zone (record_video / record_audio),
- zones that must not be a navigation goal (enter denied),
- zone sets for Open-RMF (provisional format, modelled on open-rmf/rmf_site PR 452: named
  zones with vertices plus named zone sets; adjust when that PR is merged),
- the read line the operator keeps as proof of which version the robot read.
"""

import json
import math
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from . import geometry
from .decide import Engine, Query, make_query
from .discovery import fetch, parse_payload
from .jsonio import loads
from .vocab import MODES, PRESENCE

KEEPOUT, FREE = 100, 0
SPEED_BASE, SPEED_MULTIPLIER = 0.0, 0.05  # mask value v -> v * 0.05 m/s (1..100 -> 0.05..5 m/s)
OUTSIDE = "*outside*"  # cannot collide with a zone_id (pattern forbids '*')
FILTER_INFO = {
    "keepout": {"type": 0, "base": 0.0, "multiplier": 1.0},
    "speed": {"type": 2, "base": SPEED_BASE, "multiplier": SPEED_MULTIPLIER},
}


@dataclass(frozen=True)
class Grid:
    resolution: float
    origin_x: float
    origin_y: float
    width: int
    height: int

    def __post_init__(self):
        if not (math.isfinite(self.resolution) and self.resolution > 0):
            raise ValueError(f"grid resolution must be a positive number of metres, got {self.resolution!r}")
        if not (math.isfinite(self.origin_x) and math.isfinite(self.origin_y)):
            raise ValueError("grid origin must be finite")
        if not (isinstance(self.width, int) and isinstance(self.height, int) and self.width >= 1 and self.height >= 1):
            raise ValueError(f"grid width and height must be whole cells >= 1, got {self.width!r} x {self.height!r}")

    def center(self, col: int, row: int) -> tuple[float, float]:
        return (self.origin_x + (col + 0.5) * self.resolution, self.origin_y + (row + 0.5) * self.resolution)


@dataclass(frozen=True)
class Context:
    agent_class: str
    at: datetime
    manufacturer: str | None = None
    model: str | None = None
    presence: frozenset | None = None
    mode: str | None = None

    def query(self, zone_id: str, action: str) -> Query:
        return Query(self.agent_class, zone_id, action, self.at, self.manufacturer, self.model,
                     self.presence, self.mode)


@dataclass
class Evaluation:
    keepout: list[int]
    speed: list[int]
    no_goal: list[str]
    sensor_policy: dict
    decisions: dict = field(default_factory=dict)


def speed_value(mps: float) -> int:
    """Mask value for a speed limit in m/s. Rounded DOWN: the mask must never allow more than the rule.
    The smallest value is 1 (0.05 m/s): a rule below that cannot be written in a mask and gets the best one."""
    return max(1, min(100, math.floor(mps / SPEED_MULTIPLIER + 1e-9)))


def _zone_decisions(engine: Engine, ctx: Context, zone_id: str) -> dict:
    return {a: engine.ask(ctx.query(zone_id, a)) for a in ("enter", "traverse", "record_video", "record_audio")}


def _speed_limit(dec: dict) -> float | None:
    limits = [d["requirements"]["speed_max_mps"] for d in (dec["enter"], dec["traverse"])
              if d["effect"] == "require" and "speed_max_mps" in d.get("requirements", {})]
    return min(limits) if limits else None


def evaluate(engine: Engine, ctx: Context, level: str | None, grid: Grid) -> Evaluation:
    """Masks for one level. Cells in no zone get the decision for an unknown zone (only '*' rules
    and defaults apply). Overlapping zones: the most restrictive wins."""
    zones = [z for z in (engine.doc["zones"] if engine.valid else []) if level is None or z.get("level") == level]
    decisions = {z["zone_id"]: _zone_decisions(engine, ctx, z["zone_id"]) for z in zones}
    decisions[OUTSIDE] = _zone_decisions(engine, ctx, OUTSIDE)

    def cell_state(dec):
        return (KEEPOUT if dec["traverse"]["effect"] == "deny" else FREE), _speed_limit(dec)

    inside: dict[int, list[tuple[int, float | None]]] = {}
    for z in zones:
        state = cell_state(decisions[z["zone_id"]])
        x0, y0, x1, y1 = geometry.bbox(z["polygon"])
        c0 = max(0, int((x0 - grid.origin_x) / grid.resolution))
        c1 = min(grid.width - 1, int((x1 - grid.origin_x) / grid.resolution))
        r0 = max(0, int((y0 - grid.origin_y) / grid.resolution))
        r1 = min(grid.height - 1, int((y1 - grid.origin_y) / grid.resolution))
        for row in range(r0, r1 + 1):
            for col in range(c0, c1 + 1):
                if geometry.contains(z["polygon"], grid.center(col, row)):
                    inside.setdefault(row * grid.width + col, []).append(state)

    outside_state = cell_state(decisions[OUTSIDE])
    keepout, speed = [], []
    for i in range(grid.width * grid.height):
        states = inside.get(i, [outside_state])
        keepout.append(max(k for k, _ in states))
        limits = [s for _, s in states if s is not None]
        speed.append(speed_value(min(limits)) if limits else FREE)

    no_goal = sorted(zid for zid, d in decisions.items() if zid != OUTSIDE and d["enter"]["effect"] == "deny")
    sensor = {zid: {"record_video": d["record_video"]["effect"], "record_audio": d["record_audio"]["effect"]}
              for zid, d in decisions.items()}
    return Evaluation(keepout, speed, no_goal, sensor, decisions)


def _combine(a: Evaluation, b: Evaluation) -> Evaluation:
    """The more restrictive of two evaluations: keep-out wins, the lower speed limit wins (0 = no limit)."""
    speed = [y if x == FREE else x if y == FREE else min(x, y) for x, y in zip(a.speed, b.speed)]
    sensor = {zid: {k: ("deny" if "deny" in (v, b.sensor_policy.get(zid, {}).get(k)) else v) for k, v in pol.items()}
              for zid, pol in a.sensor_policy.items()}
    return Evaluation([max(x, y) for x, y in zip(a.keepout, b.keepout)], speed,
                      sorted(set(a.no_goal) | set(b.no_goal)), sensor, a.decisions)


def evaluate_ahead(engine: Engine, ctx: Context, level: str | None, grid: Grid, horizon_s: float) -> Evaluation:
    """Masks that stay safe until the next refresh: the most restrictive of now, half way and the end of
    `horizon_s`. Without it a robot sees the old mask for up to one refresh interval after a rule changes
    (found by the simulation: it walked into a kitchen that had closed a second earlier). A window that
    opens and closes entirely between two samples is not seen; keep the horizon short (default: the refresh)."""
    now = evaluate(engine, ctx, level, grid)
    if horizon_s <= 0:
        return now
    out = now
    for fraction in (0.5, 1.0):
        later = replace(ctx, at=ctx.at + timedelta(seconds=horizon_s * fraction))
        out = _combine(out, evaluate(engine, later, level, grid))
    return out


def rmf_zone_sets(engine: Engine, ctx: Context) -> dict:
    """Provisional export for Open-RMF: zones per level and Placerule zone sets for one agent class."""
    levels: dict[str, list] = {}
    sets = {f"placerule:{ctx.agent_class}:{name}": [] for name in ("keepout", "no_goal", "no_video", "no_audio", "slow")}
    for z in (engine.doc["zones"] if engine.valid else []):  # no valid document: nothing to export
        levels.setdefault(z.get("level", "default"), []).append({"name": z["zone_id"], "vertices": z["polygon"]})
        d = _zone_decisions(engine, ctx, z["zone_id"])
        p = f"placerule:{ctx.agent_class}:"
        if d["traverse"]["effect"] == "deny":
            sets[p + "keepout"].append(z["zone_id"])
        if d["enter"]["effect"] == "deny":
            sets[p + "no_goal"].append(z["zone_id"])
        if d["record_video"]["effect"] == "deny":
            sets[p + "no_video"].append(z["zone_id"])
        if d["record_audio"]["effect"] == "deny":
            sets[p + "no_audio"].append(z["zone_id"])
        if _speed_limit(d) is not None:
            sets[p + "slow"].append(z["zone_id"])
    return {
        "format": "placerule-rmf-zones/0.1 (provisional; modelled on open-rmf/rmf_site PR 452)",
        "placerule": engine.ref if engine.valid else None,
        "evaluated_at": ctx.at.isoformat(),
        "levels": levels,
        "zone_sets": sets,
    }


def read_line(engine: Engine, source: str, read_at: datetime, agent_class: str) -> str:
    """One log line per load; the operator keeps it (Placerule keeps nothing)."""
    if engine.valid:
        r = engine.ref
        return (f"PLACERULE_READ id={r['id']} revision={r['revision']} hash={r['hash']} "
                f"source={source} read_at={read_at.isoformat()} agent={agent_class}")
    return (f"PLACERULE_FALLBACK reason={engine.problem} source={source} read_at={read_at.isoformat()} "
            f"agent={agent_class}")


class Runtime:
    """Everything the ROS node does, minus ROS: load, keep the read line, hold the context
    reported by the robot (presence, mode), evaluate masks on demand.

    source: path, file: or https: URL, or a QR/NFC payload carrying #hr-hash=... (SPEC 8)."""

    def __init__(self, source: str, agent_class: str, level: str | None, grid: Grid, expected_hash: str | None = None,
                 manufacturer: str | None = None, model: str | None = None, loader=fetch):
        self.source, self.agent_class, self.level, self.grid = source, agent_class, level, grid
        self.expected_hash, self.manufacturer, self.model = expected_hash, manufacturer, model
        self.loader = loader
        self.presence: frozenset | None = None
        self.mode: str | None = None
        self.engine = Engine(None)
        self.last_read_line = ""

    def load(self, now: datetime) -> str:
        try:
            url, payload_hash = parse_payload(self.source)
        except ValueError:  # a malformed payload is "no document", not a crash of the robot's node
            url, payload_hash, doc = self.source, None, None
        else:
            doc, _err = self.loader(url)
        self.engine = Engine(doc, self.expected_hash or payload_hash)
        self.last_read_line = read_line(self.engine, url, now, self.agent_class)
        return self.last_read_line

    def set_context(self, text: str) -> None:
        """JSON {"presence": [...] | null, "mode": "..." | null}; missing keys keep their value.
        Anything else raises ValueError and changes nothing: a bad message on the topic must not
        reach the evaluation that runs the robot's costmaps."""
        data = loads(text)
        if not isinstance(data, dict):
            raise ValueError("context must be a JSON object")
        unknown = sorted(set(data) - {"presence", "mode"})
        if unknown:
            raise ValueError(f"unknown context fields: {unknown}")
        presence, mode = self.presence, self.mode
        if "presence" in data:
            p = data["presence"]
            if p is None:
                presence = None
            elif isinstance(p, list) and all(isinstance(x, str) and x in PRESENCE for x in p):
                presence = frozenset(p)
            else:
                raise ValueError(f"presence must be null or a list of {list(PRESENCE)}")
        if "mode" in data:
            mode = data["mode"]
            if mode is not None and not (isinstance(mode, str) and mode in MODES):
                raise ValueError(f"mode must be null or one of {list(MODES)}")
        self.presence, self.mode = presence, mode

    def context(self, now: datetime) -> Context:
        return Context(self.agent_class, now, self.manufacturer, self.model, self.presence, self.mode)

    def ask(self, text: str, now: datetime) -> dict:
        """One question from another node (a task planner, a teleoperation UI): JSON {zone, action} and
        optionally agent, at, presence, mode, task, manufacturer, model. What is missing comes from this
        robot (its class, the time now, the presence and mode it reported). Never raises: a question that
        cannot be understood is answered with {"error": ...}."""
        try:
            data = loads(text)
            if not isinstance(data, dict):
                raise ValueError("a question is a JSON object")
            q = {"agent": self.agent_class, "at": now.isoformat()}
            for key, value in (("manufacturer", self.manufacturer), ("model", self.model), ("mode", self.mode)):
                if value is not None:
                    q[key] = value
            if self.presence is not None:
                q["presence"] = sorted(self.presence)
            q.update(data)
            return self.engine.ask(make_query(q))
        except (ValueError, TypeError, RecursionError) as e:
            return {"error": str(e)}

    def evaluate(self, now: datetime, lookahead_s: float = 0.0) -> Evaluation:
        return evaluate_ahead(self.engine, self.context(now), self.level, self.grid, lookahead_s)

    def status_json(self) -> str:
        return json.dumps({"valid": self.engine.valid, "problem": self.engine.problem,
                           "placerule": self.engine.ref if self.engine.valid else None,
                           "read_line": self.last_read_line}, sort_keys=True, separators=(",", ":"))


def sensor_policy_json(ev: Evaluation, engine: Engine) -> str:
    return json.dumps({"placerule": engine.ref if engine.valid else None, "zones": ev.sensor_policy,
                       "no_goal": ev.no_goal}, sort_keys=True, separators=(",", ":"))
