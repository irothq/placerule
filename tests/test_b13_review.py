# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B13: review of the whole code base as if written by someone else. Every test in this file
failed before its fix; each one names the finding it pins down."""

import io
import json
import os
import shutil
import stat
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pytest
from conftest import VALID, load

from placerule import discovery
from placerule.canon import canonical_bytes
from placerule.cli import main
from placerule.decide import Engine, Query, make_query
from placerule.discovery import fetch, parse_ndef_uri
from placerule.ros_bridge import Context, Grid, Runtime, rmf_zone_sets
from placerule.validate import validate

HOTEL = VALID / "pro-hotel-rhein.json"
NOW = datetime(2027, 3, 10, 14, 0, tzinfo=timezone.utc)


# --- validator -----------------------------------------------------------------------------

def test_contradiction_check_is_fast_and_bounded_when_effects_alternate(hotel):
    """Was 13 s of CPU and one million issues for 2000 rules (all pairs, json.dumps per pair)."""
    hotel["rules"] = [{"rule_id": f"x{i}", "agent": "*", "zone": "H1-EG-LOBBY", "action": "speak",
                       "effect": "allow" if i % 2 else "deny"} for i in range(2000)]
    start = time.process_time()
    rep = validate(hotel)
    assert time.process_time() - start < 5
    assert set(rep.codes()) == {"HR117"}
    assert len(rep.issues) <= len(hotel["rules"])
    assert rep.issues[0].path == "/rules/1" and "x0 vs x1" in rep.issues[0].message


def test_contradiction_message_names_the_first_earlier_rule(hotel):
    base = {"agent": "*", "zone": "H1-EG-LOBBY", "action": "speak"}
    hotel["rules"] = [{**base, "rule_id": "a", "effect": "allow"}, {**base, "rule_id": "b", "effect": "deny"},
                      {**base, "rule_id": "c", "effect": "allow"}, {**base, "rule_id": "d", "effect": "deny"}]
    msgs = [(i.path, i.message.split(": ")[-1]) for i in validate(hotel).issues]
    assert msgs == [("/rules/1", "a vs b"), ("/rules/2", "b vs c"), ("/rules/3", "a vs d")]


def test_lone_surrogate_is_refused_not_a_crash(hotel):
    """'\\ud800' passed the schema and then crashed the hash (UnicodeEncodeError) inside Engine."""
    hotel["place"]["name"] = "Hotel \ud800"
    rep = validate(hotel)
    assert "HR004" in rep.codes() and rep.issues[0].path == "/place/name"
    engine = Engine(hotel)
    assert engine.problem == "invalid_document"
    answer = engine.ask(make_query({"agent": "humanoid", "zone": "H1-EG-LOBBY", "action": "enter",
                                    "at": "2027-03-10T14:00:00+01:00"}))
    assert answer["reason"] == "no_valid_placerule"


def test_integer_beyond_a_double_is_refused_not_a_crash(hotel):
    """revision 10**400 is a valid JSON integer; its canonical form does not exist."""
    hotel["revision"] = 10**400
    assert validate(hotel).codes() == ["HR002"]
    engine = Engine(hotel)
    assert engine.problem == "invalid_document"


def test_lone_surrogate_in_a_key_is_refused(hotel):
    hotel["x-\udc80"] = 1
    assert "HR004" in validate(hotel).codes()


def test_query_zone_id_must_be_valid_unicode():
    """argv with invalid UTF-8 arrives as lone surrogates (surrogateescape)."""
    with pytest.raises(ValueError, match="Unicode"):
        Query("humanoid", "\udcff", "enter", NOW)


def test_schema_messages_stay_short(hotel):
    hotel["zones"][0]["polygon"] = "x" * 5000
    rep = validate(hotel)
    assert rep.codes() == ["HR001"] and len(rep.issues[0].message) <= 300


def test_broken_base64_in_the_signature_is_invalid_not_a_crash():
    doc = load(VALID / "pro-hotel-rhein-signed.json")
    head, _ = doc["signature"]["jws"].split("..")
    for bad in ("AAAAA", "éééé", ""):
        doc["signature"]["jws"] = head + ".." + bad
        rep = validate(doc)
        assert ("HR124" in rep.codes()) or ("HR001" in rep.codes()), bad


# --- canonical form: numbers exactly as ECMAScript prints them (RFC 8785) ------------------

EXPECTED_NUMBERS = {
    5e-05: "0.00005", 1e-07: "1e-7", 1e-06: "0.000001", 1e21: "1e+21", 1e20: "100000000000000000000",
    1.5e300: "1.5e+300", 0.1: "0.1", 4.35: "4.35", 12345678.9: "12345678.9", 123456789012345680000.0:
    "123456789012345680000", -2.5e-9: "-2.5e-9", 0.00001234: "0.00001234", 1e16: "10000000000000000",
}


@pytest.mark.parametrize("value,text", EXPECTED_NUMBERS.items())
def test_float_is_written_like_javascript(value, text):
    assert canonical_bytes([value]) == f"[{text}]".encode()


def test_integer_beyond_2_pow_53_is_a_double_like_in_javascript():
    assert canonical_bytes([2**53 + 1]) == b"[9007199254740992]"
    assert canonical_bytes([2**53]) == b"[9007199254740992]"
    assert canonical_bytes([10**30]) == b"[1e+30]"
    with pytest.raises(ValueError):
        canonical_bytes([10**400])


@pytest.mark.skipif(not shutil.which("node"), reason="node missing")
def test_canonical_numbers_match_node():
    text = "[5e-05,1e-7,0.000001,1e21,1e20,123456789012345680000,9007199254740993,-0.0,0.1,1.5e300,4.35,100," \
           "1e-10,12345678.9,0.00001234,1e16,1.7976931348623157e308,5e-324,-1e-7,2.2250738585072014e-308]"
    js = subprocess.run(["node", "-e", "process.stdout.write(JSON.stringify(JSON.parse(process.argv[1])))", text],
                        capture_output=True, text=True, check=True).stdout
    from placerule.jsonio import loads
    assert canonical_bytes(loads(text)).decode() == js


# --- strict JSON ---------------------------------------------------------------------------

def test_duplicate_keys_are_refused_everywhere():
    from placerule.jsonio import loads
    for text in ('{"a":1,"a":2}', '{"x":{"b":1,"b":1}}', '[{"k":1,"k":1}]'):
        with pytest.raises(ValueError, match="duplicate key"):
            loads(text)
    assert loads('{"a":1,"b":[1,2,{"c":null}]}') == {"a": 1, "b": [1, 2, {"c": None}]}


def test_cli_refuses_a_document_with_duplicate_keys(tmp_path, capsys):
    path = tmp_path / "dup.json"
    path.write_text('{"id": "a", "id": "b"}', "utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["validate", str(path)])
    assert "duplicate key 'id'" in str(exc.value)


def test_fetch_refuses_duplicate_keys(tmp_path):
    path = tmp_path / "dup.json"
    path.write_text('{"id": "a", "id": "b"}', "utf-8")
    assert fetch(str(path)) == (None, "not_json")


# --- discovery: NDEF, redirects, slow servers, local files ---------------------------------

def test_ndef_record_with_an_id_field_is_read_in_the_right_order():
    payload = bytes([0x04]) + b"irot.com/p.json"
    data = bytes([0xD9, 1, len(payload), 1]) + b"U" + b"x" + payload  # MB ME SR IL, TNF well-known
    assert parse_ndef_uri(data) == "https://irot.com/p.json"


def test_ndef_truncated_record_with_id_flag_is_a_value_error():
    with pytest.raises(ValueError):
        parse_ndef_uri(bytes([0xC9, 1, 0, 0, 0, 5]))  # long record, IL set, nothing after the length


def test_ndef_chunked_record_is_refused():
    with pytest.raises(ValueError, match="chunk"):
        parse_ndef_uri(bytes([0xF1, 1, 2]) + b"U" + b"\x04a")


def test_redirect_to_plain_http_or_ftp_is_refused():
    handler = discovery.StrictRedirect()
    req = urllib.request.Request("https://hotel.example/placerule.json")
    for target in ("http://evil.example/x", "ftp://evil.example/x", "file:///etc/passwd"):
        with pytest.raises(discovery.RedirectRefused):
            handler.redirect_request(req, None, 302, "Found", {}, target)
    assert handler.redirect_request(req, None, 302, "Found", {}, "https://other.example/x") is not None
    assert handler.redirect_request(req, None, 302, "Found", {}, "http://localhost:8080/x") is not None


def test_fetch_names_a_refused_redirect():
    class Opener:
        def open(self, req, timeout=None):
            raise discovery.RedirectRefused("http://evil.example/x")

    assert fetch("https://hotel.example/p.json", opener=Opener()) == (None, "insecure_redirect")


def test_default_opener_uses_the_strict_redirect_handler():
    assert any(isinstance(h, discovery.StrictRedirect) for h in discovery.build_opener().handlers)


def test_a_server_that_drips_one_byte_at_a_time_is_cut_off(monkeypatch):
    clock = [0.0]

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, n=-1):
            clock[0] += 4.0
            return b" "

    class Opener:
        def open(self, req, timeout=None):
            return Resp()

    monkeypatch.setattr(discovery.time, "monotonic", lambda: clock[0])
    assert fetch("https://hotel.example/p.json", opener=Opener()) == (None, "too_slow")


def test_untrusted_payloads_can_forbid_local_files(tmp_path):
    path = tmp_path / "doc.json"
    path.write_text(HOTEL.read_text("utf-8"), "utf-8")
    assert fetch(str(path))[1] is None
    assert fetch(str(path), allow_files=False) == (None, "unsupported_scheme")
    assert fetch(path.as_uri(), allow_files=False) == (None, "unsupported_scheme")


# --- command line ---------------------------------------------------------------------------

def test_sign_with_a_missing_or_broken_key_is_a_clear_usage_error(tmp_path, capsys):
    out = tmp_path / "out.json"
    junk = tmp_path / "junk.pem"
    junk.write_text("not a pem", "utf-8")
    for key in (tmp_path / "missing.pem", junk):
        assert main(["sign", str(HOTEL), "--key", str(key), "--kid", "k", "-o", str(out)]) == 2
        err = capsys.readouterr().err
        assert err.startswith("placerule: ") and "key" in err
    assert not out.exists()


def test_keygen_never_creates_a_world_readable_key(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "chmod", lambda self, mode: None)  # as if chmod came too late
    old = os.umask(0)
    try:
        assert main(["keygen", "-o", str(tmp_path / "k.pem")]) == 0
    finally:
        os.umask(old)
    assert stat.S_IMODE((tmp_path / "k.pem").stat().st_mode) == 0o600


def test_a_json_null_document_is_invalid_not_missing(tmp_path, capsys):
    path = tmp_path / "null.json"
    path.write_text("null", "utf-8")
    main(["ask", str(path), "--agent", "humanoid", "--zone", "Z", "--action", "enter", "--at",
          "2027-03-10T14:00:00+01:00"])
    assert json.loads(capsys.readouterr().out)["detail"] == "invalid_document"


def test_oversized_document_is_refused_before_it_is_read(tmp_path):
    path = tmp_path / "big.json"
    path.write_bytes(b"{" + b" " * 3_000_000 + b"}")
    with pytest.raises(SystemExit) as exc:
        main(["validate", str(path)])
    assert "too large" in str(exc.value)


def test_qr_for_a_too_long_url_is_a_clean_error(tmp_path, capsys):
    pytest.importorskip("segno")
    code = main(["qr", str(HOTEL), "--url", "https://hotel.example/" + "a" * 4000, "-o", str(tmp_path / "l.svg")])
    assert code == 2 and "too long" in capsys.readouterr().err


def test_qr_and_ndef_refuse_a_url_that_robots_would_not_fetch(tmp_path, capsys):
    for url in ("http://hotel.example/p.json", "ftp://hotel.example/p.json", "hotel.example/p.json"):
        assert main(["ndef", str(HOTEL), "--url", url, "-o", str(tmp_path / "t.ndef")]) == 2
        assert "https" in capsys.readouterr().err
    assert main(["ndef", str(HOTEL), "--url", "http://localhost:8080/p.json", "-o", str(tmp_path / "t.ndef")]) == 0


def test_query_time_error_names_the_expected_format():
    with pytest.raises(ValueError, match="RFC 3339"):
        make_query({"agent": "humanoid", "zone": "Z", "action": "enter", "at": "tomorrow"})


def test_cli_output_into_a_missing_folder_is_a_clean_error(tmp_path, capsys):
    code = main(["hash", str(HOTEL)])
    assert code == 0
    capsys.readouterr()
    assert main(["keygen", "-o", str(tmp_path / "no" / "such" / "k.pem")]) == 2
    assert "placerule: " in capsys.readouterr().err


# --- robot side -----------------------------------------------------------------------------

@pytest.mark.parametrize("args", [(0.0, 0, 0, 1, 1), (-0.05, 0, 0, 1, 1), (float("nan"), 0, 0, 1, 1),
                                  (0.05, 0, 0, 0, 5), (0.05, 0, 0, 5, -1), (0.05, float("inf"), 0, 5, 5)])
def test_grid_refuses_nonsense(args):
    with pytest.raises(ValueError):
        Grid(*args)


def test_runtime_with_a_malformed_payload_falls_back_instead_of_raising():
    rt = Runtime("https://hotel.example/p.json#bogus", "humanoid", "EG", Grid(0.5, 0, 0, 4, 4))
    line = rt.load(NOW)
    assert not rt.engine.valid and line.startswith("PLACERULE_FALLBACK")


def test_context_from_the_robot_is_checked_before_it_is_kept():
    rt = Runtime(str(HOTEL), "cleaning_robot", "EG", Grid(0.5, 0, 0, 4, 4))
    rt.load(NOW)
    for bad in ('{"presence": ["alien"]}', '{"mode": "party"}', "[]", '{"presence": "people"}', '{"presence": [1]}'):
        with pytest.raises(ValueError):
            rt.set_context(bad)
    assert rt.presence is None and rt.mode is None
    rt.set_context('{"presence": ["people"]}')
    assert rt.presence == frozenset({"people"})
    rt.evaluate(NOW)  # must not raise


def test_rmf_export_of_an_invalid_document_is_empty_not_a_crash():
    ctx = Context("humanoid", NOW)
    out = rmf_zone_sets(Engine(None), ctx)
    assert out["levels"] == {} and all(v == [] for v in out["zone_sets"].values())
