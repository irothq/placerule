# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B14: simulation without hardware. A robot lives in a grid world with the masks the ROS adapter
publishes; an independent auditor asks the decision engine at every step whether the robot obeyed."""

import copy
import json
from datetime import datetime

import pytest
from conftest import ROOT, VALID, load

from placerule.cli import main
from placerule.decide import Engine
from placerule.ros_bridge import SPEED_MULTIPLIER, Context, Grid, evaluate, evaluate_ahead, speed_value
from placerule.sim import scenario_from_dict, simulate

HOTEL = load(VALID / "pro-hotel-rhein.json")
EVENING = ROOT / "examples" / "sim" / "hotel-eg-evening.json"
CLEANING = ROOT / "examples" / "sim" / "hotel-og1-cleaning.json"


def scenario(**over) -> dict:
    base = {
        "level": "EG",
        "grid": {"resolution": 0.5, "origin": [0, 0], "width": 60, "height": 48},
        "start": "2027-03-10T14:00:00+01:00",
        "duration_min": 60,
        "reevaluate_s": 60,
        "robots": [{"id": "t1", "agent": "transport_robot", "speed_mps": 0.8, "start": [1.25, 1.25],
                    "missions": [{"goal": [1.25, 23.25]}]}],
    }
    base.update(over)
    return base


def run(raw: dict, doc=None, **kw):
    doc = doc or HOTEL
    return simulate(Engine(doc), scenario_from_dict(raw, doc), **kw)


def robot(report, rid):
    return next(r for r in report["robots"] if r["id"] == rid)


# --- masks ---------------------------------------------------------------------------------

def test_speed_mask_never_allows_more_than_the_requirement():
    """round() made a 0.33 m/s requirement a 0.35 m/s mask value."""
    for mps in (0.33, 0.37, 0.5, 0.49, 1.23, 0.07):
        assert speed_value(mps) * SPEED_MULTIPLIER <= mps + 1e-9, mps
    assert speed_value(0.03) == 1  # below the mask resolution the smallest value is the best a mask can say
    assert speed_value(9.0) == 100


def test_evaluate_ahead_is_the_most_restrictive_of_now_and_later():
    grid = Grid(0.5, 0, 0, 60, 48)
    engine = Engine(HOTEL)
    ctx = Context("transport_robot", datetime.fromisoformat("2027-03-10T21:59:40+01:00"))
    now = evaluate(engine, ctx, "EG", grid)
    ahead = evaluate_ahead(engine, ctx, "EG", grid, 60)
    kitchen_cell = int(15 / 0.5) * grid.width + int(5 / 0.5)  # (x 5 m, y 15 m)
    assert now.keepout[kitchen_cell] == 0 and ahead.keepout[kitchen_cell] == 100
    assert all(a >= n for a, n in zip(ahead.keepout, now.keepout))
    assert "H1-EG-KUECHE" in ahead.no_goal and "H1-EG-KUECHE" not in now.no_goal
    assert evaluate_ahead(engine, ctx, "EG", grid, 0).keepout == now.keepout


# --- behaviour -----------------------------------------------------------------------------

def test_transport_robot_goes_around_the_kitchen_at_night_and_through_it_by_day():
    night = run(scenario(start="2027-03-10T23:30:00+01:00"))
    day = run(scenario(start="2027-03-10T14:00:00+01:00"))
    n, d = robot(night, "t1"), robot(day, "t1")
    assert n["missions"][0]["status"] == "done" and d["missions"][0]["status"] == "done"
    assert n["distance_m"] > d["distance_m"] + 15  # the detour east of the technical room
    assert night["violations"] == [] and day["violations"] == []
    assert night["summary"]["ok"] and day["summary"]["ok"]


def test_robot_is_slow_in_the_kitchen_by_day():
    d = robot(run(scenario()), "t1")
    assert d["max_speed_in"]["H1-EG-KUECHE"] <= 0.5 + 1e-9
    assert d["max_speed_in"]["H1-EG-LOBBY"] == pytest.approx(0.8)


def test_goal_zone_that_is_denied_is_not_entered():
    raw = scenario(robots=[{"id": "t1", "agent": "transport_robot", "speed_mps": 0.8, "start": [1.25, 1.25],
                            "missions": [{"goal_zone": "H1-EG-TECHNIK"}]}])
    r = robot(run(raw), "t1")
    assert r["missions"][0]["status"] == "denied" and r["distance_m"] == 0
    assert r["missions"][0]["reason"] == "absolute_rule"


def test_robot_waits_for_a_zone_that_opens_later():
    raw = scenario(start="2027-03-10T05:50:00+01:00", duration_min=30,
                   robots=[{"id": "t1", "agent": "transport_robot", "speed_mps": 0.8, "start": [1.25, 1.25],
                            "missions": [{"goal": [1.25, 23.25]}]}])
    # kitchen opens at 06:00, but there is a way around: the robot does not wait, it detours
    r = robot(run(raw), "t1")
    assert r["missions"][0]["status"] == "done"
    raw["robots"][0]["missions"] = [{"goal_zone": "H1-EG-KUECHE"}]
    r = robot(run(raw), "t1")
    assert r["missions"][0]["status"] == "done"
    assert r["missions"][0]["waited_s"] > 0
    assert r["missions"][0]["arrived_at"] >= "2027-03-10T06:00:00+01:00"
    assert run(raw)["violations"] == []


def test_robot_inside_a_zone_that_closes_leaves_it():
    raw = scenario(start="2027-03-10T21:30:00+01:00", duration_min=60,
                   robots=[{"id": "t1", "agent": "transport_robot", "speed_mps": 0.8, "start": [1.25, 1.25],
                            "missions": [{"goal_zone": "H1-EG-KUECHE", "dwell_s": 1800}, {"goal": [1.25, 23.25]}]}])
    report = run(raw)
    r = robot(report, "t1")
    assert [m["status"] for m in r["missions"]] == ["done", "done"]
    assert r["evacuations"] == 1
    assert report["violations"] == []


def test_a_policy_that_changes_while_the_robot_is_inside_is_audited_with_a_grace_time():
    raw = scenario(start="2027-03-10T21:30:00+01:00", duration_min=60, grace_s=0, lookahead_s=0,
                   robots=[{"id": "t1", "agent": "transport_robot", "speed_mps": 0.8, "start": [1.25, 1.25],
                            "missions": [{"goal": [5.25, 15.25], "dwell_s": 1800}]}])
    report = run(raw)  # no look-ahead: the robot is in the middle of the kitchen when it closes at 22:00
    assert any(v["kind"] == "stayed_in_denied_zone" for v in report["violations"])  # grace 0: leaving takes seconds
    raw["grace_s"] = 120
    assert run(raw)["violations"] == []


def test_stale_masks_would_let_a_robot_walk_into_a_zone_that_closes_a_second_later():
    """The node refreshes masks every reevaluate_s; without a look-ahead a robot entering after the
    rule changed still sees yesterday's mask. 21:59:50 + ~11 s to the kitchen door = 22:00:01."""
    raw = scenario(start="2027-03-10T21:59:50+01:00", duration_min=10, lookahead_s=0,
                   robots=[{"id": "t1", "agent": "transport_robot", "speed_mps": 0.8, "start": [11.75, 1.25],
                            "missions": [{"goal_zone": "H1-EG-KUECHE"}]}])
    stale = run(raw)
    assert any(v["kind"] == "entered_denied_zone" for v in stale["violations"])
    raw["lookahead_s"] = 60  # what the node does by default
    safe = run(raw)
    assert safe["violations"] == []
    assert robot(safe, "t1")["missions"][0]["status"] == "denied"  # refused for the coming minute


def test_delivery_robot_filter_decides_who_reaches_the_reception():
    raw = scenario(robots=[
        {"id": "d1", "agent": "delivery_robot", "manufacturer": "Example Robotics", "model": "D2", "speed_mps": 0.8,
         "start": [1.25, 1.25], "missions": [{"goal_zone": "H1-EG-REZ"}]},
        {"id": "d2", "agent": "delivery_robot", "speed_mps": 0.8, "start": [1.25, 1.25],
         "missions": [{"goal_zone": "H1-EG-REZ"}]}])
    report = run(raw)
    assert robot(report, "d1")["missions"][0]["status"] == "done"
    assert robot(report, "d2")["missions"][0]["status"] == "denied"
    assert report["violations"] == []


def test_camera_is_off_in_rooms_and_the_auditor_checks_it():
    raw = scenario(level="OG1", grid={"resolution": 0.5, "origin": [0, 0], "width": 52, "height": 20},
                   robots=[{"id": "c1", "agent": "cleaning_robot", "speed_mps": 0.6, "start": [1, 1.5],
                            "presence": [], "missions": [{"goal_zone": "H1-OG1-101", "dwell_s": 120}]}])
    report = run(raw)
    r = robot(report, "c1")
    assert r["missions"][0]["status"] == "done" and report["violations"] == []
    assert r["camera_off_s"] > 100  # the dwell in the room
    naive = run(raw, naive=True)
    assert any(v["kind"] == "recording_denied_zone" for v in naive["violations"])


def test_guests_in_the_room_keep_the_cleaning_robot_out():
    raw = scenario(level="OG1", grid={"resolution": 0.5, "origin": [0, 0], "width": 52, "height": 20},
                   robots=[{"id": "c1", "agent": "cleaning_robot", "speed_mps": 0.6, "start": [1, 1.5],
                            "presence": ["guests"], "missions": [{"goal_zone": "H1-OG1-101"}]}])
    assert robot(run(raw), "c1")["missions"][0]["status"] == "denied"


# --- the auditor is independent of the masks ----------------------------------------------

def test_a_robot_that_ignores_the_masks_is_caught():
    raw = scenario(start="2027-03-10T23:30:00+01:00",
                   robots=[{"id": "t1", "agent": "transport_robot", "speed_mps": 0.8, "start": [1.25, 1.25],
                            "missions": [{"goal": [1.25, 23.25]}]}])
    naive = run(raw, naive=True)
    kinds = {v["kind"] for v in naive["violations"]}
    assert "entered_denied_zone" in kinds and not naive["summary"]["ok"]
    assert robot(naive, "t1")["distance_m"] < robot(run(raw), "t1")["distance_m"]  # it takes the forbidden shortcut


def test_a_mask_with_the_old_rounding_is_caught_by_the_auditor(monkeypatch):
    import placerule.ros_bridge as rb
    monkeypatch.setattr(rb, "speed_value", lambda mps: max(1, min(100, round(mps / SPEED_MULTIPLIER))))
    doc = copy.deepcopy(HOTEL)
    for r in doc["rules"]:
        if r["rule_id"] == "r06":
            r["requirement"]["speed_max_mps"] = 0.33
    report = run(scenario(), doc)
    assert any(v["kind"] == "too_fast" for v in report["violations"])
    monkeypatch.undo()
    assert run(scenario(), doc)["violations"] == []


# --- scenario files, reports, command line ----------------------------------------------------

def test_the_example_scenarios_run_clean_and_the_naive_run_does_not():
    for path, doc_name in ((EVENING, "pro-hotel-rhein.json"), (CLEANING, "pro-hotel-rhein.json")):
        doc = load(VALID / doc_name)
        raw = json.loads(path.read_text("utf-8"))
        report = simulate(Engine(doc), scenario_from_dict(raw, doc))
        assert report["violations"] == [] and report["summary"]["ok"], path.name
        naive = simulate(Engine(doc), scenario_from_dict(raw, doc), naive=True)
        assert naive["violations"], path.name


def test_simulation_is_deterministic():
    raw = json.loads(EVENING.read_text("utf-8"))
    a = json.dumps(run(raw), sort_keys=True)
    assert a == json.dumps(run(raw), sort_keys=True)


def test_report_counts_are_consistent():
    report = run(json.loads(EVENING.read_text("utf-8")))
    s = report["summary"]
    assert s["robots"] == len(report["robots"]) and s["violations"] == len(report["violations"]) == 0
    assert s["missions_done"] + s["missions_failed"] == sum(len(r["missions"]) for r in report["robots"])


@pytest.mark.parametrize("patch,match", [
    ({"start": "2027-03-10T14:00:00"}, "offset"),
    ({"duration_min": 0}, "duration_min"),
    ({"grid": {"resolution": 0, "origin": [0, 0], "width": 5, "height": 5}}, "resolution"),
    ({"robots": []}, "robots"),
    ({"robots": [{"id": "a", "agent": "toaster", "speed_mps": 1, "start": [1, 1], "missions": [{"goal": [1, 1]}]}]},
     "agent"),
    ({"robots": [{"id": "a", "agent": "humanoid", "speed_mps": 0, "start": [1, 1], "missions": [{"goal": [1, 1]}]}]},
     "speed"),
    ({"robots": [{"id": "a", "agent": "humanoid", "speed_mps": 1, "start": [1, 1],
                  "missions": [{"goal_zone": "NOPE"}]}]}, "NOPE"),
    ({"robots": [{"id": "a", "agent": "humanoid", "speed_mps": 1, "start": [999, 1],
                  "missions": [{"goal": [1, 1]}]}]}, "inside the grid"),
    ({"robots": [{"id": "a", "agent": "humanoid", "speed_mps": 1, "start": [1, 1],
                  "missions": [{"goal": [1, 1], "goal_zone": "H1-EG-LOBBY"}]}]}, "exactly one"),
    ({"robots": [{"id": "a", "agent": "humanoid", "speed_mps": 1, "start": [1, 1], "missions": [{"goal": [1, 1]}]},
                 {"id": "a", "agent": "humanoid", "speed_mps": 1, "start": [1, 1], "missions": [{"goal": [1, 1]}]}]},
     "duplicate"),
    ({"surprise": 1}, "surprise"),
])
def test_scenario_errors_say_what_is_wrong(patch, match):
    with pytest.raises(ValueError, match=match):
        scenario_from_dict(scenario(**patch), HOTEL)


def test_cli_simulate_writes_report_and_trace(tmp_path, capsys):
    out, trace = tmp_path / "report.json", tmp_path / "trace.jsonl"
    code = main(["simulate", str(VALID / "pro-hotel-rhein.json"), str(EVENING), "-o", str(out), "--trace", str(trace)])
    printed = json.loads(capsys.readouterr().out)
    assert code == 0 and printed["summary"]["ok"]
    report = json.loads(out.read_text("utf-8"))
    assert report["summary"] == printed["summary"]
    rows = [json.loads(line) for line in trace.read_text("utf-8").splitlines()]
    assert rows and {"robot", "t", "xy", "zones"} <= set(rows[0])


def test_cli_simulate_naive_exits_1_and_reports_violations(capsys):
    code = main(["simulate", str(VALID / "pro-hotel-rhein.json"), str(EVENING), "--naive"])
    assert code == 1 and json.loads(capsys.readouterr().out)["summary"]["violations"] > 0


def test_cli_simulate_with_a_broken_scenario_is_a_usage_error(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(scenario(duration_min=-1)), "utf-8")
    assert main(["simulate", str(VALID / "pro-hotel-rhein.json"), str(bad)]) == 2
    assert "duration_min" in capsys.readouterr().err


def test_cli_simulate_refuses_an_invalid_document(tmp_path, capsys):
    doc = copy.deepcopy(HOTEL)
    doc["revision"] = 0
    path = tmp_path / "bad-doc.json"
    path.write_text(json.dumps(doc), "utf-8")
    assert main(["simulate", str(path), str(EVENING)]) == 1
    assert "not valid" in capsys.readouterr().err


def test_a_goal_that_lies_inside_a_closed_zone_is_never_reached():
    """Planning must not cross keep-out even when there is no other way: the robot waits (status timeout)."""
    raw = scenario(start="2027-03-10T23:30:00+01:00", duration_min=20,
                   robots=[{"id": "t1", "agent": "transport_robot", "speed_mps": 0.8, "start": [1.25, 1.25],
                            "missions": [{"goal": [5.25, 15.25]}]}])
    report = run(raw)
    r = robot(report, "t1")
    assert r["missions"][0]["status"] == "timeout" and r["distance_m"] == 0
    assert report["violations"] == []


def test_a_robot_that_starts_inside_a_zone_that_is_closed_leaves_it():
    raw = scenario(start="2027-03-10T23:30:00+01:00", duration_min=20,
                   robots=[{"id": "t1", "agent": "transport_robot", "speed_mps": 0.8, "start": [5.25, 15.25],
                            "missions": [{"goal": [1.25, 1.25]}]}])
    report = run(raw)
    r = robot(report, "t1")
    assert r["missions"][0]["status"] == "done" and r["evacuations"] == 1
    assert report["violations"] == []  # it was placed there: it has the grace time to leave, like any other robot
    raw["grace_s"] = 0
    assert any(v["kind"] == "stayed_in_denied_zone" for v in run(raw)["violations"])
