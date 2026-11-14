# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B8: corpus placerule-validierung (does an implementation validate like SPEC 7?)."""

import json

from conftest import ROOT, load

from placerule.corpus import validierung
from placerule.validate import MESSAGES

CORPUS = ROOT / "corpus" / "placerule-validierung"
CASES = sorted((CORPUS / "faelle").glob("*.json"))


def _ask(fall, adapter=validierung):
    fixture = CORPUS / "fixtures" / fall["dateien"][0]["pfad"]
    return adapter({"eingabe": fall["eingabe"], "dateien": {"placerule": {"pfad": str(fixture),
                                                                           "sha256": fall["dateien"][0]["sha256"]}}})


def _passes(fall, got):
    exp = fall["erwartet"]
    return (got["valid"] is exp["valid"]["exakt"] and sorted(got["fehlercodes"]) == sorted(exp["fehlercodes"]["menge"])
            and sorted(got["warncodes"]) == sorted(exp["warncodes"]["menge"]))


def test_corpus_covers_every_error_code_that_json_can_carry():
    codes = {c for p in CASES for c in load(p)["erwartet"]["fehlercodes"]["menge"]}
    expected = {c for c in MESSAGES if c.startswith("HR")} - {"HR002"}  # NaN is not JSON
    assert codes == expected
    valid = [p for p in CASES if load(p)["erwartet"]["valid"]["exakt"]]
    assert len(valid) == 13 and len(CASES) == 13 + len(load(ROOT / "examples" / "invalid" / "manifest.json")["cases"])


def test_reference_passes_every_validation_case():
    for path in CASES:
        fall = load(path)
        assert _passes(fall, _ask(fall)), (fall["id"], fall["titel"], _ask(fall))


def test_corpus_fails_a_lax_validator():
    """A validator that only checks the schema must fail many cases."""
    from placerule.validate import _schema_validator

    def schema_only(anfrage):
        doc = json.loads(open(anfrage["dateien"]["placerule"]["pfad"], encoding="utf-8").read())
        errors = ["HR001"] if any(True for _ in _schema_validator().iter_errors(doc)) else []
        return {"valid": not errors, "fehlercodes": errors, "warncodes": []}

    failed = sum(not _passes(load(p), _ask(load(p), schema_only)) for p in CASES)
    assert failed >= 25
