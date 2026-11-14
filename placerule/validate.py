# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Validator: JSON Schema 2020-12 plus the semantic rules of SPEC section 8.

Every finding carries a stable code. HR0xx = schema, HR1xx = semantic error,
W2xx = warning (does not make the document invalid).
"""

import json
import math
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from jsonschema import Draft202012Validator

from . import geometry
from .sign import verify
from .vocab import schema

MESSAGES = {
    "HR001": "schema violation",
    "HR002": "number is not finite (NaN or Infinity)",
    "HR003": "nesting deeper than allowed",
    "HR004": "string is not valid Unicode (lone surrogate)",
    "HR101": "duplicate zone_id",
    "HR102": "rule refers to an unknown zone_id",
    "HR103": "polygon has fewer than 3 distinct points",
    "HR104": "polygon intersects itself",
    "HR105": "duplicate rule_id",
    "HR107": "valid_until is not after valid_from",
    "HR108": "time window is empty (from equals to)",
    "HR109": "date-time cannot be read",
    "HR110": "unknown time zone",
    "HR111": "task type is both allowed and forbidden in the same zone",
    "HR112": "effect 'require' without requirement",
    "HR113": "requirement on a rule whose effect is not 'require'",
    "HR114": "'absolute' is only allowed with effect 'deny'",
    "HR115": "agent_filter needs a concrete agent class, not '*'",
    "HR116": "the same presence is in when_present and when_absent",
    "HR117": "contradictory rules: same scope and condition, different effect",
    "HR118": "profile 'light' allows at most 10 rules",
    "HR119": "profile does not match map or place",
    "HR120": "coordinate outside WGS84 range",
    "HR121": "critical object lies outside its zone",
    "HR122": "zone level is not declared in map.levels",
    "HR123": "signature doc_hash does not match the document",
    "HR124": "signature does not verify",
    "HR125": "duplicate ifc_global_id",
    "W106": "zone_type selector matches no zone",
    "W201": "recording is allowed by default",
}

LIGHT_MAX_RULES = 10
LONE_SURROGATE = re.compile("[\ud800-\udfff]")  # a str never holds a valid pair as two chars
MAX_MESSAGE = 240  # jsonschema quotes the offending value; a hostile document must not make a huge line
MAX_DEPTH = 32  # deepest legal path in 0.1 is 7 levels; extensions get room, attackers do not


@dataclass(frozen=True)
class Issue:
    code: str
    path: str
    message: str

    @property
    def is_error(self) -> bool:
        return self.code.startswith("HR")

    def as_dict(self) -> dict:
        return {"code": self.code, "path": self.path, "message": self.message}


@dataclass
class Report:
    issues: list[Issue] = field(default_factory=list)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.is_error]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if not i.is_error]

    @property
    def ok(self) -> bool:
        return not self.errors

    def codes(self) -> list[str]:
        return [i.code for i in self.issues]

    def add(self, code: str, path: str, detail: str = "") -> None:
        msg = MESSAGES[code] + (f": {detail}" if detail else "")
        self.issues.append(Issue(code, path, msg))


_validator = None


def _schema_validator() -> Draft202012Validator:
    global _validator
    if _validator is None:
        _validator = Draft202012Validator(schema())
    return _validator


def _pointer(parts) -> str:
    return "/" + "/".join(str(p).replace("~", "~0").replace("/", "~1") for p in parts) if parts else ""


def parse_datetime(text: str) -> datetime | None:
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        return None
    return value if value.tzinfo is not None else None


def actions_of(rule: dict) -> list[str]:
    a = rule["action"]
    return [a] if isinstance(a, str) else list(a)


def _check_condition(rep: Report, cond: dict | None, path: str) -> None:
    if not cond:
        return
    tw = cond.get("time")
    if tw and tw["from"] == tw["to"]:
        rep.add("HR108", path + "/condition/time")
    both = set(cond.get("when_present", [])) & set(cond.get("when_absent", []))
    if both:
        rep.add("HR116", path + "/condition", ", ".join(sorted(both)))


def _structure(doc, rep: Report) -> None:
    """Iterative walk (no recursion): non-finite numbers and excessive nesting are refused before
    anything else touches the document."""
    stack = [(doc, [], 0)]
    while stack:
        value, path, depth = stack.pop()
        if depth > MAX_DEPTH:
            rep.add("HR003", _pointer(path), f"more than {MAX_DEPTH} levels")
            return
        if isinstance(value, float) and not math.isfinite(value):
            rep.add("HR002", _pointer(path))
        elif isinstance(value, int) and not isinstance(value, bool) and abs(value) > sys.float_info.max:
            rep.add("HR002", _pointer(path), "integer too large for a double")
        elif isinstance(value, str):
            if LONE_SURROGATE.search(value):
                rep.add("HR004", _pointer(path))
        elif isinstance(value, dict):
            for k in value:
                if LONE_SURROGATE.search(k):
                    rep.add("HR004", _pointer(path + [k]), "in a key")
            stack.extend((v, path + [k], depth + 1) for k, v in value.items())
        elif isinstance(value, list):
            stack.extend((v, path + [i], depth + 1) for i, v in enumerate(value))


def validate(doc) -> Report:
    rep = Report()
    _structure(doc, rep)
    if rep.errors:
        return rep
    errors = sorted(_schema_validator().iter_errors(doc), key=lambda e: list(e.absolute_path))
    for e in errors:
        detail = e.message if len(e.message) <= MAX_MESSAGE else e.message[:MAX_MESSAGE] + "..."
        rep.issues.append(Issue("HR001", _pointer(list(e.absolute_path)), f"{MESSAGES['HR001']}: {detail}"))
    if errors:
        return rep  # semantic rules assume a schema-valid document

    vf = parse_datetime(doc["valid_from"])
    if vf is None:
        rep.add("HR109", "/valid_from")
    if "valid_until" in doc:
        vu = parse_datetime(doc["valid_until"])
        if vu is None:
            rep.add("HR109", "/valid_until")
        elif vf is not None and vu <= vf:
            rep.add("HR107", "/valid_until")
    if "signature" in doc and parse_datetime(doc["signature"]["signed_at"]) is None:
        rep.add("HR109", "/signature/signed_at")

    try:
        ZoneInfo(doc["place"]["timezone"])
    except (ZoneInfoNotFoundError, ValueError):
        rep.add("HR110", "/place/timezone", doc["place"]["timezone"])

    profile, mapk = doc["profile"], doc["map"]["kind"]
    levels = {lv["level"] for lv in doc["map"].get("levels", [])}

    seen_zone, seen_ifc = {}, {}
    for i, z in enumerate(doc["zones"]):
        p = f"/zones/{i}"
        if z["zone_id"] in seen_zone:
            rep.add("HR101", p + "/zone_id", z["zone_id"])
        seen_zone.setdefault(z["zone_id"], z)
        if "ifc_global_id" in z:
            if z["ifc_global_id"] in seen_ifc:
                rep.add("HR125", p + "/ifc_global_id", z["ifc_global_id"])
            seen_ifc.setdefault(z["ifc_global_id"], i)
        poly = z["polygon"]
        if len(geometry.distinct_points(poly)) < 3:
            rep.add("HR103", p + "/polygon")
        elif geometry.self_intersects(poly):
            rep.add("HR104", p + "/polygon")
        if mapk == "wgs84":
            for k, (x, y) in enumerate(poly):
                if not (-180 <= x <= 180 and -90 <= y <= 90):
                    rep.add("HR120", f"{p}/polygon/{k}")
        if "level" in z and z["level"] not in levels:
            rep.add("HR122", p + "/level", z["level"])
        if len(geometry.distinct_points(poly)) >= 3:
            for k, obj in enumerate(z.get("critical_objects", [])):
                if not geometry.contains(poly, obj["position"]):
                    rep.add("HR121", f"{p}/critical_objects/{k}", obj["kind"])
        allowed = {t if isinstance(t, str) else t["pattern"] for t in z.get("allowed_task_types", [])}
        for k, t in enumerate(z.get("forbidden_task_types", [])):
            pat = t if isinstance(t, str) else t["pattern"]
            if pat in allowed:
                rep.add("HR111", f"{p}/forbidden_task_types/{k}", pat)
        for key in ("allowed_task_types", "forbidden_task_types"):
            for k, t in enumerate(z.get(key, [])):
                if isinstance(t, dict):
                    _check_condition(rep, t.get("condition"), f"{p}/{key}/{k}")

    zone_types = {z["zone_type"] for z in doc["zones"]}
    seen_rule = set()
    rules = doc["rules"]
    for i, r in enumerate(rules):
        p = f"/rules/{i}"
        if r["rule_id"] in seen_rule:
            rep.add("HR105", p + "/rule_id", r["rule_id"])
        seen_rule.add(r["rule_id"])
        zsel = r["zone"]
        if isinstance(zsel, str) and zsel != "*" and zsel not in seen_zone:
            rep.add("HR102", p + "/zone", zsel)
        if isinstance(zsel, dict) and zsel["zone_type"] not in zone_types:
            rep.add("W106", p + "/zone", zsel["zone_type"])
        eff = r["effect"]
        if eff == "require" and "requirement" not in r:
            rep.add("HR112", p)
        if eff != "require" and "requirement" in r:
            rep.add("HR113", p + "/requirement")
        if r.get("absolute") and eff != "deny":
            rep.add("HR114", p + "/absolute")
        if "agent_filter" in r and r["agent"] == "*":
            rep.add("HR115", p + "/agent_filter")
        _check_condition(rep, r.get("condition"), p)

    def scope(r):
        return (r["agent"], json.dumps(r.get("agent_filter"), sort_keys=True),
                json.dumps(r["zone"], sort_keys=True), json.dumps(r.get("condition"), sort_keys=True))

    # HR117, one finding per rule that contradicts an earlier one (the first it contradicts).
    # seen[scope][effect][action] = (index, rule_id) of the first rule with that effect on that action.
    seen: dict = {}
    for j, r in enumerate(rules):
        by_effect = seen.setdefault(scope(r), {})
        acts = actions_of(r)
        hits = [first for effect, table in by_effect.items() if effect != r["effect"]
                for a in acts if (first := table.get(a)) is not None]
        if hits:
            rep.add("HR117", f"/rules/{j}", f"{min(hits)[1]} vs {r['rule_id']}")
        table = by_effect.setdefault(r["effect"], {})
        for a in acts:
            table.setdefault(a, (j, r["rule_id"]))

    if profile == "light":
        if len(rules) > LIGHT_MAX_RULES:
            rep.add("HR118", "/rules", str(len(rules)))
        if mapk not in ("roomplan", "plan"):
            rep.add("HR119", "/map/kind", "light needs map kind roomplan or plan")
    elif profile == "pro":
        if mapk not in ("ifc", "plan"):
            rep.add("HR119", "/map/kind", "pro needs map kind ifc or plan")
        if not levels:
            rep.add("HR119", "/map/levels", "pro needs declared levels")
        for i, z in enumerate(doc["zones"]):
            if "level" not in z:
                rep.add("HR119", f"/zones/{i}", "pro needs a level on every zone")
    elif profile == "city":
        if mapk != "wgs84":
            rep.add("HR119", "/map/kind", "city needs map kind wgs84")
        if doc["place"]["kind"] != "public_space":
            rep.add("HR119", "/place/kind", "city needs place kind public_space")

    for action in ("record_video", "record_audio"):
        if doc["defaults"][action] == "allow":
            rep.add("W201", f"/defaults/{action}")

    if "signature" in doc:
        ok, reason = verify(doc)
        if not ok:
            rep.add("HR123" if reason == "hash_mismatch" else "HR124", "/signature", reason)
    return rep
