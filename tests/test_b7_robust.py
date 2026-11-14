# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B7: hostile and broken input. Nothing may crash; invalid input is refused with a code;
whatever the validator accepts, the engine can answer."""

import copy
import json
import math
import random
import subprocess
import sys
import time
from datetime import datetime, timedelta

import pytest
from conftest import ROOT, VALID, load

from placerule import validate
from placerule.decide import Engine, Query, make_query
from placerule.discovery import fetch, parse_ndef_uri
from placerule.vocab import ACTIONS, AGENT_CLASSES, MODES, PRESENCE

EFFECTS = {"allow", "deny", "require", "unregulated"}
BASES = ["pro-hotel-rhein.json", "pro-klinik-station.json", "light-familie-de.json",
         "city-musterstadt-innenstadt.json", "pro-hotel-rhein-signed.json"]


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_numbers_are_refused(hotel, value):
    hotel["zones"][2]["polygon"][1][0] = value
    rep = validate(hotel)
    assert rep.codes() == ["HR002"] and rep.issues[0].path == "/zones/2/polygon/1/0"
    assert Engine(hotel).problem == "invalid_document"


def test_non_finite_number_in_extension(hotel):
    hotel["x-sensor"] = {"calibration": [1.0, math.nan]}
    assert validate(hotel).codes() == ["HR002"]


@pytest.mark.parametrize("depth,refused", [(20, False), (31, False), (40, True), (5000, True)])
def test_nesting_limit(hotel, depth, refused):
    deep = node = {}
    for _ in range(depth):
        node["a"] = {}
        node = node["a"]
    hotel["x-deep"] = deep
    rep = validate(hotel)
    assert ("HR003" in rep.codes()) is refused
    engine = Engine(hotel)  # must not raise RecursionError
    assert engine.valid is not refused


def test_size_limits(hotel):
    rule = {"rule_id": "x", "agent": "*", "zone": "*", "action": "speak", "effect": "allow"}
    too_many = copy.deepcopy(hotel)
    too_many["rules"] = [dict(rule, rule_id=f"x{i}") for i in range(2001)]
    rep = validate(too_many)
    assert rep.codes() == ["HR001"] and rep.issues[0].path == "/rules"
    zone = hotel["zones"][0]
    many_zones = copy.deepcopy(hotel)
    many_zones["zones"] = [dict(zone, zone_id=f"z{i}") for i in range(5001)]
    assert validate(many_zones).issues[0].path == "/zones"


def test_validator_is_fast_at_the_limit(hotel):
    """2000 rules, all with the same scope: the worst case of the contradiction check (HR117)."""
    hotel["rules"] = [{"rule_id": f"x{i}", "agent": "*", "zone": "H1-EG-LOBBY", "action": "speak",
                       "effect": "allow", "condition": {"time": {"from": f"{i // 60 % 24:02d}:{i % 60:02d}", "to": "24:00"}}}
                      for i in range(2000)]
    start = time.process_time()
    rep = validate(hotel)
    assert time.process_time() - start < 5
    assert rep.ok


@pytest.mark.parametrize("raw", [None, 3, "text", [], [{}], {"type": "Placerule"}, {"@context": None}])
def test_any_json_value_gets_a_report(raw):
    rep = validate(raw)
    assert not rep.ok and rep.codes()[0] == "HR001"
    assert Engine(raw).problem == ("not_found" if raw is None else "invalid_document")


BAD_QUERIES = [
    {"agent": "toaster", "zone": "z", "action": "enter", "at": "2027-03-10T14:03:00+01:00"},
    {"agent": "drone", "zone": "z", "action": "fly", "at": "2027-03-10T14:03:00+01:00"},
    {"agent": "drone", "zone": "", "action": "enter", "at": "2027-03-10T14:03:00+01:00"},
    {"agent": "drone", "zone": "z" * 201, "action": "enter", "at": "2027-03-10T14:03:00+01:00"},
    {"agent": "drone", "zone": "z", "action": "enter", "at": "2027-03-10T14:03:00+01:00", "presence": ["aliens"]},
    {"agent": "drone", "zone": "z", "action": "enter", "at": "2027-03-10T14:03:00+01:00", "presence": "guests"},
    {"agent": "drone", "zone": "z", "action": "enter", "at": "2027-03-10T14:03:00+01:00", "presence": [{}]},
    {"agent": "drone", "zone": "z", "action": "enter", "at": "2027-03-10T14:03:00+01:00", "mode": "party"},
    {"agent": "drone", "zone": "z", "action": "enter", "at": "2027-03-10T14:03:00+01:00", "task": "AB-CLEAN-*"},
    {"agent": "drone", "zone": "z", "action": "enter", "at": 1234},
    {"agent": "drone", "zone": "z", "action": "enter", "at": "yesterday"},
    {"agent": "drone", "zone": "z", "action": "enter"},
    ["agent", "drone"],
]


@pytest.mark.parametrize("q", BAD_QUERIES, ids=[str(i) for i in range(len(BAD_QUERIES))])
def test_bad_queries_are_refused_with_value_error(q):
    with pytest.raises(ValueError):
        make_query(q)


def test_ndef_with_broken_utf8():
    with pytest.raises(ValueError):
        parse_ndef_uri(b"\xd1\x01\x03U\x04\xff\xfe")


def test_fetch_survives_absurd_json(tmp_path):
    deep = tmp_path / "deep.json"
    deep.write_text("[" * 200000 + "]" * 200000)
    assert fetch(str(deep)) == (None, "not_json")
    binary = tmp_path / "bin.json"
    binary.write_bytes(b"\xff\xfe\x00garbage")
    assert fetch(str(binary)) == (None, "not_json")


def run(*args):
    return subprocess.run([sys.executable, "-m", "placerule.cli", *args], cwd=ROOT, capture_output=True, text=True)


def test_cli_never_shows_a_traceback(tmp_path):
    listing = tmp_path / "list.json"
    listing.write_text("[1, 2]")
    nan = tmp_path / "nan.json"
    nan.write_text('{"x": NaN}')
    cases = [
        (("validate", str(tmp_path)), 0),  # a directory
        (("hash", str(listing)), 1),
        (("hash", str(nan)), 1),
        (("validate", str(nan)), 1),
        (("ask", str(VALID / "pro-hotel-rhein.json"), "--agent", "drone", "--zone", "x", "--action", "fly",
          "--at", "2027-03-10T14:03:00+01:00"), 2),
        (("ask", str(VALID / "pro-hotel-rhein.json"), "--agent", "drone", "--zone", "x", "--action", "enter",
          "--at", "2027-03-10T14:03:00+01:00", "--presence", "aliens"), 2),
    ]
    for args, code in cases:
        r = run(*args)
        assert "Traceback" not in r.stderr, (args, r.stderr)
        assert r.returncode != 0 if code == 0 else r.returncode == code, (args, r.returncode, r.stderr)


# --- seeded fuzzing --------------------------------------------------------------------------

POOL = [None, True, False, 0, -1, 1.5, 10 ** 12, "", "*", "x" * 300, "deny", "H1-EG-LOBBY", [], {}, [[0, 0]],
        [[0, 0], [1, 0], [1, 1]], {"zone_type": "room"}, ["enter"], {"time": {"from": "22:00", "to": "07:00"}},
        "2027-01-01T00:00:00+01:00", "AB-CLEAN-*", {"speed_max_mps": 0.1}]


def _paths(value, path=()):
    yield path
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _paths(v, path + (k,))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _paths(v, path + (i,))


def _get(doc, path):
    for key in path:
        doc = doc[key]
    return doc


def _mutate(doc, rng):
    """Hostile edits (delete, duplicate, foreign value) and plausible ones (a value of the same
    type taken from elsewhere in the same document: another zone id, effect, time ...)."""
    out = copy.deepcopy(doc)
    paths = [p for p in _paths(out) if p]
    leaves = {}
    for p in paths:
        v = _get(out, p)
        if isinstance(v, (str, int, float, bool)):
            leaves.setdefault(type(v), []).append(v)
    for _ in range(rng.randint(1, 2)):
        path = rng.choice(paths)
        try:
            parent = _get(out, path[:-1])
            last = path[-1]
            current = parent[last]
            op = rng.random()
            if op < 0.6 and type(current) in leaves:
                parent[last] = rng.choice(leaves[type(current)])
            elif op < 0.7 and isinstance(parent, dict):
                del parent[last]
            elif op < 0.8 and isinstance(parent, list):
                parent.append(copy.deepcopy(current))
            else:
                parent[last] = copy.deepcopy(rng.choice(POOL))
        except (KeyError, IndexError, TypeError):
            continue
    return out


def _random_query(doc, rng, base_time):
    zones = [z["zone_id"] for z in doc.get("zones", []) if isinstance(z, dict) and isinstance(z.get("zone_id"), str)]
    q = Query(agent_class=rng.choice(AGENT_CLASSES), zone_id=rng.choice(zones + ["nowhere"]), action=rng.choice(ACTIONS),
              at=base_time + timedelta(hours=rng.randint(0, 24 * 400)),
              presence=rng.choice([None, frozenset(), frozenset(rng.sample(PRESENCE, 2))]),
              mode=rng.choice([None, *MODES]), task_type=rng.choice([None, "AB-CLEAN-BATH-01", "AB-FLOOR-HALL-02"]))
    return q


def test_fuzz_validator_and_engine_never_crash():
    rng = random.Random(20261112)
    base_time = datetime.fromisoformat("2026-12-01T00:00:00+01:00")
    docs = [load(VALID / name) for name in BASES]
    accepted = refused = 0
    for i in range(3000):
        doc = _mutate(docs[i % len(docs)], rng)
        rep = validate(doc)
        assert all(issue.code in {"HR001", "HR002", "HR003"} or issue.code.startswith(("HR1", "W"))
                   for issue in rep.issues)
        engine = Engine(doc)
        if not rep.ok:
            refused += 1
            assert not engine.valid
            continue
        accepted += 1
        for _ in range(5):
            answer = engine.ask(_random_query(doc, rng, base_time))
            assert answer["effect"] in EFFECTS
            assert answer["source"] in {"placerule", "fallback"}
            json.dumps(answer)  # always serialisable
    assert accepted > 300 and refused > 300, (accepted, refused)
