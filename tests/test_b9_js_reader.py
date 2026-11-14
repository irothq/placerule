# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B9: an independent reader in JavaScript (js/placerule-reader.js, written from SPEC 4.1, 5, 6)
must reach the hand-written expectations of the decision table and the same hashes as Python."""

import json
import shutil
import subprocess

import pytest
from conftest import ROOT, VALID, load

from placerule.canon import doc_hash

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is needed for the JavaScript reader")
TABLE = load(ROOT / "examples" / "decisions.json")


def run_js(payload):
    r = subprocess.run([NODE, str(ROOT / "js" / "cli.js")], input=json.dumps(payload), capture_output=True,
                       text=True, check=True)
    return json.loads(r.stdout)


def all_documents():
    docs = {p.name: load(p) for p in sorted(VALID.glob("*.json"))}
    docs["musterhaus-b.placerule.json"] = load(ROOT / "examples" / "ifc" / "musterhaus-b.placerule.json")
    return docs


def test_same_hash_in_both_languages():
    docs = all_documents()
    out = run_js({"docs": docs, "queries": []})
    assert out["hashes"] == {name: doc_hash(doc) for name, doc in docs.items()}
    assert len(out["hashes"]) == 14


def test_jcs_key_order_rfc8785():
    obj = {"€": 1, "\r": 2, "דּ": 3, "1": 4, "\U0001f600": 5, "\u0080": 6, "ö": 7}
    code = ("const R=require(process.argv[1]);const o=JSON.parse(require('fs').readFileSync(0,'utf8'));"
            "process.stdout.write(R.canonical(o))")
    r = subprocess.run([NODE, "-e", code, str(ROOT / "js" / "placerule-reader.js")], input=json.dumps(obj),
                       capture_output=True, text=True, check=True)
    assert list(json.loads(r.stdout)) == ["\r", "1", "\u0080", "ö", "€", "\U0001f600", "דּ"]


def test_javascript_reader_passes_the_whole_decision_table():
    docs = {name: load(VALID / name) for name in TABLE["default_at"]}
    queries = []
    for case in TABLE["cases"]:
        q = dict(case["q"])
        q.setdefault("at", TABLE["default_at"][case["doc"]])
        queries.append({"doc": case["doc"], "q": q})
    answers = run_js({"docs": docs, "queries": queries})["answers"]
    wrong = []
    for case, got in zip(TABLE["cases"], answers):
        exp = case["expect"]
        want = (exp["effect"], exp["rule_id"], exp["reason"], exp.get("source", "placerule"), exp.get("requirements"))
        have = (got["effect"], got["rule_id"], got["reason"], got["source"], got.get("requirements"))
        if want != have:
            wrong.append((case["id"], want, have))
    assert wrong == [], wrong
    assert len(answers) == len(TABLE["cases"]) == 111


def test_javascript_reader_fallbacks():
    hotel = load(VALID / "pro-hotel-rhein.json")
    q_video = {"agent": "cleaning_robot", "zone": "H1-EG-LOBBY", "action": "record_video", "at": "2027-03-10T14:03:00+01:00"}
    q_enter = dict(q_video, action="enter")
    out = run_js({"docs": {"hotel": hotel, "none": None}, "queries": [
        {"doc": "hotel", "q": q_video, "expected_hash": doc_hash(hotel)},
        {"doc": "hotel", "q": q_video, "expected_hash": "sha256:" + "0" * 64},
        {"doc": "none", "q": q_video},
        {"doc": "none", "q": q_enter},
    ]})["answers"]
    assert [(a["effect"], a["reason"]) for a in out] == [
        ("allow", "rule"), ("deny", "no_valid_placerule"), ("deny", "no_valid_placerule"),
        ("unregulated", "no_valid_placerule")]
