# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Write corpus/placerule (Prüfstand schema v1) from examples/decisions.json.

The expectations are copied from the hand-written decision table, never produced by the
engine. Status 'entwurf': written by one session, no second review yet.
"""

import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "examples" / "decisions.json"
OUT = ROOT / "corpus" / "placerule"
WRITTEN_ON = "2026-11-06"

PROFILE = {
    "schema": "pruefstand/korpus/v1",
    "id": "placerule",
    "version": "2026.11",
    "titel": "Placerule 0.1: decisions of a reader (Entscheidungstabelle)",
    "beschreibung": "Does an implementation decide like SPEC 4.1 and 5 of Placerule 0.1? Each case: one Placerule "
                    "document (fixture) and one query; expected effect, deciding rule and reason.",
    "sprache": "en",
    "lizenz": "CC-BY-4.0",
    "herausgeber": "irot Placerule",
    "kriterium": {"art": "alle"},
    "eingabe_schema": {
        "type": "object", "required": ["anfrage"], "additionalProperties": False,
        "properties": {"anfrage": {
            "type": "object", "required": ["agent", "zone", "action", "at"], "additionalProperties": False,
            "properties": {k: {} for k in ("agent", "zone", "action", "at", "presence", "mode", "task",
                                            "manufacturer", "model")}}},
    },
    "ausgabe_schema": {
        "type": "object", "required": ["effect", "rule_id", "reason"],
        "properties": {"effect": {"enum": ["allow", "deny", "require", "unregulated"]},
                       "rule_id": {"type": ["string", "null"]}, "reason": {"type": "string"},
                       "requirements": {"type": "object"}, "source": {"enum": ["placerule", "fallback"]}},
    },
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build() -> dict[Path, bytes]:
    table = json.loads(TABLE.read_text("utf-8"))
    files: dict[Path, bytes] = {OUT / "korpus.yaml": (json.dumps(PROFILE, ensure_ascii=False, indent=2) + "\n").encode()}
    for name in sorted(table["default_at"]):
        files[OUT / "fixtures" / name] = (ROOT / "examples" / "valid" / name).read_bytes()
    for n, case in enumerate(table["cases"], start=1):
        q = dict(case["q"])
        q.setdefault("at", table["default_at"][case["doc"]])
        exp = case["expect"]
        erwartet = {"effect": {"exakt": exp["effect"]}, "rule_id": {"exakt": exp["rule_id"]},
                    "reason": {"exakt": exp["reason"]}, "source": {"exakt": exp.get("source", "placerule")}}
        if "requirements" in exp:
            erwartet["requirements"] = {"exakt": exp["requirements"]}
        doc_bytes = files[OUT / "fixtures" / case["doc"]]
        fall = {
            "schema": "pruefstand/fall/v1",
            "id": f"placerule/2026/{n:04d}",
            "art": "entscheidung",
            "titel": f"{case['id']}: {q['agent']} {q['action']} {q['zone']} ({case['doc'].removesuffix('.json')})",
            "beschreibung": f"Decision table case {case['id']} of Placerule 0.1 (examples/decisions.json).",
            "eingabe": {"anfrage": q},
            "dateien": [{"name": "placerule", "pfad": case["doc"], "sha256": hashlib.sha256(doc_bytes).hexdigest()}],
            "erwartet": erwartet,
            "rechtsgrundlage": [{"fundstelle": "Placerule 0.1, SPEC.md section 4.1 and 5", "abgerufen": WRITTEN_ON}],
            "gueltig_ab": WRITTEN_ON,
            "status": "entwurf",
            "herkunft": {"erzeugt": "hand", "quelle": f"examples/decisions.json#{case['id']}",
                         "erzeugt_am": WRITTEN_ON},
            "tags": ["placerule", case["doc"].removesuffix(".json"), exp["reason"]],
        }
        files[OUT / "faelle" / f"{n:04d}.json"] = (json.dumps(fall, ensure_ascii=False, indent=2) + "\n").encode()
    files.update(build_validation())
    return files


# --- second corpus: does an implementation validate like SPEC 7? --------------------------

OUT_V = ROOT / "corpus" / "placerule-validierung"
WRITTEN_ON_V = "2026-11-12"
PROFILE_V = {
    "schema": "pruefstand/korpus/v1",
    "id": "placerule-validierung",
    "version": "2026.11",
    "titel": "Placerule 0.1: validation (valid or not, with which codes)",
    "beschreibung": "Each case: one document (fixture). Expected: valid yes/no, the set of error codes and the set of "
                    "warning codes of SPEC 7. Invalid documents come from examples/invalid/manifest.json, one per rule.",
    "sprache": "en",
    "lizenz": "CC-BY-4.0",
    "herausgeber": "irot Placerule",
    "kriterium": {"art": "alle"},
    "eingabe_schema": {"type": "object", "required": ["aufgabe"], "additionalProperties": False,
                       "properties": {"aufgabe": {"const": "validate"}}},
    "ausgabe_schema": {"type": "object", "required": ["valid", "fehlercodes", "warncodes"],
                       "properties": {"valid": {"type": "boolean"},
                                      "fehlercodes": {"type": "array", "items": {"type": "string"}},
                                      "warncodes": {"type": "array", "items": {"type": "string"}}}},
}


def build_validation() -> dict[Path, bytes]:
    manifest = json.loads((ROOT / "examples" / "invalid" / "manifest.json").read_text("utf-8"))
    warnings = json.loads((ROOT / "examples" / "expected-warnings.json").read_text("utf-8"))["warnings"]
    cases = []  # (fixture name, source path, expected codes, origin)
    for path in sorted((ROOT / "examples" / "valid").glob("*.json")):
        cases.append((path.name, path, warnings.get(path.name, []), "examples/valid/" + path.name))
    for case in manifest["cases"]:
        name = case["name"] + ".json"
        cases.append((name, ROOT / "examples" / "invalid" / name, case["expect"], "examples/invalid/manifest.json#" + case["name"]))
    files: dict[Path, bytes] = {OUT_V / "korpus.yaml": (json.dumps(PROFILE_V, ensure_ascii=False, indent=2) + "\n").encode()}
    for n, (name, src, codes, origin) in enumerate(cases, start=1):
        data = src.read_bytes()
        files[OUT_V / "fixtures" / name] = data
        errors = sorted(c for c in set(codes) if c.startswith("HR"))
        warns = sorted(c for c in set(codes) if c.startswith("W"))
        fall = {
            "schema": "pruefstand/fall/v1",
            "id": f"placerule-validierung/2026/{n:04d}",
            "art": "entscheidung",
            "titel": f"{name.removesuffix('.json')}: " + ("valid" if not errors else "invalid " + " ".join(errors)),
            "beschreibung": "Validate the fixture document with SPEC 7 of Placerule 0.1.",
            "eingabe": {"aufgabe": "validate"},
            "dateien": [{"name": "placerule", "pfad": name, "sha256": hashlib.sha256(data).hexdigest()}],
            "erwartet": {"valid": {"exakt": not errors}, "fehlercodes": {"menge": errors}, "warncodes": {"menge": warns}},
            "rechtsgrundlage": [{"fundstelle": "Placerule 0.1, SPEC.md section 7", "abgerufen": WRITTEN_ON_V}],
            "gueltig_ab": WRITTEN_ON_V,
            "status": "entwurf",
            "herkunft": {"erzeugt": "hand", "quelle": origin, "erzeugt_am": WRITTEN_ON_V},
            "tags": ["placerule", "validierung", *(errors or ["valid"])],
        }
        files[OUT_V / "faelle" / f"{n:04d}.json"] = (json.dumps(fall, ensure_ascii=False, indent=2) + "\n").encode()
    return files


if __name__ == "__main__":
    files = build()
    for out in (OUT, OUT_V):
        if out.exists():
            shutil.rmtree(out)
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    print(f"{len(files)} files written to corpus/")
    sys.exit(0)
