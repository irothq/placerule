# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B15, JavaScript side of the door page (run in Node): the logic is checked against the Python engine,
the page is mounted on a minimal DOM for every example document in every language."""

import json
import shutil
import subprocess

import pytest
from conftest import ROOT, VALID, load

from placerule import vocab
from placerule.canon import doc_hash
from placerule.decide import Engine, make_query

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is needed for the door page logic")

ASSETS = ROOT / "placerule" / "doorassets"
PRELUDE = f"""
const fs = require("fs");
global.PlaceruleReader = require({json.dumps(str(ASSETS / "placerule-reader.js"))});
const D = require({json.dumps(str(ASSETS / "door.js"))});
const {{ FakeDocument }} = require({json.dumps(str(ROOT / "tests" / "fakedom.js"))});
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const out = (v) => process.stdout.write(JSON.stringify(v));
"""
HOTEL = load(VALID / "pro-hotel-rhein.json")


def node(body: str, payload=None):
    r = subprocess.run([NODE, "-e", PRELUDE + body], input=json.dumps(payload), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# --- sha-256 and the hash ----------------------------------------------------------------------

def test_sha256_matches_node_crypto_around_every_block_boundary():
    strings = ["", "a", "abc", "é", "ä" * 31, "x" * 54, "x" * 55, "x" * 56, "x" * 63, "x" * 64, "x" * 65, "x" * 119, "x" * 120,
               "€" * 100, "\U0001f600" * 40, json.dumps(HOTEL)]
    got = node('out(input.map((s) => D.sha256hex(s)));', strings)
    import hashlib
    assert got == [hashlib.sha256(s.encode("utf-8")).hexdigest() for s in strings]


def test_the_hash_the_page_computes_is_the_hash_of_the_specification():
    docs = {p.name: load(p) for p in sorted(VALID.glob("*.json"))}
    got = node("out(Object.fromEntries(Object.entries(input).map(([k, d]) => [k, D.integrity(d, null).hash])));", docs)
    assert got == {name: doc_hash(doc) for name, doc in docs.items()}


def test_integrity_statuses_and_label_fragment():
    h = doc_hash(HOTEL)
    got = node("""out({
      none: D.integrity(input.doc, null).status,
      match: D.integrity(input.doc, input.h).status,
      mismatch: D.integrity(input.doc, "sha256:" + "0".repeat(64)).status,
      frag: [D.parseFragment("#hr-hash=" + input.h), D.parseFragment("hr-hash=" + input.h), D.parseFragment("#hr-hash=sha256:xyz"),
             D.parseFragment("#other=1"), D.parseFragment(""), D.parseFragment(null)],
    });""", {"doc": HOTEL, "h": h})
    assert got["none"] == "none" and got["match"] == "match" and got["mismatch"] == "mismatch"
    assert got["frag"] == [h, h, None, None, None, None]


def test_validity_window():
    got = node("""out(["2026-12-31T23:59:59+01:00", "2027-01-01T00:00:00+01:00", "2027-12-31T23:59:59+01:00", "2028-01-01T00:00:00+01:00"]
      .map((t) => D.validity(input, new Date(t))));""", HOTEL)
    assert got == ["not_yet", "valid", "valid", "expired"]


# --- the matrix is the engine's answer ------------------------------------------------------------------

COMBOS = [(agent, at, presence, mode)
          for agent in vocab.AGENT_CLASSES
          for at in ("2027-03-10T14:00:00+01:00", "2027-03-10T23:30:00+01:00", "2027-07-02T06:00:00+02:00")
          for presence in (None, [], ["guests"], ["children"])
          for mode in (None, "night", "emergency")]


def test_matrix_gives_the_same_answers_as_the_python_engine():
    payload = {"doc": HOTEL, "combos": COMBOS}
    got = node("""
      const reader = PlaceruleReader.reader(input.doc, { sha256hex: D.sha256hex, expectedHash: null });
      out(input.combos.map(([agent, at, presence, mode]) => {
        const q = { agent, at }; if (presence !== null) q.presence = presence; if (mode !== null) q.mode = mode;
        return D.matrix(input.doc, reader, q, "en", null).map((r) => r.cells.map((c) => c.answer.effect));
      }));""", payload)
    engine = Engine(HOTEL)
    actions = ["enter", "traverse", "stop", "manipulate", "record_video", "record_audio", "speak", "charge", "use_lift", "open_door"]
    for (agent, at, presence, mode), matrix in zip(COMBOS, got):
        expected = []
        for zone in HOTEL["zones"]:
            row = []
            for action in actions:
                q = {"agent": agent, "zone": zone["zone_id"], "action": action, "at": at}
                if presence is not None:
                    q["presence"] = presence
                if mode is not None:
                    q["mode"] = mode
                row.append(engine.ask(make_query(q))["effect"])
            expected.append(row)
        assert matrix == expected, (agent, at, presence, mode)


def test_matrix_requirements_are_spelled_out():
    got = node("""
      const reader = PlaceruleReader.reader(input, { sha256hex: D.sha256hex, expectedHash: null });
      const rows = D.matrix(input, reader, { agent: "transport_robot", at: "2027-03-10T14:00:00+01:00", presence: [] }, "de", "EG");
      const kitchen = rows.find((r) => r.zone.zone_id === "H1-EG-KUECHE");
      out({ kind: kitchen.cells[0].kind, req: kitchen.cells[0].requirements, name: kitchen.name, type: kitchen.type });""", HOTEL)
    assert got["kind"] == "conditions" and got["req"] == ["sich ankündigen", "höchstens 0.5 m/s"]
    assert got["name"] == "Kueche" and got["type"] == "Küche"


# --- time in the place --------------------------------------------------------------------------------------

def test_place_time_is_converted_with_daylight_saving():
    cases = [("2027-03-10", "23:30", "Europe/Berlin"), ("2027-07-01", "12:00", "Europe/Berlin"), ("2027-03-28", "03:30", "Europe/Berlin"),
             ("2027-03-27", "23:59", "Europe/Berlin"), ("2027-01-15", "09:00", "America/New_York"), ("2027-07-15", "09:00", "America/New_York"),
             ("2027-01-01", "00:00", "Asia/Tokyo")]
    got = node("out(input.map(([d, t, z]) => D.placeInstant(d, t, z).toISOString()));", cases)
    assert got == ["2027-03-10T22:30:00.000Z", "2027-07-01T10:00:00.000Z", "2027-03-28T01:30:00.000Z", "2027-03-27T22:59:00.000Z",
                   "2027-01-15T14:00:00.000Z", "2027-07-15T13:00:00.000Z", "2026-12-31T15:00:00.000Z"]


def test_place_now_reads_the_wall_clock_of_the_place():
    got = node("""out([D.placeNow(new Date("2027-03-10T22:30:00Z"), "Europe/Berlin"), D.placeNow(new Date("2027-07-01T22:30:00Z"), "Europe/Berlin"),
      D.placeNow(new Date("2027-03-10T22:30:00Z"), "Asia/Tokyo")]);""", None)
    assert got == [{"date": "2027-03-10", "time": "23:30"}, {"date": "2027-07-02", "time": "00:30"}, {"date": "2027-03-11", "time": "07:30"}]


# --- texts ---------------------------------------------------------------------------------------------------------

def test_every_word_of_the_vocabulary_is_translated_in_every_language():
    got = node("out({ langs: D.LANGS, words: D.WORDS, texts: D.T });", None)
    expected = {"agent": set(vocab.AGENT_CLASSES) | {"*"}, "action": set(vocab.ACTIONS), "zone": set(vocab.ZONE_TYPES),
                "presence": set(vocab.PRESENCE), "mode": set(vocab.MODES), "day": set(vocab.DAYS)}
    assert got["langs"] == ["en", "de", "es", "fr"]
    for lang in got["langs"]:
        for kind, keys in expected.items():
            table = got["words"][lang][kind]
            assert set(table) == keys, (lang, kind)
            assert all(isinstance(v, str) and v.strip() for v in table.values()), (lang, kind)
        assert set(got["texts"][lang]) == set(got["texts"]["en"]), lang
        assert set(got["texts"][lang]["reasons"]) == set(got["texts"]["en"]["reasons"]), lang
        for key, value in got["texts"]["en"].items():
            if isinstance(value, str):
                import re
                assert sorted(re.findall(r"\{\w+\}", value)) == sorted(re.findall(r"\{\w+\}", got["texts"][lang][key])), (lang, key)
                assert got["texts"][lang][key].strip(), (lang, key)
    assert {r for r in got["texts"]["en"]["reasons"]} >= {"rule", "default", "absolute_rule", "enter_denied", "no_valid_placerule",
                                                           "outside_validity"}


def test_rules_are_described_without_leaking_vocabulary_keys():
    got = node("""
      const bad = [];
      const keys = new Set([].concat(Object.keys(D.WORDS.en.agent), Object.keys(D.WORDS.en.action), Object.keys(D.WORDS.en.zone)));
      for (const doc of input) for (const l of D.LANGS) for (const row of D.describeRules(doc, l))
        for (const v of [row.who, row.what, row.where, row.effect, row.when])
          if ([...keys].some((k) => k.includes("_") && v.includes(k))) bad.push([doc.id, l, v]);
      out(bad);""", [load(p) for p in sorted(VALID.glob("*.json"))])
    assert got == []


def test_the_night_rule_of_the_kitchen_in_words():
    got = node("""out(Object.fromEntries(D.LANGS.map((l) => [l, D.describeRules(input, l).find((r) => r.id === "r07")])));""", HOTEL)
    assert got["en"]["who"] == "Transport robots" and got["en"]["what"] == "Enter" and got["en"]["effect"] == "Not allowed"
    assert got["en"]["when"] == "22:00–06:00" and got["de"]["when"] == "22:00–06:00 Uhr"
    assert got["es"]["when"] == "de 22:00 a 06:00" and got["fr"]["when"] == "de 22:00 à 06:00"
    assert got["de"]["effect"] == "Nicht erlaubt" and got["fr"]["effect"] == "Interdit"
    absolute = node("""out(D.describeRules(input, "en").find((r) => r.id === "r05"));""", HOTEL)
    assert absolute["effect"] == "Not allowed — never, without exception" and absolute["where"] == "Technikraum"


def test_a_rule_with_a_filter_and_a_condition_is_described_completely():
    got = node("""out(D.describeRules(input, "en").find((r) => r.id === "r11"));""", HOTEL)
    assert got["who"] == "Delivery robots (maker Example Robotics, model D2)" and got["where"] == "Rezeption"
    got = node("""out(D.describeRules(input, "en").find((r) => r.id === "r01"));""", HOTEL)
    assert got["where"] == "every room" and got["when"] == "while guests present" and got["who"] == "All machines"


# --- the plan --------------------------------------------------------------------------------------------------------

def test_plan_model_flips_the_y_axis_and_fits_the_box():
    got = node("out(D.mapModel(input, 'EG'));", HOTEL)
    box = got["viewBox"]
    assert box[0] == 0 and box[1] == 0 and box[2] > 26 and box[3] > 20
    zones = {z["id"]: z for z in got["zones"]}
    assert zones["H1-EG-LOBBY"]["cy"] > zones["H1-EG-KUECHE"]["cy"]  # lobby is at y 0..10, kitchen at 10..20: north is up
    assert len(zones) == 6 and all(z["points"].count(",") == 4 for z in got["zones"])
    for z in got["zones"]:
        for pair in z["points"].split():
            x, y = map(float, pair.split(","))
            assert 0 <= x <= box[2] and 0 <= y <= box[3]


def test_plan_model_for_a_public_space_uses_degrees_and_keeps_the_proportions():
    doc = load(VALID / "city-musterstadt-innenstadt.json")
    got = node("out(D.mapModel(input, null));", doc)
    assert got["unit"] == "deg" and got["viewBox"][2] > 0 and got["viewBox"][3] > 0
    assert all("NaN" not in z["points"] for z in got["zones"])


# --- the page on a minimal DOM ------------------------------------------------------------------------------------------

MOUNT = """
const document = new FakeDocument(); global.document = document;
const results = {};
for (const [name, doc] of Object.entries(input.docs)) for (const lang of D.LANGS) {
  const root = document.createElement("main");
  const page = D.mount(root, doc, { lang, fragment: "#hr-hash=" + D.integrity(doc, null).hash, now: new Date("2027-03-10T22:30:00Z"), checkFile: false });
  const all = root.all(() => true);
  const first = root.all((e) => e.tagName === "button" && (e.attrs.class || "").startsWith("cell"))[0];
  let detail = null;
  if (first) { first.fire("click"); detail = root.all((e) => e.attrs.class === "detail").length; }
  const after = root.textContent;
  const langButton = root.all((e) => e.tagName === "button" && e.attrs.class === "lang")[1];
  langButton.fire("click");
  results[name + "/" + lang] = { text: after, elements: all.length, detail, hasNull: after.includes("null") || after.includes("undefined"),
    selects: root.all((e) => e.tagName === "select").length, tables: root.all((e) => e.tagName === "table").length,
    langAfterClick: document.documentElement.attrs.lang, status: page.info.status };
}
out({ results, created: [...new Set(document.created)] });
"""


def test_the_page_mounts_for_every_example_in_every_language():
    docs = {p.name: load(p) for p in sorted(VALID.glob("*.json"))}
    got = node(MOUNT, {"docs": docs})
    assert set(got["created"]) <= {"html", "main", "header", "div", "p", "h1", "h2", "h3", "button", "section", "dl", "dt", "dd", "span", "label",
                                   "select", "option", "input", "table", "thead", "tbody", "tr", "th", "td", "footer", "a", "strong",
                                   "svg", "defs", "pattern", "line", "g", "polygon", "text"}
    for key, r in got["results"].items():
        name = key.split("/")[0]
        assert docs[name]["place"]["name"] in r["text"], key
        assert not r["hasNull"], key
        assert r["tables"] == 2 and r["detail"] == 1 and r["status"] == "match", key
        assert r["langAfterClick"] == "de", key  # the second language button
        assert r["elements"] > 100, key


def test_a_hostile_document_only_ever_becomes_text():
    doc = json.loads(json.dumps(HOTEL))
    evil = '<img src=x onerror=alert(1)><script>alert(2)</script>"\'><iframe src=//evil>'
    doc["place"]["name"] = evil
    doc["publisher"]["organisation"] = evil
    doc["responsible"]["contact"] = evil
    doc["zones"][1]["label"] = {"de": evil}
    got = node(MOUNT.replace("D.LANGS", '["en"]'), {"docs": {"evil.json": doc}})
    assert evil in got["results"]["evil.json/en"]["text"]  # shown, as text
    assert not {"img", "script", "iframe", "style"} & set(got["created"])


def test_the_labels_the_page_reads_come_from_the_documents_language_when_the_ui_language_has_none():
    got = node("""out([D.pickLabel({ de: "Küche" }, "en", "de"), D.pickLabel({ en: "Kitchen", de: "Küche" }, "de", "en"),
      D.pickLabel({ fr: "Cuisine" }, "en", "de"), D.pickLabel(undefined, "en", "de"), D.pickLabel({ de: 5 }, "en", "de")]);""", None)
    assert got == ["Küche", "Küche", "Cuisine", None, None]
