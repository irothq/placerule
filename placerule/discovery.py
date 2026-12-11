# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Discovery (SPEC section 8): well-known URL, QR and NFC payload with the expected hash.

Payload = the document URL plus a fragment with the hash the reader must find:
    https://hotel.example/.well-known/placerule.json#hr-hash=sha256:<64 hex>
The fragment never reaches the server; a phone camera opens the plain URL. A reader that gets
a payload with a hash and finds a different document answers as without Placerule (SPEC 5).
"""

import re
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

from .jsonio import loads

HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
FRAGMENT_KEY = "hr-hash"
MAX_BYTES = 2 * 1024 * 1024
TOTAL_TIMEOUT = 15.0  # seconds for the whole download; the socket timeout only covers one read
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
WELL_KNOWN_PATH = "/.well-known/placerule.json"

# NFC Forum URI Record Type Definition: URI identifier codes (subset, longest first when encoding).
URI_PREFIXES = {0x01: "http://www.", 0x02: "https://www.", 0x03: "http://", 0x04: "https://"}


def well_known_url(host: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9.-]+(:[0-9]{1,5})?", host):
        raise ValueError(f"not a host name: {host!r}")
    return "https://" + host + WELL_KNOWN_PATH


def remote_allowed(url: str) -> bool:
    """https anywhere, plain http only to localhost (SPEC 8)."""
    parsed = urllib.parse.urlparse(url)
    return parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in LOCAL_HOSTS)


def check_label_url(url: str) -> None:
    """The URL on a QR label or NFC tag must be one a robot may fetch."""
    if not remote_allowed(url):
        raise ValueError(f"label URL must use https (plain http only to localhost): {url!r}")


def make_payload(url: str, doc_hash: str | None) -> str:
    if "#" in url:
        raise ValueError("document URL must not carry a fragment")
    if doc_hash is None:
        return url
    if not HASH_RE.match(doc_hash):
        raise ValueError("hash must be sha256:<64 hex>")
    return f"{url}#{FRAGMENT_KEY}={doc_hash}"


def parse_payload(text: str) -> tuple[str, str | None]:
    """Return (url_or_path, expected_hash). A fragment other than hr-hash is an error."""
    text = text.strip()
    base, sep, frag = text.partition("#")
    if not sep:
        return base, None
    key, _, value = frag.partition("=")
    if key != FRAGMENT_KEY or not HASH_RE.match(value):
        raise ValueError(f"unknown fragment in payload: #{frag}")
    return base, value


# --- NFC (NDEF, one URI record) ---------------------------------------------------------

def ndef_uri_record(uri: str) -> bytes:
    code, rest = 0x00, uri
    for c, prefix in sorted(URI_PREFIXES.items(), key=lambda kv: -len(kv[1])):
        if uri.startswith(prefix):
            code, rest = c, uri[len(prefix):]
            break
    payload = bytes([code]) + rest.encode("utf-8")
    tnf_well_known, mb, me, sr = 0x01, 0x80, 0x40, 0x10
    if len(payload) < 256:
        return bytes([mb | me | sr | tnf_well_known, 1, len(payload)]) + b"U" + payload
    return bytes([mb | me | tnf_well_known, 1]) + len(payload).to_bytes(4, "big") + b"U" + payload


def parse_ndef_uri(data: bytes) -> str:
    if len(data) < 4:
        raise ValueError("NDEF message too short")
    header = data[0]
    if header & 0x07 != 0x01:
        raise ValueError("not a well-known type record")
    if header & 0x20:
        raise ValueError("chunked NDEF records are not read")
    if not header & 0x40:
        raise ValueError("only single-record messages are read")
    # Record layout: header, TYPE LENGTH, PAYLOAD LENGTH (1 or 4 bytes), [ID LENGTH], TYPE, [ID], PAYLOAD.
    try:
        type_len = data[1]
        if header & 0x10:
            plen, pos = data[2], 3
        else:
            if len(data) < 6:
                raise IndexError
            plen, pos = int.from_bytes(data[2:6], "big"), 6
        id_len = 0
        if header & 0x08:
            id_len = data[pos]
            pos += 1
    except IndexError:
        raise ValueError("truncated NDEF record") from None
    rtype = data[pos:pos + type_len]
    if rtype != b"U":
        raise ValueError("not a URI record")
    start = pos + type_len + id_len
    payload = data[start:start + plen]
    if len(payload) != plen or plen < 1:
        raise ValueError("truncated NDEF record")
    try:
        return URI_PREFIXES.get(payload[0], "") + payload[1:].decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("URI record is not UTF-8") from None


# --- QR ---------------------------------------------------------------------------------

def qr_svg(payload: str, path: str | Path, scale: int = 4) -> dict:
    import segno  # optional dependency: pip install 'placerule[qr]'

    qr = segno.make(payload, error="m", micro=False)
    qr.save(str(path), kind="svg", scale=scale, border=4, xmldecl=False, svgns=True)
    return {"version": qr.version, "error": qr.error, "modules": qr.symbol_size(scale=1, border=0)[0]}


# --- Fetch ------------------------------------------------------------------------------

class RedirectRefused(urllib.error.URLError):
    """A server tried to send the reader somewhere SPEC 8 does not allow."""


class StrictRedirect(urllib.request.HTTPRedirectHandler):
    """urllib follows https -> http and https -> ftp by default; a reader must not."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not remote_allowed(urllib.parse.urljoin(req.full_url, newurl)):
            raise RedirectRefused(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(StrictRedirect())


def _read_limited(resp, total_timeout: float) -> bytes | str:
    """Body of at most MAX_BYTES within total_timeout seconds; otherwise the error name."""
    deadline = time.monotonic() + total_timeout
    chunks, size = [], 0
    while True:
        chunk = resp.read(min(65536, MAX_BYTES + 1 - size))
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)
        size += len(chunk)
        if size > MAX_BYTES:
            return "too_large"
        if time.monotonic() > deadline:
            return "too_slow"


class _LinkFinder(HTMLParser):
    """First <link rel="placerule" href=...> of a page. Comments and script text are not markup."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.href: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "link" and self.href is None:
            a = dict(attrs)
            if "placerule" in (a.get("rel") or "").lower().split() and a.get("href"):
                self.href = a["href"]


def find_door_link(page: str) -> str | None:
    finder = _LinkFinder()
    finder.feed(page)
    finder.close()
    return finder.href


def _door_target(base: str, href: str) -> str | None:
    """Where the link of a door page may lead: the same origin (https, or http to localhost) for a page that
    came over the network; a file in the same folder for a page on disk. None = refused."""
    parsed = urllib.parse.urlparse(base)
    if parsed.scheme in ("http", "https"):
        joined = urllib.parse.urljoin(base, href)
        target = urllib.parse.urlparse(joined)
        if remote_allowed(joined) and (target.scheme, target.netloc) == (parsed.scheme, parsed.netloc):
            return joined
        return None
    link = urllib.parse.urlparse(href)
    if link.scheme or link.netloc or href.startswith("/"):
        return None
    page = Path(urllib.parse.unquote(parsed.path) if parsed.scheme == "file" else base).resolve()
    target = (page.parent / urllib.parse.unquote(link.path)).resolve()
    return str(target) if target.parent == page.parent else None


def _get(source: str, timeout: float, opener, allow_files: bool, total_timeout: float):
    """(text, base, None) or (None, None, error). `base` is where the text really came from (after redirects)."""
    try:
        parsed = urllib.parse.urlparse(source)
    except ValueError:
        return None, None, "bad_url"
    if parsed.scheme in ("", "file"):
        if not allow_files:
            return None, None, "unsupported_scheme"
        path = Path(urllib.parse.unquote(parsed.path) if parsed.scheme == "file" else source)
        if path.stat().st_size > MAX_BYTES:
            return None, None, "too_large"
        return path.read_text("utf-8"), str(path), None
    if parsed.scheme == "http" and parsed.hostname not in LOCAL_HOSTS:
        return None, None, "insecure_http"
    if parsed.scheme not in ("http", "https"):
        return None, None, "unsupported_scheme"
    req = urllib.request.Request(source, headers={"Accept": "application/ld+json, application/json"})
    with (opener or build_opener()).open(req, timeout=timeout) as resp:
        body = _read_limited(resp, total_timeout)
        final = resp.geturl() if hasattr(resp, "geturl") else source
    if isinstance(body, str):
        return None, None, body
    return body.decode("utf-8"), final or source, None


def fetch(source: str, timeout: float = 5.0, opener: urllib.request.OpenerDirector | None = None,
          allow_files: bool = True, total_timeout: float = TOTAL_TIMEOUT):
    """Load a document from a path, file: URL or https: URL (http only to localhost).
    Returns (doc, None) or (None, error). The address may also be a door page (SPEC 8): HTML that names
    the document with <link rel="placerule" href="...">; the link is followed once, on the same origin.
    A reader that takes the source from a QR code or NFC tag (anyone can write one) passes
    allow_files=False so a tag cannot point it at local files."""
    try:
        text, base, err = _get(source, timeout, opener, allow_files, total_timeout)
        if err:
            return None, err
        if text.lstrip()[:1] == "<":  # a door page, not JSON (JSON never starts with '<')
            href = find_door_link(text)
            if href is None:
                return None, "no_placerule_link"
            target = _door_target(base, href)
            if target is None:
                return None, "door_link_refused"
            text, _, err = _get(target, timeout, opener, allow_files, total_timeout)
            if err:
                return None, err
            if text.lstrip()[:1] == "<":  # one hop only
                return None, "not_json"
        return loads(text), None
    except FileNotFoundError:
        return None, "not_found"
    except RedirectRefused:
        return None, "insecure_redirect"
    except urllib.error.HTTPError as e:
        return None, f"http_{e.code}"
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, "unreachable"
    except (ValueError, RecursionError):  # not JSON, not UTF-8, or a duplicate key
        return None, "not_json"


def discover(payload: str | bytes, opener=None, allow_files: bool = True):
    """Resolve a payload (text, or NDEF bytes) to an Engine. Never raises for network or
    document problems: the Engine then answers as without Placerule."""
    from .decide import Engine

    text = parse_ndef_uri(payload) if isinstance(payload, (bytes, bytearray)) else payload
    url, expected = parse_payload(text)
    doc, err = fetch(url, opener=opener, allow_files=allow_files)
    engine = Engine(doc, expected)
    return engine, {"source": url, "expected_hash": expected, "fetch_error": err, "valid": engine.valid,
                    "problem": engine.problem, "placerule": engine.ref if engine.valid else None}
