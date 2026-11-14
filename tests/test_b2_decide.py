# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B2: decision table, deny-wins property, fallback, speed."""

import copy
import time

import pytest
from conftest import ROOT, VALID, load

from placerule.canon import doc_hash
from placerule.decide import Engine, ask, make_query

TABLE = load(ROOT / "examples" / "decisions.json")
DOCS = {name: load(VALID / name) for name in TABLE["default_at"]}
ENGINES = {name: Engine(doc) for name, doc in DOCS.items()}


def query_of(case):
    q = dict(case["q"])
    q.setdefault("at", TABLE["default_at"][case["doc"]])
    return make_query(q)


def test_table_has_at_least_sixty_cases():
    assert len(TABLE["cases"]) >= 60
    assert len({c["id"] for c in TABLE["cases"]}) == len(TABLE["cases"])


@pytest.mark.parametrize("case", TABLE["cases"], ids=[c["id"] for c in TABLE["cases"]])
def test_decision_table(case):
    got = ENGINES[case["doc"]].ask(query_of(case))
    exp = case["expect"]
    assert (got["effect"], got["rule_id"], got["reason"]) == (exp["effect"], exp["rule_id"], exp["reason"])
    assert got["source"] == exp.get("source", "placerule")
    assert got.get("requirements") == exp.get("requirements")
    if "zone_known" in exp:
        assert got["zone_known"] == exp["zone_known"]
    if got["source"] == "placerule":
        assert got["placerule"]["hash"] == doc_hash(DOCS[case["doc"]])


def _rule(case):
    return next(r for r in DOCS[case["doc"]]["rules"] if r["rule_id"] == case["expect"]["rule_id"])


# An unconditional twin of an unconditional rule would be a contradiction (HR117), so only
# conditional deny rules take part.
DENIED_BY_RULE = [c for c in TABLE["cases"] if c["expect"]["effect"] == "deny" and c["expect"]["reason"] == "rule"
                  and "condition" in _rule(c)]


@pytest.mark.parametrize("case", DENIED_BY_RULE, ids=[c["id"] for c in DENIED_BY_RULE])
def test_deny_wins_against_equally_specific_allow(case):
    """Property: an unconditional allow with exactly the scope of the deciding deny rule changes nothing."""
    doc = copy.deepcopy(DOCS[case["doc"]])
    rule = next(r for r in doc["rules"] if r["rule_id"] == case["expect"]["rule_id"])
    twin = {k: rule[k] for k in ("agent", "agent_filter", "zone", "action") if k in rule}
    twin.update({"rule_id": "twin-allow", "effect": "allow"})
    doc["rules"].append(twin)
    assert Engine(doc).valid
    got = Engine(doc).ask(query_of(case))
    assert got["effect"] == "deny" and got["rule_id"] == rule["rule_id"]


def test_more_specific_deny_overrides_wildcard_allow(hotel):
    hotel["rules"].append({"rule_id": "x1", "agent": "cleaning_robot", "zone": "H1-EG-LOBBY",
                           "action": "record_video", "effect": "deny"})
    q = make_query({"agent": "cleaning_robot", "zone": "H1-EG-LOBBY", "action": "record_video",
                    "at": "2027-03-10T14:03:00+01:00"})
    got = ask(hotel, q)
    assert (got["effect"], got["rule_id"]) == ("deny", "x1")


def test_requirements_merge_strictly(hotel):
    hotel["rules"].append({"rule_id": "x2", "agent": "transport_robot", "zone": "H1-EG-KUECHE", "action": "enter",
                           "effect": "require", "condition": {"mode": ["normal"]},
                           "requirement": {"speed_max_mps": 0.2, "escort": True, "notify": "kueche@example.org"}})
    q = make_query({"agent": "transport_robot", "zone": "H1-EG-KUECHE", "action": "enter", "mode": "normal",
                    "at": "2027-03-10T14:03:00+01:00"})
    got = ask(hotel, q)
    assert got["effect"] == "require" and got["rule_id"] == "r06"
    assert got["requirements"] == {"speed_max_mps": 0.2, "announce": True, "escort": True, "notify": ["kueche@example.org"]}


def test_fallback_without_valid_document(hotel):
    q = make_query({"agent": "cleaning_robot", "zone": "H1-EG-LOBBY", "action": "record_video",
                    "at": "2027-03-10T14:03:00+01:00"})
    assert ask(None, q)["effect"] == "deny"
    broken = copy.deepcopy(hotel)
    del broken["defaults"]["enter"]
    got = ask(broken, q)
    assert (got["effect"], got["reason"], got["detail"], got["source"]) == \
        ("deny", "no_valid_placerule", "invalid_document", "fallback")
    enter = make_query({"agent": "cleaning_robot", "zone": "H1-EG-LOBBY", "action": "enter",
                        "at": "2027-03-10T14:03:00+01:00"})
    assert ask(broken, enter)["effect"] == "unregulated"


def test_expected_hash_must_match(hotel):
    q = make_query({"agent": "cleaning_robot", "zone": "H1-EG-LOBBY", "action": "record_video",
                    "at": "2027-03-10T14:03:00+01:00"})
    assert ask(hotel, q, expected_hash=doc_hash(hotel))["effect"] == "allow"
    got = ask(hotel, q, expected_hash="sha256:" + "0" * 64)
    assert (got["effect"], got["detail"]) == ("deny", "hash_mismatch")


def test_query_needs_offset_and_known_fields():
    with pytest.raises(ValueError):
        make_query({"agent": "drone", "zone": "x", "action": "enter", "at": "2027-03-10T14:03:00"})
    with pytest.raises(ValueError):
        make_query({"agent": "drone", "zone": "x", "action": "enter", "at": "2027-03-10T14:03:00Z", "colour": 1})


def test_ask_is_fast():
    engine = ENGINES["pro-hotel-rhein.json"]
    queries = [query_of(c) for c in TABLE["cases"] if c["doc"] == "pro-hotel-rhein.json"]
    n = 0
    start = time.process_time()
    while n < 5000:
        for q in queries:
            engine.ask(q)
            n += 1
    per_query_ms = (time.process_time() - start) * 1000 / n
    assert per_query_ms < 5, per_query_ms
