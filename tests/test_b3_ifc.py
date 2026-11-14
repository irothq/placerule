# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B3: IFC sample → Placerule-Pro. Expectations come from tools/sample_building.json (written by hand)."""

import json
import subprocess
import sys
import time

import pytest

ifcopenshell = pytest.importorskip("ifcopenshell")
import ifcopenshell.geom  # noqa: E402

from conftest import ROOT, load  # noqa: E402

from placerule.decide import Engine, make_query  # noqa: E402
from placerule.ifc import from_ifc, guess_zone_type, ifc_check, read_zones  # noqa: E402
from placerule.validate import validate  # noqa: E402

IFC = ROOT / "examples" / "ifc" / "musterhaus-b.ifc"
META = ROOT / "examples" / "ifc" / "musterhaus-b.meta.json"
GENERATED = ROOT / "examples" / "ifc" / "musterhaus-b.placerule.json"
TABLE = load(ROOT / "tools" / "sample_building.json")
SPACES = [(st, sp) for st in TABLE["storeys"] for sp in st["spaces"]]


def cyclic_equal(a, b, tol=1e-6):
    if len(a) != len(b):
        return False
    n = len(a)
    for shift in range(n):
        if all(abs(a[(i + shift) % n][0] - b[i][0]) <= tol and abs(a[(i + shift) % n][1] - b[i][1]) <= tol
               for i in range(n)):
            return True
    return False


@pytest.fixture(scope="module")
def zones():
    levels, zs, notes = read_zones(str(IFC))
    return levels, {z["zone_id"]: z for z in zs}, notes


def test_sample_ifc_is_reproducible(tmp_path):
    out = tmp_path / "x.ifc"
    code = ("import sys; sys.path.insert(0, 'tools'); import make_sample_ifc as m; from pathlib import Path; "
            f"m.OUT = Path({str(out)!r}); m.main()")
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True, capture_output=True)
    assert out.read_bytes() == IFC.read_bytes(), "run tools/make_sample_ifc.py"


def test_every_ifcspace_becomes_a_zone(zones):
    _, by_id, _ = zones
    assert len(by_id) == len(SPACES) == len(ifcopenshell.open(str(IFC)).by_type("IfcSpace"))


@pytest.mark.parametrize("st,sp", SPACES, ids=[f"{st['name']}-{sp['name']}" for st, sp in SPACES])
def test_zone_type_and_footprint(zones, st, sp):
    _, by_id, _ = zones
    z = by_id[f"B1-{st['name']}-{sp['name']}"]
    assert z["zone_type"] == sp["expected_type"]
    assert z["level"] == st["name"]
    assert cyclic_equal(z["polygon"], sp["expected_polygon"]), z["polygon"]


def test_only_unknown_names_are_reported(zones):
    _, _, notes = zones
    expected = [sp["name"] for _, sp in SPACES if sp.get("expected_unmapped")]
    assert [n["name"] for n in notes if n["kind"] == "unmapped_type"] == expected == ["211"]
    assert all(n["kind"] == "unmapped_type" for n in notes)


def test_levels_in_metres(zones):
    levels, _, _ = zones
    assert [(lv["level"], lv["elevation_m"]) for lv in levels] == [(s["name"], s["elevation_m"]) for s in TABLE["storeys"]]


def test_footprints_agree_with_ifcopenshell_geometry_kernel(zones):
    """Independent oracle: the geometry kernel's world-coordinate mesh (in metres)."""
    _, by_id, _ = zones
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    f = ifcopenshell.open(str(IFC))
    checked = 0
    for space in f.by_type("IfcSpace"):
        verts = ifcopenshell.geom.create_shape(settings, space).geometry.verts
        xs, ys = verts[0::3], verts[1::3]
        z = next(z for z in by_id.values() if z["ifc_global_id"] == space.GlobalId)
        px, py = [p[0] for p in z["polygon"]], [p[1] for p in z["polygon"]]
        assert (min(xs), min(ys), max(xs), max(ys)) == pytest.approx((min(px), min(py), max(px), max(py)), abs=1e-3)
        checked += 1
    assert checked == len(SPACES)


def test_generated_document_is_up_to_date_and_valid():
    doc, notes = from_ifc(str(IFC), load(META), ref="musterhaus-b.ifc")
    assert json.dumps(doc, ensure_ascii=False, indent=2) + "\n" == GENERATED.read_text("utf-8"), \
        "run: placerule from-ifc examples/ifc/musterhaus-b.ifc --meta ... --ref musterhaus-b.ifc -o ..."
    rep = validate(doc)
    assert rep.ok and rep.codes() == []
    assert not [n for n in notes if n["kind"] == "extra_for_unknown_zone"]


def test_round_trip_check():
    doc = load(GENERATED)
    clean = ifc_check(doc, str(IFC))
    assert clean == {"spaces_without_zone": [], "zones_without_space": [], "zones_without_ifc_link": []}
    removed = doc["zones"].pop(3)
    doc["zones"].append({"zone_id": "B1-EG-HAND", "zone_type": "storage", "level": "EG",
                         "polygon": [[40, 0], [42, 0], [42, 2]]})
    doc["zones"].append({"zone_id": "B1-EG-GHOST", "zone_type": "storage", "level": "EG",
                         "ifc_global_id": "0" * 22, "polygon": [[50, 0], [52, 0], [52, 2]]})
    r = ifc_check(doc, str(IFC))
    assert [s["global_id"] for s in r["spaces_without_zone"]] == [removed["ifc_global_id"]]
    assert r["zones_without_space"] == ["B1-EG-GHOST"]
    assert r["zones_without_ifc_link"] == ["B1-EG-HAND"]


def test_cli_from_ifc_and_check(tmp_path):
    out = tmp_path / "doc.json"
    r = subprocess.run([sys.executable, "-m", "placerule.cli", "from-ifc", str(IFC), "--meta", str(META),
                        "-o", str(out)], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["zones"] == len(SPACES)
    c = subprocess.run([sys.executable, "-m", "placerule.cli", "ifc-check", str(out), str(IFC)],
                       cwd=ROOT, capture_output=True, text=True)
    assert c.returncode == 0


def test_decisions_on_imported_building_and_speed():
    engine = Engine(load(GENERATED))
    at = "2027-03-10T14:03:00+01:00"
    q1 = make_query({"agent": "transport_robot", "zone": "B1-OG2-201", "action": "enter", "at": at})
    q2 = make_query({"agent": "humanoid", "zone": "B1-EG-004", "action": "enter", "at": at})
    q3 = make_query({"agent": "cleaning_robot", "zone": "B1-OG1-103", "action": "enter", "at": at, "task": "AB-CLEAN-BATH-02"})
    assert (engine.ask(q1)["effect"], engine.ask(q1)["requirements"]) == ("require", {"escort": True})
    assert (engine.ask(q2)["effect"], engine.ask(q2)["rule_id"]) == ("deny", "tech-01")
    assert engine.ask(q3)["reason"] == "task_not_allowed"
    start = time.process_time()
    for _ in range(2000):
        engine.ask(q1)
        engine.ask(q2)
    assert (time.process_time() - start) * 1000 / 4000 < 5


@pytest.mark.parametrize("name,expected", [
    ("Patientenzimmer 12", "patient_room"), ("Badezimmer", "bathroom"), ("Teeküche", "kitchen"),
    ("Treppenhaus Nord", "stairs"), ("Haustechnik", "technical_room"), ("Lagerraum", "storage"),
    ("Stationszimmer", "office"), ("Kinderzimmer", "bedroom"), ("Gästezimmer", "room"), ("Foyer", "lobby"),
    ("Pasillo", "corridor"), ("Ascensor 2", "elevator"), ("Raum 4.17", None), ("", None),
])
def test_zone_type_guess(name, expected):
    assert guess_zone_type(name) == expected


def test_unsupported_geometry_and_missing_storey_are_reported(tmp_path):
    f = ifcopenshell.file(schema="IFC4")
    origin = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0)), None, None)
    units = f.createIfcUnitAssignment([f.createIfcSIUnit(None, "LENGTHUNIT", None, "METRE")])
    project = f.createIfcProject("0" * 21 + "P", None, "t", None, None, None, None, None, units)
    storey = f.createIfcBuildingStorey("0" * 21 + "S", None, "EG", None, None, f.createIfcLocalPlacement(None, origin),
                                       None, None, "ELEMENT", 0.0)
    f.createIfcRelAggregates("0" * 21 + "R", None, None, None, project, [storey])
    no_geom = f.createIfcSpace("0" * 21 + "A", None, "A1", None, None, f.createIfcLocalPlacement(None, origin),
                               None, "Flur", "ELEMENT", "INTERNAL", None)
    f.createIfcRelAggregates("0" * 21 + "Q", None, None, None, storey, [no_geom])
    f.createIfcSpace("0" * 21 + "B", None, "B1", None, None, None, None, "Lager", "ELEMENT", "INTERNAL", None)
    path = tmp_path / "t.ifc"
    f.write(str(path))
    _, zs, notes = read_zones(str(path))
    assert zs == []
    assert sorted((n["kind"], n["name"]) for n in notes) == [("no_storey", "B1"), ("unsupported_geometry", "A1")]
