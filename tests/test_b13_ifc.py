# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B13, IFC part: needs ifcopenshell (pip install 'placerule[ifc]'); skipped as a whole without it."""

import re
import types

import pytest
from conftest import ROOT, load

from placerule.cli import main
from placerule.validate import validate

ifcopenshell = pytest.importorskip("ifcopenshell", reason="ifcopenshell is needed (pip install 'placerule[ifc]')")
from placerule import ifc  # noqa: E402

IFC = ROOT / "examples" / "ifc" / "musterhaus-b.ifc"
META = ROOT / "examples" / "ifc" / "musterhaus-b.meta.json"


def test_two_spaces_with_the_same_name_get_distinct_zone_ids(tmp_path):
    """Real models repeat names ('WC', 'Buero'); the importer produced HR101 documents."""
    text = IFC.read_text("utf-8")
    text = re.sub(r"(#51=IFCSPACE\('[^']*',\$,)'002'", r"\1'001'", text, count=1)
    assert text != IFC.read_text("utf-8")
    path = tmp_path / "dup.ifc"
    path.write_text(text, "utf-8")
    _levels, zones, notes = ifc.read_zones(str(path), "B1")
    ids = [z["zone_id"] for z in zones]
    assert len(ids) == len(set(ids))
    assert any(n["kind"] == "duplicate_zone_id" for n in notes)
    doc, _ = ifc.from_ifc(str(path), load(META))
    assert "HR101" not in validate(doc).codes()


def test_labels_carry_the_language_of_the_document():
    meta = load(META)
    meta["language"] = "en"
    doc, _ = ifc.from_ifc(str(IFC), meta)
    labels = [z["label"] for z in doc["zones"] if "label" in z] + [lv["label"] for lv in doc["map"]["levels"]]
    assert labels and all(set(label) == {"en"} for label in labels)


def test_degenerate_ref_direction_does_not_divide_by_zero():
    placement = types.SimpleNamespace(Location=types.SimpleNamespace(Coordinates=(1.0, 2.0)),
                                      RefDirection=types.SimpleNamespace(DirectionRatios=(0.0, 0.0)))
    m = ifc._axis2d(placement)
    assert m[0, 2] == 1.0 and m[1, 2] == 2.0 and m[0, 0] == 1.0


def test_from_ifc_names_the_missing_meta_fields():
    with pytest.raises(ValueError, match="id.*revision|revision.*id"):
        ifc.from_ifc(str(IFC), {"language": "de"})


def test_cli_from_ifc_on_a_file_that_is_not_ifc_is_a_clean_error(tmp_path, capsys):
    bad = tmp_path / "x.ifc"
    bad.write_text("this is not a model", "utf-8")
    code = main(["from-ifc", str(bad), "--meta", str(META), "-o", str(tmp_path / "o.json")])
    assert code == 2 and "placerule: " in capsys.readouterr().err
