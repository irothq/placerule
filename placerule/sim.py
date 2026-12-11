# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Simulation without hardware (PLAN B4): robots in a grid world that uses the very masks the ROS adapter
publishes, driven through a day by a scenario file.

A robot plans on the keep-out mask (Dijkstra, 4-neighbour, travel time with the speed mask), waits when
the goal is closed, leaves a zone that closes under it and switches its camera off where the policy says
so. An AUDITOR then checks every step against the decision engine itself, not against the masks:

- entered_denied_zone / stayed_in_denied_zone: `traverse` is denied where the robot is (a zone that
  closes while the robot is inside gets `grace_s` to be left),
- too_fast: the robot is faster than a `speed_max_mps` requirement,
- recording_denied_zone: the camera is on where `record_video` is denied.

`naive=True` runs the same robots ignoring masks and sensor policy: what happens without Placerule.
No ROS, no randomness: the same scenario gives the same report.
"""

from __future__ import annotations

import heapq
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from . import geometry
from .decide import Engine, Query
from .ros_bridge import FREE, KEEPOUT, OUTSIDE, SPEED_MULTIPLIER, Context, Evaluation, Grid, evaluate_ahead
from .vocab import AGENT_CLASSES, MODES, PRESENCE

SCENARIO_KEYS = {"level", "grid", "start", "duration_min", "reevaluate_s", "lookahead_s", "grace_s", "robots"}
ROBOT_KEYS = {"id", "agent", "speed_mps", "start", "missions", "manufacturer", "model", "presence", "mode"}
MAX_VIOLATIONS_KEPT = 50


@dataclass(frozen=True)
class Mission:
    goal_zone: str | None
    goal_xy: tuple[float, float] | None
    dwell_s: float = 0.0


@dataclass(frozen=True)
class RobotSpec:
    id: str
    agent_class: str
    speed_mps: float
    start_xy: tuple[float, float]
    missions: tuple[Mission, ...]
    manufacturer: str | None = None
    model: str | None = None
    presence: frozenset | None = None
    mode: str | None = None


@dataclass(frozen=True)
class Scenario:
    level: str | None
    grid: Grid
    start: datetime
    duration_s: float
    reevaluate_s: float
    lookahead_s: float
    grace_s: float
    robots: tuple[RobotSpec, ...]


def _num(d: dict, key: str, default=None, positive=False, nonneg=False):
    v = d.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{key} must be a number")
    if positive and v <= 0:
        raise ValueError(f"{key} must be greater than 0")
    if nonneg and v < 0:
        raise ValueError(f"{key} must not be negative")
    return float(v)


def _xy(value, what: str) -> tuple[float, float]:
    if (not isinstance(value, list) or len(value) != 2
            or any(isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(c) for c in value)):
        raise ValueError(f"{what} must be [x, y] in metres")
    return float(value[0]), float(value[1])


def scenario_from_dict(raw: dict, doc: dict) -> Scenario:
    """Check a scenario against the document it will run on. Raises ValueError saying what is wrong."""
    if not isinstance(raw, dict):
        raise ValueError("a scenario is a JSON object")
    unknown = sorted(set(raw) - SCENARIO_KEYS)
    if unknown:
        raise ValueError(f"unknown scenario fields: {unknown}")
    g = raw.get("grid")
    if not isinstance(g, dict):
        raise ValueError("grid is required: {resolution, origin, width, height}")
    origin = _xy(g.get("origin"), "grid.origin")
    try:
        res = _num(g, "resolution", positive=True)
        grid = Grid(res, origin[0], origin[1], g.get("width"), g.get("height"))
    except (TypeError, ValueError) as e:
        raise ValueError(f"grid: {e}") from None
    start_text = raw.get("start")
    try:
        start = datetime.fromisoformat(start_text)
    except (TypeError, ValueError):
        raise ValueError(f"start must be an RFC 3339 date-time with offset, got {start_text!r}") from None
    if start.tzinfo is None:
        raise ValueError("start needs an offset (RFC 3339)")
    reeval = _num(raw, "reevaluate_s", 60, positive=True)
    zones = {z["zone_id"] for z in doc["zones"]}
    level = raw.get("level")
    if level is not None and level not in {z.get("level") for z in doc["zones"]}:
        raise ValueError(f"level {level!r} has no zone in the document")
    robots, seen = [], set()
    if not isinstance(raw.get("robots"), list) or not raw["robots"]:
        raise ValueError("robots must be a non-empty list")
    for r in raw["robots"]:
        if not isinstance(r, dict):
            raise ValueError("a robot is a JSON object")
        bad = sorted(set(r) - ROBOT_KEYS)
        if bad:
            raise ValueError(f"unknown robot fields: {bad}")
        rid = r.get("id")
        if not isinstance(rid, str) or not rid:
            raise ValueError("every robot needs an id")
        if rid in seen:
            raise ValueError(f"duplicate robot id {rid!r}")
        seen.add(rid)
        if r.get("agent") not in AGENT_CLASSES:
            raise ValueError(f"robot {rid}: agent must be one of {list(AGENT_CLASSES)}")
        try:
            speed = _num(r, "speed_mps", positive=True)
        except ValueError as e:
            raise ValueError(f"robot {rid}: {e}") from None
        sxy = _xy(r.get("start"), f"robot {rid}: start")
        col, row = int((sxy[0] - grid.origin_x) // grid.resolution), int((sxy[1] - grid.origin_y) // grid.resolution)
        if not (0 <= col < grid.width and 0 <= row < grid.height):
            raise ValueError(f"robot {rid}: start {list(sxy)} is not inside the grid")
        presence = r.get("presence")
        if presence is not None and not (isinstance(presence, list) and all(p in PRESENCE for p in presence)):
            raise ValueError(f"robot {rid}: presence must be null or a list of {list(PRESENCE)}")
        if r.get("mode") is not None and r["mode"] not in MODES:
            raise ValueError(f"robot {rid}: mode must be one of {list(MODES)}")
        missions = []
        if not isinstance(r.get("missions"), list) or not r["missions"]:
            raise ValueError(f"robot {rid}: missions must be a non-empty list")
        for m in r["missions"]:
            if not isinstance(m, dict) or (("goal" in m) == ("goal_zone" in m)):
                raise ValueError(f"robot {rid}: a mission has exactly one of goal [x, y] or goal_zone")
            if "goal_zone" in m and m["goal_zone"] not in zones:
                raise ValueError(f"robot {rid}: unknown goal_zone {m['goal_zone']!r}")
            gxy = _xy(m["goal"], f"robot {rid}: goal") if "goal" in m else None
            if gxy is not None and not (0 <= (gxy[0] - grid.origin_x) / grid.resolution < grid.width
                                        and 0 <= (gxy[1] - grid.origin_y) / grid.resolution < grid.height):
                raise ValueError(f"robot {rid}: goal {list(gxy)} is not inside the grid")
            missions.append(Mission(m.get("goal_zone"), gxy, _num(m, "dwell_s", 0, nonneg=True)))
        robots.append(RobotSpec(rid, r["agent"], speed, sxy, tuple(missions), r.get("manufacturer"), r.get("model"),
                                None if presence is None else frozenset(presence), r.get("mode")))
    return Scenario(level, grid, start, _num(raw, "duration_min", positive=True) * 60, reeval,
                    _num(raw, "lookahead_s", reeval, nonneg=True), _num(raw, "grace_s", 120, nonneg=True),
                    tuple(robots))


# --- world ----------------------------------------------------------------------------------

class World:
    """Zone membership of every cell, and the masks per refresh interval (shared by all robots)."""

    def __init__(self, engine: Engine, scn: Scenario):
        self.engine, self.scn, self.grid = engine, scn, scn.grid
        zones = [z for z in engine.doc["zones"] if scn.level is None or z.get("level") == scn.level]
        self.zone_cells: dict[str, list[int]] = {z["zone_id"]: [] for z in zones}
        self.cell_zones: list[list[str]] = [[] for _ in range(self.grid.width * self.grid.height)]
        for z in zones:
            x0, y0, x1, y1 = geometry.bbox(z["polygon"])
            g = self.grid
            for row in range(max(0, int((y0 - g.origin_y) / g.resolution)),
                             min(g.height - 1, int((y1 - g.origin_y) / g.resolution)) + 1):
                for col in range(max(0, int((x0 - g.origin_x) / g.resolution)),
                                 min(g.width - 1, int((x1 - g.origin_x) / g.resolution)) + 1):
                    if geometry.contains(z["polygon"], g.center(col, row)):
                        i = row * g.width + col
                        self.cell_zones[i].append(z["zone_id"])
                        self.zone_cells[z["zone_id"]].append(i)
        self._masks: dict = {}

    def bucket(self, t: datetime) -> int:
        return int((t - self.scn.start).total_seconds() // self.scn.reevaluate_s)

    def bucket_start(self, b: int) -> datetime:
        return self.scn.start + timedelta(seconds=b * self.scn.reevaluate_s)

    def masks(self, spec: RobotSpec, b: int):
        key = (spec.agent_class, spec.manufacturer, spec.model, spec.presence, spec.mode, b)
        if key not in self._masks:
            ctx = Context(spec.agent_class, self.bucket_start(b), spec.manufacturer, spec.model, spec.presence, spec.mode)
            self._masks[key] = evaluate_ahead(self.engine, ctx, self.scn.level, self.grid, self.scn.lookahead_s)
        return self._masks[key]

    def zones_at(self, idx: int) -> list[str]:
        return self.cell_zones[idx] or [OUTSIDE]

    def cell_of(self, xy) -> int:
        g = self.grid
        return int((xy[1] - g.origin_y) // g.resolution) * g.width + int((xy[0] - g.origin_x) // g.resolution)

    def xy_of(self, idx: int) -> tuple[float, float]:
        g = self.grid
        return g.center(idx % g.width, idx // g.width)


def _limit(ev, idx: int) -> float:
    v = ev.speed[idx]
    return math.inf if v == FREE else v * SPEED_MULTIPLIER


def _neighbours(world: World, idx: int):
    g = world.grid
    col, row = idx % g.width, idx // g.width
    if col + 1 < g.width:
        yield idx + 1
    if col > 0:
        yield idx - 1
    if row + 1 < g.height:
        yield idx + g.width
    if row > 0:
        yield idx - g.width


def plan(world: World, ev, start: int, goals: set[int] | None, speed: float, through_keepout: bool = False):
    """Cheapest cells from `start` (excluded) to the nearest goal; goals=None means the nearest cell that
    is not keep-out. Cost is travel time. None if there is no way."""
    res = world.grid.resolution
    best, prev, heap = {start: 0.0}, {}, [(0.0, start)]
    while heap:
        cost, cur = heapq.heappop(heap)
        if cost > best.get(cur, math.inf):
            continue
        if cur != start and ((goals is None and ev.keepout[cur] != KEEPOUT) or (goals is not None and cur in goals)):
            path = [cur]
            while path[-1] in prev and prev[path[-1]] != start:
                path.append(prev[path[-1]])
            return path[::-1]
        for nxt in _neighbours(world, cur):
            if ev.keepout[nxt] == KEEPOUT and not through_keepout:
                continue
            step = res / min(speed, _limit(ev, nxt))
            if ev.keepout[nxt] == KEEPOUT:
                step += 1e6  # leaving a closed zone: as short as possible
            if cost + step < best.get(nxt, math.inf):
                best[nxt], prev[nxt] = cost + step, cur
                heapq.heappush(heap, (cost + step, nxt))
    return None


# --- auditor --------------------------------------------------------------------------------

class Auditor:
    """Asks the decision engine, at every step, what the robot may do where it is."""

    def __init__(self, world: World, spec: RobotSpec):
        self.world, self.spec = world, spec
        self.violations: list[dict] = []
        self.count = 0
        self.inside: set[str] = set()
        self.denied_since: dict[str, datetime] = {}

    def _ask(self, zone: str, action: str, t: datetime) -> dict:
        s = self.spec
        return self.world.engine.ask(Query(s.agent_class, zone, action, t, s.manufacturer, s.model, s.presence, s.mode))

    def _violation(self, t: datetime, kind: str, zone: str, detail: str = "") -> None:
        self.count += 1
        if len(self.violations) < MAX_VIOLATIONS_KEPT:
            self.violations.append({"robot": self.spec.id, "t": t.isoformat(), "kind": kind, "zone": zone,
                                    "detail": detail})

    def step(self, t: datetime, idx: int, speed: float, camera_on: bool) -> None:
        zones = self.world.zones_at(idx)
        for zone in zones:
            tr = self._ask(zone, "traverse", t)
            if tr["effect"] == "deny":
                if zone not in self.inside:
                    self._violation(t, "entered_denied_zone", zone, tr["reason"])
                    self.denied_since[zone] = t
                else:
                    since = self.denied_since.setdefault(zone, t)
                    if (t - since).total_seconds() > self.world.scn.grace_s:
                        self._violation(t, "stayed_in_denied_zone", zone, tr["reason"])
            else:
                self.denied_since.pop(zone, None)
            limits = [d["requirements"]["speed_max_mps"] for d in (tr, self._ask(zone, "enter", t))
                      if d["effect"] == "require" and "speed_max_mps" in d.get("requirements", {})]
            if limits and speed > min(limits) + 1e-9:
                self._violation(t, "too_fast", zone, f"{speed:.2f} m/s > {min(limits):.2f} m/s")
            if camera_on and self._ask(zone, "record_video", t)["effect"] == "deny":
                self._violation(t, "recording_denied_zone", zone)
        self.inside = set(zones)
        for gone in set(self.denied_since) - set(zones):
            del self.denied_since[gone]


# --- robots ---------------------------------------------------------------------------------

@dataclass
class _Run:
    spec: RobotSpec
    t: datetime
    cell: int
    distance: float = 0.0
    camera_off_s: float = 0.0
    replans: int = 0
    evacuations: int = 0
    max_speed_in: dict = field(default_factory=dict)
    missions: list = field(default_factory=list)


def _camera(world: World, ev, idx: int, naive: bool) -> bool:
    if naive:
        return True
    return not any(ev.sensor_policy.get(z, {}).get("record_video") == "deny" for z in world.zones_at(idx))


def _record(world: World, run: _Run, auditor: Auditor, trace, ev, idx: int, speed: float, duration: float,
            naive: bool) -> None:
    camera = _camera(world, ev, idx, naive)
    if not camera:
        run.camera_off_s += duration
    zones = world.zones_at(idx)
    for z in zones:
        run.max_speed_in[z] = max(run.max_speed_in.get(z, 0.0), speed)
    auditor.step(run.t, idx, speed, camera)
    if trace is not None:
        trace.append({"robot": run.spec.id, "t": run.t.isoformat(), "xy": [round(c, 3) for c in world.xy_of(idx)],
                      "zones": zones, "speed": round(speed, 3), "camera": camera})


def _advance_to_next_bucket(world: World, run: _Run, auditor: Auditor, trace, naive: bool, end: datetime) -> float:
    nxt = min(world.bucket_start(world.bucket(run.t) + 1), end)
    waited = (nxt - run.t).total_seconds()
    run.t = nxt
    if run.t < end:
        _record(world, run, auditor, trace, world.masks(run.spec, world.bucket(run.t)), run.cell, 0.0, 0.0, naive)
    return waited


def _ask_enter(world: World, spec: RobotSpec, zone: str, t: datetime) -> dict:
    return world.engine.ask(Query(spec.agent_class, zone, "enter", t, spec.manufacturer, spec.model,
                                  spec.presence, spec.mode))


def _opens_later(world: World, spec: RobotSpec, zone: str, t: datetime, end: datetime) -> bool:
    b = world.bucket(t) + 1
    while world.bucket_start(b) < end:
        if _ask_enter(world, spec, zone, world.bucket_start(b))["effect"] != "deny":
            return True
        b += 1
    return False


def _simulate_robot(world: World, spec: RobotSpec, naive: bool, trace) -> tuple[_Run, Auditor]:
    scn, g = world.scn, world.grid
    end = scn.start + timedelta(seconds=scn.duration_s)
    run = _Run(spec, scn.start, world.cell_of(spec.start_xy))
    auditor = Auditor(world, spec)
    open_ev = None  # naive robots see no restrictions at all
    if naive:
        n = g.width * g.height
        open_ev = Evaluation([FREE] * n, [FREE] * n, [], {}, {})

    def ev_now():
        return open_ev if naive else world.masks(spec, world.bucket(run.t))

    auditor.inside = set(world.zones_at(run.cell))  # placed there: not an entry, it only has the grace time
    _record(world, run, auditor, trace, ev_now(), run.cell, 0.0, 0.0, naive)
    for m in spec.missions:
        rec = {"goal_zone": m.goal_zone, "goal": list(m.goal_xy) if m.goal_xy else None, "status": "timeout",
               "waited_s": 0.0, "arrived_at": None, "reason": None}
        run.missions.append(rec)
        if run.t >= end:
            continue
        if m.goal_zone is not None:
            goals = set(world.zone_cells.get(m.goal_zone, []))
            if not goals:
                rec["status"], rec["reason"] = "unreachable", "zone_not_on_this_level"
                continue
            if m.goal_zone in ev_now().no_goal:
                answer = _ask_enter(world, spec, m.goal_zone, run.t)
                if answer["effect"] != "deny":  # open now, but closing within the look-ahead
                    rec["status"], rec["reason"] = "denied", "closing_soon"
                    continue
                if not _opens_later(world, spec, m.goal_zone, run.t, end):
                    rec["status"], rec["reason"] = "denied", answer["reason"]
                    continue
                rec["reason"] = "goal_zone_closed"  # it opens later: wait for it (status timeout if it does not in time)
        else:
            goals = {world.cell_of(m.goal_xy)}
        while run.t < end and run.cell not in goals:
            ev = ev_now()
            if m.goal_zone is not None and m.goal_zone in ev.no_goal and ev.keepout[run.cell] != KEEPOUT:
                rec["waited_s"] += _advance_to_next_bucket(world, run, auditor, trace, naive, end)
                continue
            if ev.keepout[run.cell] == KEEPOUT:  # the zone closed under the robot: leave it
                path = plan(world, ev, run.cell, None, spec.speed_mps, through_keepout=True)
                run.evacuations += 1
            else:
                path = plan(world, ev, run.cell, goals, spec.speed_mps)
            if path is None:
                rec["waited_s"] += _advance_to_next_bucket(world, run, auditor, trace, naive, end)
                continue
            bucket, before = world.bucket(run.t), (run.t, run.cell)
            for nxt in path:
                if not naive and (world.bucket(run.t) != bucket or ev.keepout[nxt] == KEEPOUT and ev.keepout[run.cell] != KEEPOUT):
                    run.replans += 1
                    break
                v = min(spec.speed_mps, _limit(ev, nxt))
                dt = g.resolution / v
                if run.t + timedelta(seconds=dt) > end:
                    run.t = end
                    break
                run.t += timedelta(seconds=dt)
                run.cell = nxt
                run.distance += g.resolution
                _record(world, run, auditor, trace, ev_now(), nxt, v, dt, naive)
            if (run.t, run.cell) == before:  # no step was possible: wait for the next refresh, never spin
                rec["waited_s"] += _advance_to_next_bucket(world, run, auditor, trace, naive, end)
        if run.cell in goals and run.t < end:
            rec["status"], rec["arrived_at"], rec["reason"] = "done", run.t.isoformat(), None
            remaining = m.dwell_s
            while remaining > 0 and run.t < end:
                step = min(remaining, (world.bucket_start(world.bucket(run.t) + 1) - run.t).total_seconds(),
                           (end - run.t).total_seconds())
                run.t += timedelta(seconds=step)
                remaining -= step
                if run.t >= end:
                    break
                ev = ev_now()
                _record(world, run, auditor, trace, ev, run.cell, 0.0, step, naive)
                if ev.keepout[run.cell] == KEEPOUT and not naive:
                    path = plan(world, ev, run.cell, None, spec.speed_mps, through_keepout=True)
                    run.evacuations += 1
                    for nxt in path or []:
                        v = min(spec.speed_mps, _limit(ev, nxt))
                        run.t += timedelta(seconds=g.resolution / v)
                        run.cell = nxt
                        run.distance += g.resolution
                        _record(world, run, auditor, trace, ev_now(), nxt, v, g.resolution / v, naive)
                    rec["interrupted"] = True
                    break
    return run, auditor


def simulate(engine: Engine, scn: Scenario, naive: bool = False, trace: list | None = None) -> dict:
    """Run every robot of the scenario and return the report (JSON-serialisable)."""
    if not engine.valid:
        raise ValueError("the document is not valid: no simulation without a Placerule")
    world = World(engine, scn)
    robots, violations, kinds = [], [], {}
    for spec in scn.robots:
        run, auditor = _simulate_robot(world, spec, naive, trace)
        for v in auditor.violations:
            kinds[v["kind"]] = kinds.get(v["kind"], 0) + 1
        violations.extend(auditor.violations)
        robots.append({"id": spec.id, "agent": spec.agent_class, "missions": run.missions,
                       "distance_m": round(run.distance, 3), "evacuations": run.evacuations, "replans": run.replans,
                       "camera_off_s": round(run.camera_off_s, 1), "violation_count": auditor.count,
                       "max_speed_in": {z: round(v, 3) for z, v in sorted(run.max_speed_in.items())},
                       "ends_at": run.t.isoformat()})
    total = sum(r["violation_count"] for r in robots)
    done = sum(m["status"] == "done" for r in robots for m in r["missions"])
    count = sum(len(r["missions"]) for r in robots)
    return {
        "placerule": engine.ref, "naive": naive, "level": scn.level, "start": scn.start.isoformat(),
        "duration_min": scn.duration_s / 60, "robots": robots, "violations": violations,
        "summary": {"robots": len(robots), "missions_done": done, "missions_failed": count - done,
                    "violations": total, "violation_kinds": kinds, "ok": total == 0},
    }


def load_scenario(path: str, doc: dict) -> Scenario:
    from .jsonio import loads
    with open(path, encoding="utf-8") as fh:
        return scenario_from_dict(loads(fh.read()), doc)


def write_trace(path: str, rows: list) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
