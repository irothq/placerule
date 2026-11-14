# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B1: schema, examples, semantic rules, canonical form, signature."""

import json

import pytest
from conftest import INVALID, VALID, load
from examples_lib import RFC8032_TEST1_SEED, all_generated, invalid_documents, manifest

from placerule import validate, vocab
from placerule.canon import canonical_bytes, doc_hash
from placerule.sign import private_key_from_seed, sign, verify
from placerule.validate import MESSAGES

EXPECTED_WARNINGS = load(VALID.parent / "expected-warnings.json")["warnings"]

VALID_FILES = sorted(p.name for p in VALID.glob("*.json"))


def test_valid_examples_in_three_profiles():
    assert len(VALID_FILES) == 13  # 11 written by hand + 2 signed (generated)
    profiles = [load(VALID / f)["profile"] for f in VALID_FILES]
    assert profiles.count("light") >= 3 and profiles.count("city") == 3 and profiles.count("pro") >= 6


@pytest.mark.parametrize("name", VALID_FILES)
def test_valid_example(name):
    rep = validate(load(VALID / name))
    assert rep.ok, [i.as_dict() for i in rep.errors]
    assert sorted(rep.codes()) == EXPECTED_WARNINGS.get(name, [])


CASES = manifest()["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_invalid_case_fails_for_the_expected_reason(case):
    doc = invalid_documents()[case["name"] + ".json"]
    rep = validate(doc)
    assert not rep.ok
    assert sorted(set(rep.codes())) == sorted(case["expect"]), [i.as_dict() for i in rep.issues]
    first = next(i for i in rep.issues if i.code == case["expect"][0])
    assert first.path == case["path"]


def test_every_semantic_rule_has_an_invalid_case():
    assert len(CASES) >= 20
    covered = {code for c in CASES for code in c["expect"]}
    semantic = {c for c in MESSAGES if c.startswith("HR1")}
    assert semantic <= covered, sorted(semantic - covered)


def test_generated_files_are_up_to_date():
    for path, text in all_generated().items():
        assert path.exists(), f"missing {path.name}: run tools/build_examples.py"
        assert path.read_text("utf-8") == text, f"stale {path.name}: run tools/build_examples.py"
    on_disk = {p.name for p in INVALID.glob("*.json")} - {"manifest.json"}
    assert on_disk == {c["name"] + ".json" for c in CASES}


def test_zone_type_selector_without_matching_zone_is_only_a_warning(hotel):
    hotel["rules"][0]["zone"] = {"zone_type": "patient_room"}
    rep = validate(hotel)
    assert rep.ok and rep.codes() == ["W106"]


def test_vocabulary_agreed_with_aufgabenblatt():
    # Agreed by message with session aro-04 on 06.11.2026; written down here by hand.
    agreed = {"room", "corridor", "bathroom", "kitchen", "stairs", "elevator", "lobby", "storage", "outdoor",
              "patient_room", "treatment_room", "office", "bedroom", "technical_room", "reception", "public_sidewalk"}
    assert set(vocab.ZONE_TYPES) == agreed
    assert len(vocab.ACTIONS) == 10 and len(vocab.AGENT_CLASSES) == 8


def test_task_pattern_forms():
    from jsonschema import Draft202012Validator
    v = Draft202012Validator(vocab.schema()["$defs"]["task_pattern"])
    for ok in ("AB-CLEAN-BATH-01", "AB-FLOOR-CORRIDOR-02", "AB-CLEAN-*", "AB-CLEAN-BATH-*", "AB-*"):
        assert v.is_valid(ok), ok
    for bad in ("AB-CLEAN", "AB-CLEAN-BATH-1", "ab-clean-bath-01", "AB-CLEAN-*-01", "CLEAN-BATH-01", "AB-**"):
        assert not v.is_valid(bad), bad


def test_context_file_is_json_ld_shaped():
    ctx = vocab.context()["@context"]
    assert ctx["@version"] == 1.1 and ctx["@vocab"].startswith("https://irot.com/ns/placerule/0.1")
    assert ctx["id"] == "@id" and ctx["type"] == "@type"


# Canonical form: expectations from RFC 8785, not from the implementation.

def test_canonical_sorts_keys_by_utf16_code_units():
    # RFC 8785, section 3.2.3: sorting example.
    obj = {"€": "Euro Sign", "\r": "Carriage Return", "דּ": "Hebrew Letter Dalet With Dagesh",
           "1": "One", "\U0001f600": "Emoji: Grinning Face", "\u0080": "Control", "ö": "Latin Small Letter O With Diaeresis"}
    order = list(json.loads(canonical_bytes(obj)).keys())
    assert order == ["\r", "1", "\u0080", "ö", "€", "\U0001f600", "דּ"]


def test_canonical_numbers_and_whitespace():
    assert canonical_bytes({"b": 1.0, "a": [1.5, 0.5, -0.0, 100]}) == b'{"a":[1.5,0.5,0,100],"b":1}'
    with pytest.raises(ValueError):
        canonical_bytes({"x": float("nan")})


def test_hash_ignores_signature_and_whitespace(hotel):
    h = doc_hash(hotel)
    assert h.startswith("sha256:") and len(h) == 71
    reloaded = json.loads(json.dumps(hotel, indent=7))
    assert doc_hash(reloaded) == h
    signed = load(VALID / "pro-hotel-rhein-signed.json")
    assert doc_hash(signed) == h == signed["signature"]["doc_hash"]


# Signature: expectations from RFC 8032 TEST 1, not from the implementation.

def test_ed25519_wiring_matches_rfc8032_test1():
    key = private_key_from_seed(RFC8032_TEST1_SEED)
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    assert key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex() == \
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
    assert key.sign(b"").hex() == (
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")


def test_sign_verify_round_trip_and_resign(hotel):
    key = private_key_from_seed(RFC8032_TEST1_SEED)
    signed = sign(hotel, key, "k1", "2027-01-01T00:00:00+01:00")
    assert verify(signed) == (True, "ok")
    signed["revision"] = 9
    assert verify(signed) == (False, "hash_mismatch")
    resigned = sign(signed, key, "k1", "2027-01-02T00:00:00+01:00")
    assert verify(resigned) == (True, "ok") and validate(resigned).ok


def test_signature_header_must_match_block(hotel):
    key = private_key_from_seed(RFC8032_TEST1_SEED)
    signed = sign(hotel, key, "k1", "2027-01-01T00:00:00+01:00")
    signed["signature"]["kid"] = "someone-else"
    assert verify(signed) == (False, "header_mismatch")
    assert validate(signed).codes() == ["HR124"]
