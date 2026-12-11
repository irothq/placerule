# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B5: discovery by URL, QR and NFC; the expected hash; behaviour when the document is missing."""

import functools
import importlib.util
import io
import json
import subprocess
import sys
import urllib.error
import urllib.request
import urllib.response
from datetime import datetime

import pytest
from conftest import ROOT, VALID, load

from placerule.canon import doc_hash
from placerule.discovery import (discover, fetch, make_payload, ndef_uri_record, parse_ndef_uri, parse_payload,
                                 qr_svg, well_known_url)
from placerule.ros_bridge import OUTSIDE, Grid, Runtime

HOTEL_PATH = VALID / "pro-hotel-rhein.json"
HOTEL = load(HOTEL_PATH)
HOTEL_HASH = doc_hash(HOTEL)
URL = "https://hotel.example/.well-known/placerule.json"
DAY = datetime.fromisoformat("2027-03-10T14:03:00+01:00")


class FakeHTTPS(urllib.request.BaseHandler):
    """Serves fixed answers for https URLs; anything else is 'unreachable'. No network."""
    handler_order = 100  # before the real HTTPSHandler

    def __init__(self, routes):
        self.routes = routes
        self.seen = []

    def https_open(self, req):
        self.seen.append((req.full_url, req.get_header("Accept")))
        if req.full_url not in self.routes:
            raise urllib.error.URLError("connection refused")
        status, body = self.routes[req.full_url]
        if status != 200:
            raise urllib.error.HTTPError(req.full_url, status, "error", {}, io.BytesIO(b""))
        resp = urllib.response.addinfourl(io.BytesIO(body), {}, req.full_url, 200)
        resp.msg = "OK"
        return resp


def opener_for(routes):
    handler = FakeHTTPS(routes)
    return urllib.request.build_opener(handler), handler


# NFC Forum URI RTD: header 0xD1 (MB, ME, SR, TNF=1), type length 1, payload length, 'U', prefix code.
def test_ndef_bytes_match_nfc_forum_layout():
    assert ndef_uri_record("https://irot.com").hex() == "d101095504" + "irot.com".encode().hex()
    assert ndef_uri_record("http://www.example.org").hex() == "d1010c5501" + "example.org".encode().hex()
    assert ndef_uri_record("urn:x").hex() == "d101065500" + "urn:x".encode().hex()


def test_ndef_round_trip_short_and_long():
    payload = make_payload(URL, HOTEL_HASH)
    assert parse_ndef_uri(ndef_uri_record(payload)) == payload
    long = "https://example.org/" + "a" * 300
    data = ndef_uri_record(long)
    assert data[0] == 0xC1 and int.from_bytes(data[2:6], "big") == 1 + len(long) - len("https://")
    assert parse_ndef_uri(data) == long


@pytest.mark.parametrize("bad", [b"\xd1\x01\x02T\x02en", b"\xd1", b"\x91\x01\x09U\x04irot.com", b"\xd1\x01\x09U\x04iro"])
def test_ndef_rejects_other_records(bad):
    with pytest.raises(ValueError):
        parse_ndef_uri(bad)


def test_payload_round_trip_and_errors():
    p = make_payload(URL, HOTEL_HASH)
    assert p == URL + "#hr-hash=" + HOTEL_HASH
    assert parse_payload(p) == (URL, HOTEL_HASH)
    assert parse_payload(URL) == (URL, None)
    with pytest.raises(ValueError):
        parse_payload(URL + "#top")
    with pytest.raises(ValueError):
        make_payload(URL + "#x", HOTEL_HASH)
    with pytest.raises(ValueError):
        make_payload(URL, "sha256:abc")


def test_well_known_url():
    assert well_known_url("hotel.example") == URL
    with pytest.raises(ValueError):
        well_known_url("hotel.example/evil?x=")


needs_segno = pytest.mark.skipif(importlib.util.find_spec("segno") is None,
                                 reason="segno is needed for QR labels (pip install 'placerule[qr]')")


@needs_segno
def test_qr_label_is_written_and_deterministic(tmp_path):
    a, b = tmp_path / "a.svg", tmp_path / "b.svg"
    info = qr_svg(make_payload(URL, HOTEL_HASH), a)
    qr_svg(make_payload(URL, HOTEL_HASH), b)
    text = a.read_text()
    assert text.startswith("<svg") and a.read_bytes() == b.read_bytes()
    assert info["error"] == "M" and 1 <= info["version"] <= 10


def test_fetch_https_and_hash_check():
    opener, handler = opener_for({URL: (200, json.dumps(HOTEL).encode())})
    engine, info = discover(make_payload(URL, HOTEL_HASH), opener=opener)
    assert info["valid"] and info["placerule"]["hash"] == HOTEL_HASH
    assert handler.seen == [(URL, "application/ld+json, application/json")]
    engine, info = discover(make_payload(URL, "sha256:" + "0" * 64), opener=opener)
    assert (info["valid"], info["problem"]) == (False, "hash_mismatch")


def test_discover_from_nfc_bytes():
    opener, _ = opener_for({URL: (200, json.dumps(HOTEL).encode())})
    _, info = discover(ndef_uri_record(make_payload(URL, HOTEL_HASH)), opener=opener)
    assert info["valid"] and info["source"] == URL


@pytest.mark.parametrize("routes,error", [
    ({}, "unreachable"),
    ({URL: (404, b"")}, "http_404"),
    ({URL: (200, b"<html>")}, "no_placerule_link"),  # a page that names no document (B15: door pages)
    ({URL: (200, b"{not json")}, "not_json"),
    ({URL: (200, b" " * (2 * 1024 * 1024 + 1))}, "too_large"),
])
def test_fetch_failures(routes, error):
    opener, _ = opener_for(routes)
    assert fetch(URL, opener=opener) == (None, error)


def test_plain_http_only_to_localhost():
    assert fetch("http://hotel.example/placerule.json") == (None, "insecure_http")
    assert fetch("ftp://hotel.example/placerule.json") == (None, "unsupported_scheme")
    assert fetch(str(ROOT / "nope.json")) == (None, "not_found")
    assert fetch(HOTEL_PATH.as_uri())[0]["id"] == HOTEL["id"]


def test_robot_without_reachable_placerule_runs_in_fallback_mode():
    opener, _ = opener_for({})
    rt = Runtime(make_payload(URL, HOTEL_HASH), "humanoid", "EG", Grid(0.5, 0, 0, 52, 40),
                 loader=functools.partial(fetch, opener=opener))
    line = rt.load(DAY)
    assert line.startswith(f"PLACERULE_FALLBACK reason=not_found source={URL} ")
    ev = rt.evaluate(DAY)
    assert set(ev.keepout) == {0}
    assert ev.sensor_policy[OUTSIDE] == {"record_video": "deny", "record_audio": "deny"}


def test_robot_takes_expected_hash_from_payload():
    changed = dict(HOTEL, revision=4)
    opener, _ = opener_for({URL: (200, json.dumps(changed).encode())})
    rt = Runtime(make_payload(URL, HOTEL_HASH), "humanoid", "EG", Grid(0.5, 0, 0, 52, 40),
                 loader=functools.partial(fetch, opener=opener))
    assert "reason=hash_mismatch" in rt.load(DAY)
    ok = Runtime(URL, "humanoid", "EG", Grid(0.5, 0, 0, 52, 40), loader=functools.partial(fetch, opener=opener))
    assert ok.load(DAY).startswith("PLACERULE_READ id=urn:placerule:example:hotel-rhein revision=4 ")


def run(*args):
    return subprocess.run([sys.executable, "-m", "placerule.cli", *args], cwd=ROOT, capture_output=True, text=True)


@needs_segno
def test_cli_qr_writes_the_label(tmp_path):
    r = run("qr", str(HOTEL_PATH), "--url", URL, "-o", str(tmp_path / "label.svg"))
    assert r.returncode == 0 and json.loads(r.stdout)["payload"] == make_payload(URL, HOTEL_HASH)
    assert (tmp_path / "label.svg").read_text().startswith("<svg")


def test_cli_ndef_discover(tmp_path):
    svg, tag = tmp_path / "label.svg", tmp_path / "tag.ndef"
    r = run("ndef", str(HOTEL_PATH), "--url", URL, "-o", str(tag))
    assert r.returncode == 0 and parse_ndef_uri(tag.read_bytes()) == make_payload(URL, HOTEL_HASH)
    local = make_payload(HOTEL_PATH.as_uri(), HOTEL_HASH)
    d = run("discover", local)
    assert d.returncode == 0 and json.loads(d.stdout)["valid"]
    d = run("discover", make_payload(HOTEL_PATH.as_uri(), "sha256:" + "f" * 64))
    assert d.returncode == 1 and json.loads(d.stdout)["problem"] == "hash_mismatch"
    bad = run("qr", str(ROOT / "examples" / "invalid" / "HR101-duplicate-zone.json"), "--url", URL, "-o", str(svg))
    assert bad.returncode != 0
