# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B15: the door page. A QR code at the door opens a web page that shows the rules of the place;
a robot that is given the same address finds the machine-readable document behind it."""

import base64
import hashlib
import importlib.util
import json
import re

import pytest
from conftest import ROOT, VALID, load
from test_b5_discovery import opener_for

from placerule.canon import doc_hash
from placerule.cli import main
from placerule.discovery import discover, fetch, make_payload, parse_ndef_uri
from placerule.door import BOOT, build, render
from placerule.validate import validate

HOTEL_PATH = VALID / "pro-hotel-rhein.json"
HOTEL = load(HOTEL_PATH)
HOTEL_HASH = doc_hash(HOTEL)
EXAMPLE_DIR = ROOT / "examples" / "door" / "pro-hotel-rhein"
URL = "https://hotel.example/placerule/"
HAS_SEGNO = importlib.util.find_spec("segno") is not None


def parts(page: str):
    scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
    style = re.search(r"<style>(.*?)</style>", page, re.S).group(1)
    data = re.search(r'<script type="application/json" id="placerule-doc">(.*?)</script>', page, re.S).group(1)
    return scripts, style, data


# --- the page -------------------------------------------------------------------------------

def test_page_is_deterministic_and_names_its_document():
    page = render(HOTEL)
    assert page == render(HOTEL)
    assert f'<meta name="placerule-hash" content="{HOTEL_HASH}">' in page
    assert '<link rel="placerule" type="application/ld+json" href="placerule.json">' in page
    assert '<html lang="de">' in page and '<html lang="en">' in render(HOTEL, "en")  # the hotel document is German
    assert '<meta name="robots" content="noindex">' in page


def test_page_carries_exactly_the_document():
    _, _, data = parts(render(HOTEL))
    assert json.loads(data) == HOTEL
    assert "<" not in data and ">" not in data and "&" not in data


def test_page_has_no_external_resource_and_a_csp_pinned_to_its_own_script_and_style():
    page = render(HOTEL)
    assert not re.search(r'(src|srcset)="https?:', page)
    assert not re.search(r'<link[^>]+rel="(stylesheet|preload|icon)"', page)
    assert "@import" not in page and "url(http" not in page
    assert re.findall(r'href="(https?://[^"]+)"', page) == []  # the only external link is made by script, with noopener
    scripts, style, _ = parts(page)
    csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', page).group(1).replace("&#x27;", "'")
    def h(text):
        return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"
    assert f"script-src {h(scripts[0])}" in csp and f"style-src {h(style)}" in csp
    assert "default-src 'none'" in csp and "'unsafe-inline'" not in csp and "'unsafe-eval'" not in csp
    assert "connect-src 'self'" in csp and "form-action 'none'" in csp and "base-uri 'none'" in csp
    assert scripts[0].rstrip().endswith(BOOT)


def test_the_page_script_never_writes_markup():
    js = (ROOT / "placerule" / "doorassets" / "door.js").read_text("utf-8")
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "setAttribute(\"style\""):
        assert banned not in js, banned


def test_a_hostile_document_cannot_break_out_of_the_page():
    doc = json.loads(json.dumps(HOTEL))
    evil = "</script><img src=x onerror=alert(1)>{{STYLE}}{{SCRIPT}}   & <!-- "
    doc["place"]["name"] = evil
    doc["publisher"]["organisation"] = evil
    doc["zones"][0]["label"] = {"de": evil}
    page = render(doc)
    scripts, style, data = parts(page)
    assert len(scripts) == 1  # only our script: the injected </script> did not end the data block
    assert json.loads(data)["place"]["name"] == evil
    assert "<img" not in page  # no raw tag from the document anywhere
    assert page.count(".wrap{max-width") == 1  # {{STYLE}} inside the document was not replaced by the style sheet
    assert "&lt;/script&gt;&lt;img" in page  # the title is escaped
    assert "{{STYLE}}" in data  # still there, as text


def test_an_invalid_document_gets_no_page():
    bad = json.loads(json.dumps(HOTEL))
    bad["revision"] = 0
    with pytest.raises(ValueError, match="not valid"):
        render(bad)


def test_every_valid_example_renders_in_every_language():
    for path in sorted(VALID.glob("*.json")):
        for lang in ("en", "de", "es", "fr", None):
            assert render(load(path), lang).startswith("<!doctype html>")


def test_the_reader_inside_the_page_is_the_published_reader():
    assert (ROOT / "placerule" / "doorassets" / "placerule-reader.js").read_bytes() == (ROOT / "js" / "placerule-reader.js").read_bytes()


# --- the folder -------------------------------------------------------------------------------

def test_build_writes_page_document_label_and_tag(tmp_path):
    out = tmp_path / "door"
    result = build(HOTEL, out, URL, source=HOTEL_PATH.read_bytes())
    assert result["hash"] == HOTEL_HASH and result["payload"] == make_payload(URL, HOTEL_HASH)
    assert (out / "placerule.json").read_bytes() == HOTEL_PATH.read_bytes()
    assert (out / "index.html").read_text("utf-8") == render(HOTEL)
    assert parse_ndef_uri((out / "tag.ndef").read_bytes()) == result["payload"]
    if HAS_SEGNO:
        assert (out / "label.svg").read_text().startswith("<svg") and "label.svg" in result["files"]
    else:
        assert "segno" in result["label"]


def test_build_without_a_url_writes_only_page_and_document(tmp_path):
    result = build(HOTEL, tmp_path / "d")
    assert result["files"] == ["index.html", "placerule.json"] and result["payload"] is None
    assert validate(json.loads((tmp_path / "d" / "placerule.json").read_text("utf-8"))).ok


@pytest.mark.parametrize("url", ["http://hotel.example/p/", "ftp://hotel.example/p/", "hotel.example/p/"])
def test_a_label_must_point_somewhere_a_robot_may_fetch(tmp_path, url):
    with pytest.raises(ValueError, match="https"):
        build(HOTEL, tmp_path / "d", url)
    assert not (tmp_path / "d").exists()


def test_cli_door(tmp_path, capsys):
    out = tmp_path / "door"
    assert main(["door", str(HOTEL_PATH), "--url", URL, "-o", str(out), "--lang", "en"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["hash"] == HOTEL_HASH and "index.html" in printed["files"]
    assert '<html lang="en">' in (out / "index.html").read_text("utf-8")
    assert (out / "placerule.json").read_bytes() == HOTEL_PATH.read_bytes()  # byte for byte what was given


def test_cli_door_errors_are_clean(tmp_path, capsys):
    assert main(["door", str(HOTEL_PATH), "--url", "http://hotel.example/", "-o", str(tmp_path / "a")]) == 2
    assert "https" in capsys.readouterr().err
    bad = json.loads(json.dumps(HOTEL))
    bad["revision"] = 0
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(bad), "utf-8")
    assert main(["door", str(path), "-o", str(tmp_path / "b")]) == 1
    assert "not valid" in capsys.readouterr().err
    assert main(["door", str(HOTEL_PATH), "-o", "/proc/definitely/not/writable"]) == 2


def test_the_committed_example_is_current():
    assert (EXAMPLE_DIR / "index.html").read_text("utf-8") == render(HOTEL)
    assert (EXAMPLE_DIR / "placerule.json").read_bytes() == HOTEL_PATH.read_bytes()
    if HAS_SEGNO:
        assert parse_ndef_uri((EXAMPLE_DIR / "tag.ndef").read_bytes()) == make_payload(URL, HOTEL_HASH)
        assert (EXAMPLE_DIR / "label.svg").read_text().startswith("<svg")


# --- a robot given the address of the page finds the document behind it ------------------------------------

PAGE = render(HOTEL).encode("utf-8")
DOC_BYTES = HOTEL_PATH.read_bytes()


def routes(**extra):
    base = {URL: (200, PAGE), URL + "placerule.json": (200, DOC_BYTES)}
    base.update(extra)
    return base


def test_fetch_follows_the_link_of_a_door_page():
    opener, handler = opener_for(routes())
    doc, err = fetch(URL, opener=opener)
    assert err is None and doc == HOTEL
    assert [u for u, _ in handler.seen] == [URL, URL + "placerule.json"]


def test_discover_from_the_qr_payload_of_a_door_page():
    opener, _ = opener_for(routes())
    engine, info = discover(make_payload(URL, HOTEL_HASH), opener=opener)
    assert info["valid"] and info["placerule"]["hash"] == HOTEL_HASH
    engine, info = discover(make_payload(URL, "sha256:" + "0" * 64), opener=opener)
    assert not info["valid"] and info["problem"] == "hash_mismatch"


def test_a_door_page_can_not_send_the_robot_to_another_host():
    evil = PAGE.replace(b'href="placerule.json"', b'href="https://evil.example/placerule.json"')
    opener, handler = opener_for({URL: (200, evil), "https://evil.example/placerule.json": (200, DOC_BYTES)})
    assert fetch(URL, opener=opener) == (None, "door_link_refused")
    assert [u for u, _ in handler.seen] == [URL]  # the second request was never made


@pytest.mark.parametrize("href", ["http://hotel.example/placerule/placerule.json", "ftp://hotel.example/x.json",
                                  "file:///etc/passwd", "//evil.example/placerule.json"])
def test_a_door_page_link_must_stay_on_https_and_on_the_same_origin(href):
    page = PAGE.replace(b'href="placerule.json"', f'href="{href}"'.encode())
    opener, handler = opener_for({URL: (200, page)})
    assert fetch(URL, opener=opener) == (None, "door_link_refused")
    assert len(handler.seen) == 1


def test_a_page_without_a_link_and_a_page_that_links_to_a_page_are_not_json():
    plain = b"<!doctype html><html><body>hello</body></html>"
    opener, _ = opener_for({URL: (200, plain)})
    assert fetch(URL, opener=opener) == (None, "no_placerule_link")
    again = PAGE  # the link leads to another page: only one hop is followed
    opener, handler = opener_for({URL: (200, PAGE), URL + "placerule.json": (200, again)})
    assert fetch(URL, opener=opener) == (None, "not_json")
    assert len(handler.seen) == 2


def test_a_link_inside_a_comment_or_a_script_is_not_a_link():
    page = (b'<!doctype html><html><head><!-- <link rel="placerule" href="x.json"> -->'
            b'<script>var s = \'<link rel="placerule" href="y.json">\'</script></head></html>')
    opener, handler = opener_for({URL: (200, page)})
    assert fetch(URL, opener=opener) == (None, "no_placerule_link")
    assert len(handler.seen) == 1


def test_a_door_page_on_disk_is_followed_only_inside_its_own_folder(tmp_path):
    build(HOTEL, tmp_path / "door", source=DOC_BYTES)
    doc, err = fetch(str(tmp_path / "door" / "index.html"))
    assert err is None and doc == HOTEL
    page = (tmp_path / "door" / "index.html").read_bytes().replace(b'href="placerule.json"', b'href="../secret.json"')
    (tmp_path / "door" / "index.html").write_bytes(page)
    (tmp_path / "secret.json").write_bytes(DOC_BYTES)
    assert fetch(str(tmp_path / "door" / "index.html")) == (None, "door_link_refused")
    assert fetch(str(tmp_path / "door" / "index.html"), allow_files=False) == (None, "unsupported_scheme")


def test_json_documents_are_still_read_directly():
    opener, handler = opener_for({URL + "placerule.json": (200, DOC_BYTES)})
    doc, err = fetch(URL + "placerule.json", opener=opener)
    assert err is None and doc == HOTEL and len(handler.seen) == 1
