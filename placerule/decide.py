# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Decision engine: SPEC section 4.1 and 5."""

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .canon import doc_hash
from .validate import actions_of, validate
from .vocab import ACTIONS, AGENT_CLASSES, DAYS, FALLBACK, MODES, PRESENCE

TRUE, FALSE, UNKNOWN = "true", "false", "unknown"
TASK_ID = re.compile(r"AB-[A-Z0-9]+-[A-Z0-9]+-[0-9]{2}")


@dataclass(frozen=True)
class Query:
    agent_class: str
    zone_id: str
    action: str
    at: datetime
    manufacturer: str | None = None
    model: str | None = None
    presence: frozenset | None = None  # None = unknown, frozenset() = nobody reported
    mode: str | None = None  # None = unknown
    task_type: str | None = None

    def __post_init__(self):
        if self.at.tzinfo is None:
            raise ValueError("query time needs an offset")
        if self.agent_class not in AGENT_CLASSES:
            raise ValueError(f"unknown agent class: {self.agent_class!r}")
        if self.action not in ACTIONS:
            raise ValueError(f"unknown action: {self.action!r}")
        if not isinstance(self.zone_id, str) or not 0 < len(self.zone_id) <= 200:
            raise ValueError("zone_id must be a string of 1 to 200 characters")
        try:
            self.zone_id.encode("utf-8")
        except UnicodeEncodeError:  # argv with invalid UTF-8 arrives as lone surrogates
            raise ValueError("zone_id is not valid Unicode") from None
        if self.presence is not None and not self.presence <= set(PRESENCE):
            raise ValueError(f"unknown presence: {sorted(self.presence - set(PRESENCE))}")
        if self.mode is not None and self.mode not in MODES:
            raise ValueError(f"unknown mode: {self.mode!r}")
        if self.task_type is not None and not TASK_ID.fullmatch(self.task_type):
            raise ValueError(f"task type is not an Aufgabenblatt id: {self.task_type!r}")


QUERY_KEYS = {"agent", "zone", "action", "at", "presence", "mode", "task", "manufacturer", "model"}


def make_query(d: dict) -> Query:
    """Build a query from its JSON form (the form used by the CLI, the ROS node and the corpus)."""
    if not isinstance(d, dict):
        raise ValueError("a query is a JSON object")
    unknown = set(d) - QUERY_KEYS
    if unknown:
        raise ValueError(f"unknown query fields: {sorted(unknown)}")
    missing = {"agent", "zone", "action", "at"} - set(d)
    if missing:
        raise ValueError(f"missing query fields: {sorted(missing)}")
    at = d["at"]
    if isinstance(at, str):
        try:
            at = datetime.fromisoformat(at)
        except ValueError:
            raise ValueError(f"'at' must be an RFC 3339 date-time with offset, got {d['at']!r}") from None
    if not isinstance(at, datetime):
        raise ValueError("'at' must be an RFC 3339 date-time with offset")
    presence = d.get("presence")
    if presence is not None and (not isinstance(presence, list) or not all(isinstance(p, str) for p in presence)):
        raise ValueError("'presence' must be a list of strings or null")
    presence = None if presence is None else frozenset(presence)
    return Query(agent_class=d["agent"], zone_id=d["zone"], action=d["action"], at=at,
                 manufacturer=d.get("manufacturer"), model=d.get("model"), presence=presence,
                 mode=d.get("mode"), task_type=d.get("task"))


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _in_window(tw: dict, local: datetime) -> bool:
    t = local.hour * 60 + local.minute + local.second / 60
    start, end = _minutes(tw["from"]), _minutes(tw["to"])
    days = tw.get("days")

    def day_ok(d: datetime) -> bool:
        return days is None or DAYS[d.weekday()] in days

    if start < end:
        return start <= t < end and day_ok(local)
    return (t >= start and day_ok(local)) or (t < end and day_ok(local - timedelta(days=1)))


def condition_state(cond: dict | None, q: Query, local: datetime) -> str:
    if not cond:
        return TRUE
    states = []
    if "time" in cond:
        states.append(TRUE if _in_window(cond["time"], local) else FALSE)
    if "when_present" in cond:
        if q.presence is None:
            states.append(UNKNOWN)
        else:
            present = q.presence
            if "people" in cond["when_present"] and present:
                states.append(TRUE)  # any reported presence is people
            else:
                states.append(TRUE if present & set(cond["when_present"]) else FALSE)
    if "when_absent" in cond:
        if q.presence is None:
            states.append(UNKNOWN)
        else:
            present = q.presence
            hit = bool(present) if "people" in cond["when_absent"] else False
            hit = hit or bool(present & set(cond["when_absent"]))
            states.append(FALSE if hit else TRUE)
    if "mode" in cond:
        states.append(UNKNOWN if q.mode is None else (TRUE if q.mode in cond["mode"] else FALSE))
    if FALSE in states:
        return FALSE
    return UNKNOWN if UNKNOWN in states else TRUE


def _applies(effect: str, state: str) -> bool:
    """Unknown is cautious: restrictive entries hold, permissive entries fail."""
    return state == TRUE if effect == "allow" else state != FALSE


def task_matches(pattern: str, task: str) -> bool:
    return task.startswith(pattern[:-1]) if pattern.endswith("*") else task == pattern


def _zone_score(sel, zone: dict | None) -> int | None:
    if sel == "*":
        return 0
    if zone is None:
        return None
    if isinstance(sel, dict):
        return 1 if sel["zone_type"] == zone["zone_type"] else None
    return 2 if sel == zone["zone_id"] else None


def _agent_score(rule: dict, q: Query) -> int | None:
    if rule["agent"] == "*":
        return 0
    if rule["agent"] != q.agent_class:
        return None
    f = rule.get("agent_filter")
    if not f:
        return 1
    if ("manufacturer" in f and f["manufacturer"] != q.manufacturer) or ("model" in f and f["model"] != q.model):
        return None
    return 2


EFFECT_RANK = {"deny": 0, "require": 1, "allow": 2}


def merge_requirements(reqs: list[dict]) -> dict:
    out: dict = {}
    for r in reqs:
        for k in ("escort", "announce"):
            if r.get(k):
                out[k] = True
        for k in ("speed_max_mps", "max_duration_min"):
            if k in r:
                out[k] = min(out.get(k, r[k]), r[k])
        if "notify" in r:
            out.setdefault("notify", [])
            if r["notify"] not in out["notify"]:
                out["notify"].append(r["notify"])
    if "notify" in out:
        out["notify"].sort()
    return out


class Engine:
    """Validates a document once and answers queries against it."""

    def __init__(self, doc: dict | None, expected_hash: str | None = None):
        self.doc = doc
        self.problem = None
        if doc is None:
            self.problem = "not_found"
        else:
            self.report = validate(doc)
            if not self.report.ok:
                self.problem = "invalid_document"
            else:
                self.hash = doc_hash(doc)
                if expected_hash is not None and expected_hash != self.hash:
                    self.problem = "hash_mismatch"
        if self.problem is None:
            self.tz = ZoneInfo(doc["place"]["timezone"])
            self.valid_from = datetime.fromisoformat(doc["valid_from"])
            self.valid_until = datetime.fromisoformat(doc["valid_until"]) if "valid_until" in doc else None
            self.zones = {z["zone_id"]: z for z in doc["zones"]}
            self.rules = [(r, set(actions_of(r))) for r in doc["rules"]]
            self.ref = {"id": doc["id"], "revision": doc["revision"], "hash": self.hash}

    @property
    def valid(self) -> bool:
        return self.problem is None

    def _fallback(self, q: Query, reason: str, detail: str | None = None) -> dict:
        out = {"effect": FALLBACK[q.action], "rule_id": None, "reason": reason, "source": "fallback",
               "placerule": self.ref if self.valid else None, "zone_known": False}
        if detail:
            out["detail"] = detail
        return out

    def ask(self, q: Query) -> dict:
        if not self.valid:
            return self._fallback(q, "no_valid_placerule", self.problem)
        if q.at < self.valid_from or (self.valid_until is not None and q.at >= self.valid_until):
            return self._fallback(q, "outside_validity")
        local = q.at.astimezone(self.tz)
        zone = self.zones.get(q.zone_id)
        base = {"source": "placerule", "placerule": self.ref, "zone_known": zone is not None}
        if q.action != "traverse":
            return self._decide(q, local, zone, base)
        # Passing through a zone means being in it: a denied 'enter' also denies 'traverse',
        # unless a rule explicitly decides 'traverse' (and the enter ban is not absolute).
        enter = self._decide(replace(q, action="enter"), local, zone, base)
        if enter["reason"] == "absolute_rule":
            return enter
        result = self._decide(q, local, zone, base)
        if result["reason"] == "default" and enter["effect"] == "deny":
            return {"effect": "deny", "rule_id": enter["rule_id"], "reason": "enter_denied", **base}
        return result

    def _decide(self, q: Query, local: datetime, zone: dict | None, base: dict) -> dict:
        if q.task_type and zone is not None:
            for entry in zone.get("forbidden_task_types", []):
                pat, cond = (entry, None) if isinstance(entry, str) else (entry["pattern"], entry.get("condition"))
                if task_matches(pat, q.task_type) and _applies("deny", condition_state(cond, q, local)):
                    return {"effect": "deny", "rule_id": None, "reason": "task_forbidden", **base}
            allowed = zone.get("allowed_task_types", [])
            if allowed:
                ok = False
                for entry in allowed:
                    pat, cond = (entry, None) if isinstance(entry, str) else (entry["pattern"], entry.get("condition"))
                    if task_matches(pat, q.task_type) and _applies("allow", condition_state(cond, q, local)):
                        ok = True
                        break
                if not ok:
                    return {"effect": "deny", "rule_id": None, "reason": "task_not_allowed", **base}

        candidates = []
        for rule, actions in self.rules:
            if q.action not in actions:
                continue
            zs = _zone_score(rule["zone"], zone)
            if zs is None:
                continue
            ag = _agent_score(rule, q)
            if ag is None:
                continue
            if not _applies(rule["effect"], condition_state(rule.get("condition"), q, local)):
                continue
            candidates.append((rule, 3 * zs + ag))

        for rule, _ in candidates:
            if rule.get("absolute"):
                return {"effect": "deny", "rule_id": rule["rule_id"], "reason": "absolute_rule", **base}
        if not candidates:
            return {"effect": self.doc["defaults"][q.action], "rule_id": None, "reason": "default", **base}

        top = max(s for _, s in candidates)
        best = [r for r, s in candidates if s == top]
        effect = min((r["effect"] for r in best), key=EFFECT_RANK.get)
        winners = [r for r in best if r["effect"] == effect]
        out = {"effect": effect, "rule_id": winners[0]["rule_id"], "reason": "rule", **base}
        if effect == "require":
            out["requirements"] = merge_requirements([r["requirement"] for r in winners])
        return out


def ask(doc: dict, q: Query, expected_hash: str | None = None) -> dict:
    return Engine(doc, expected_hash).ask(q)
