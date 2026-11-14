# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B6: Light demo (sentences -> Placerule) and the decision corpus for Prüfstand."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ROOT, load

from placerule.corpus import antwort
from placerule.validate import validate

NODE = shutil.which("node")
EXAMPLES = load(ROOT / "demo" / "examples.json")
ROOMS_DE = EXAMPLES["sets"][0]["rooms"]
ROOMS_ES = EXAMPLES["sets"][2]["rooms"]


def node(mode, payload):
    r = subprocess.run([NODE, str(ROOT / "demo" / "nl_cli.js"), mode], input=json.dumps(payload),
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def with_ids(rooms):
    from placerule.ifc import _clean  # noqa: PLC2701 - same id rule as the demo: folded, ascii
    return [{"name": r["name"], "zone_id": _clean(r["name"], 64).lower()} for r in rooms]


pytestmark = pytest.mark.skipif(NODE is None, reason="node is needed for the demo parser")

CASES = [(s["language"], s["rooms"], c) for s in EXAMPLES["sets"] for c in s["cases"]]


def test_ten_example_sentences():
    assert len(CASES) == 10


@pytest.mark.parametrize("lang,rooms,case", CASES, ids=[c["sentence"][:40] for _, _, c in CASES])
def test_sentence_gives_the_hand_written_rule(lang, rooms, case):
    got = node("sentence", {"sentence": case["sentence"], "rooms": with_ids(rooms)})
    assert got == {"rule": case["rule"]}


@pytest.mark.parametrize("item", EXAMPLES["not_rules"], ids=[x["sentence"][:40] for x in EXAMPLES["not_rules"]])
def test_sentences_that_are_not_rules_are_reported(item):
    got = node("sentence", {"sentence": item["sentence"], "rooms": with_ids(ROOMS_DE)})
    assert got == {"unparsed": item["sentence"], "reason": item["reason"]}


@pytest.mark.parametrize("item", EXAMPLES["more"], ids=[x["sentence"][:40] for x in EXAMPLES["more"]])
def test_more_sentences(item):
    rooms = ROOMS_ES if "salón" in item["sentence"] else ROOMS_DE
    got = node("sentence", {"sentence": item["sentence"], "rooms": with_ids(rooms)})
    if "rule" in item:
        assert got == {"rule": item["rule"]}
    else:
        assert got["reason"] == item["unparsed_reason"]


@pytest.mark.parametrize("s", EXAMPLES["sets"], ids=[s["language"] for s in EXAMPLES["sets"]])
def test_whole_document_from_the_demo_is_valid(s):
    out = node("document", {
        "place_name": f"Demo {s['language']}", "contact": "demo@example.org", "language": s["language"],
        "timezone": "Europe/Berlin", "valid_from": "2027-01-01T00:00:00+01:00",
        "rooms": [{"name": r["name"], "polygon": r["polygon"]} for r in s["rooms"]],
        "sentences": [c["sentence"] for c in s["cases"]] + ["", "   "],
    })
    doc = out["doc"]
    rep = validate(doc)
    assert rep.ok, [i.as_dict() for i in rep.errors]
    assert out["unparsed"] == [] and out["too_many_rules"] is False
    assert [z["zone_type"] for z in doc["zones"]] == [r["expected_type"] for r in s["rooms"]]
    assert [r["rule_id"] for r in doc["rules"]] == [str(i + 1) for i in range(len(s["cases"]))]
    assert doc["rules"][0]["label"] == {s["language"]: s["cases"][0]["sentence"]}


def test_demo_page_is_built_from_its_sources():
    sys.path.insert(0, str(ROOT / "tools"))
    import build_demo
    html = (ROOT / "demo" / "index.html").read_text("utf-8")
    assert html == build_demo.render(), "run tools/build_demo.py"
    assert "Ein Produkt von irot" in html and "© 2026 irot" in html
    assert "http://" not in html and "https://cdn" not in html  # no external resources


def test_demo_page_script_runs(tmp_path):
    """The inlined scripts parse; the page logic needs a browser (checked by hand in desktop, mobile and dark mode)."""
    html = (ROOT / "demo" / "index.html").read_text("utf-8")
    scripts = html.split("<script>")[1:]
    code = "\n".join(s.split("</script>")[0] for s in scripts[:2])
    probe = tmp_path / "probe.js"
    probe.write_text(code + "\nconsole.log(JSON.stringify(PlaceruleNL.guessZoneType('Kinderzimmer', ZONE_KEYWORDS)));")
    r = subprocess.run([NODE, str(probe)], capture_output=True, text=True, check=True)
    assert r.stdout.strip() == '"bedroom"'


# --- corpus ---------------------------------------------------------------------------------

CORPUS = ROOT / "corpus" / "placerule"


def test_corpus_is_up_to_date():
    sys.path.insert(0, str(ROOT / "tools"))
    import build_corpus
    files = build_corpus.build()
    on_disk = {p for p in CORPUS.parent.rglob("*") if p.is_file()}
    assert on_disk == set(files), "run tools/build_corpus.py"
    for path, data in files.items():
        assert path.read_bytes() == data, f"stale {path.name}: run tools/build_corpus.py"


def exakt(expected, got):
    return expected == got and type(expected) is type(got)


def test_reference_implementation_passes_every_corpus_case():
    cases = sorted((CORPUS / "faelle").glob("*.json"))
    table = load(ROOT / "examples" / "decisions.json")["cases"]
    assert len(cases) == len(table)
    for path in cases:
        fall = load(path)
        datei = fall["dateien"][0]
        fixture = CORPUS / "fixtures" / datei["pfad"]
        assert hashlib.sha256(fixture.read_bytes()).hexdigest() == datei["sha256"]
        got = antwort({"eingabe": fall["eingabe"], "dateien": {"placerule": {"sha256": datei["sha256"],
                                                                            "pfad": str(fixture)}}})
        for field, rule in fall["erwartet"].items():
            assert exakt(rule["exakt"], got.get(field)), (fall["id"], field, got)


PRUEFSTAND = ROOT.parent / "01-pruefstand"
PRUEFSTAND_PY = PRUEFSTAND / ".venv" / "bin" / "python"


@pytest.mark.skipif(not (PRUEFSTAND / ".git").exists() or not PRUEFSTAND_PY.exists(),
                    reason="Prüfstand checkout (01-pruefstand) not next to this repo")
@pytest.mark.parametrize("corpus,target,day", [
    ("placerule", "placerule.corpus:antwort", "2026-11-06"),
    ("placerule-validierung", "placerule.corpus:validierung", "2026-11-12"),
])
def test_pruefstand_runner_accepts_corpus_and_reference(tmp_path, corpus, target, day):
    """Independent check with the Prüfstand runner, from an archive of its last commit (its
    folder is only read; no byte-code written there)."""
    path = CORPUS.parent / corpus
    copy = tmp_path / "pruefstand"
    copy.mkdir()
    archive = subprocess.run(["git", "-C", str(PRUEFSTAND), "archive", "HEAD"], capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(copy)], input=archive.stdout, check=True)
    env = {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": f"{copy / 'src'}:{ROOT}", "PATH": "/usr/bin:/bin"}
    v = subprocess.run([str(PRUEFSTAND_PY), "-m", "pruefstand", "validiere", str(path)], env=env,
                       capture_output=True, text=True)
    assert v.returncode == 0, v.stdout + v.stderr
    bericht = tmp_path / "bericht.json"
    r = subprocess.run([str(PRUEFSTAND_PY), "-m", "pruefstand", "pruefe", str(path), "--adapter", "lokal",
                        "--ziel", target, "--mindeststatus", "entwurf", "--stichtag", day,
                        "--bericht", str(bericht), "--still"], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    report = json.loads(bericht.read_text())
    n = len(list((path / "faelle").glob("*.json")))
    assert report["ergebnis"] == "konform"
    assert report["zusammenfassung"]["gezaehlt"] == report["zusammenfassung"]["bestanden"] == n


def test_corpus_detects_a_wrong_implementation():
    """A reader that ignores absolute rules must fail cases (the corpus is not a rubber stamp)."""
    from placerule import corpus as corpus_mod
    from placerule.decide import Engine

    class NoAbsolute(Engine):
        def ask(self, q):
            out = super().ask(q)
            if out.get("reason") == "absolute_rule":
                out = dict(out, effect="allow", reason="rule")
            return out

    failures = 0
    for path in sorted((CORPUS / "faelle").glob("*.json")):
        fall = load(path)
        doc = load(CORPUS / "fixtures" / fall["dateien"][0]["pfad"])
        from placerule.decide import make_query
        got = NoAbsolute(doc).ask(make_query(fall["eingabe"]["anfrage"]))
        if any(not exakt(rule["exakt"], got.get(field)) for field, rule in fall["erwartet"].items()
               if field in corpus_mod.ANSWER_FIELDS):
            failures += 1
    assert failures >= 20
