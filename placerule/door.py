# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""The door kit (PLAN B5): what is printed at the door and what a person sees after scanning it.

`build(doc, out_dir, url)` writes a folder to put on any static web server:

- `index.html`: one self-contained page (no external resource, a Content-Security-Policy pinned to its own
  script and style by hash) that shows the rules of the place in words, as a table zone by zone for any
  machine class, time and presence, and on the plan. It compares the document it carries with the hash
  printed on the label (`#hr-hash=` in the address) and with `placerule.json`, the file robots read.
  The document is untrusted text: the page only ever shows it as text.
- `placerule.json`: the document itself (what a robot fetches; the page declares it with
  `<link rel="placerule">`, see `discovery.fetch`).
- `label.svg`: the QR code, payload `<url>#hr-hash=sha256:...` (needs `placerule[qr]`).
- `tag.ndef`: the same payload for an NFC tag.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
from importlib import resources
from pathlib import Path

from .canon import doc_hash
from .discovery import check_label_url, make_payload, ndef_uri_record, qr_svg
from .validate import validate

LANGS = ("en", "de", "es", "fr")
NOSCRIPT = {
    "en": "This page needs JavaScript to show the rules. The machine-readable document is placerule.json.",
    "de": "Diese Seite braucht JavaScript, um die Regeln zu zeigen. Das maschinenlesbare Dokument ist placerule.json.",
    "es": "Esta página necesita JavaScript para mostrar las reglas. El documento legible por máquinas es placerule.json.",
    "fr": "Cette page a besoin de JavaScript pour afficher les règles. Le document lisible par machine est placerule.json.",
}
DESCRIPTION = {
    "en": "{name}: the rules of this place for robots and machines.",
    "de": "{name}: die Regeln dieses Ortes für Roboter und Maschinen.",
    "es": "{name}: las reglas de este lugar para robots y máquinas.",
    "fr": "{name} : les règles de ce lieu pour les robots et les machines.",
}
BOOT = (
    '(function(){var doc=JSON.parse(document.getElementById("placerule-doc").textContent);'
    'var q=new URLSearchParams(location.search).get("lang");'
    'var l=((q||navigator.language||"en")+"").slice(0,2).toLowerCase();'
    'PlaceruleDoor.mount(document.getElementById("app"),doc,{lang:l,fragment:location.hash});})();'
)


def _asset(name: str) -> str:
    return resources.files("placerule").joinpath("doorassets", name).read_text("utf-8")


def _embed(doc: dict) -> str:
    """JSON that is safe inside <script type=application/json>: no '<', '>' or '&' ever appears raw."""
    text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    for raw, esc in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), (" ", "\\u2028"), (" ", "\\u2029")):
        text = text.replace(raw, esc)
    return text


def _sha256_csp(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii") + "'"


def render(doc: dict, lang: str | None = None) -> str:
    """The door page for a valid document, as text. Deterministic: same document, same bytes."""
    rep = validate(doc)
    if not rep.ok:
        raise ValueError("the document is not valid: " + ", ".join(rep.codes()))
    lang = lang if lang in LANGS else (doc["language"] if doc["language"] in LANGS else "en")
    script = "\n".join((_asset("placerule-reader.js"), _asset("door.js"), BOOT))
    style = _asset("door.css")
    csp = ("default-src 'none'; script-src %s; style-src %s; img-src data:; connect-src 'self'; "
           "base-uri 'none'; form-action 'none'" % (_sha256_csp(script), _sha256_csp(style)))
    name = doc["place"]["name"]
    values = {
        "LANG": lang, "CSP": html.escape(csp, quote=True), "TITLE": html.escape(name + " · Placerule", quote=False),
        "DESCRIPTION": html.escape(DESCRIPTION[lang].replace("{name}", name), quote=True),
        "HASH": doc_hash(doc), "NOSCRIPT": html.escape(NOSCRIPT[lang], quote=False), "DOC_JSON": _embed(doc),
        "STYLE": style, "SCRIPT": script,
    }
    # One pass over the template: text that came from the document is never searched for placeholders.
    return re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: values[m.group(1)], _asset("template.html"))


def build(doc: dict, out_dir: str | Path, url: str | None = None, lang: str | None = None,
          source: bytes | None = None) -> dict:
    """Write the door folder. `url` is where the folder will be served (https, or http to localhost); with it
    the QR label and the NFC tag are written too. Returns what was written."""
    if url is not None:
        check_label_url(url)
    page = render(doc, lang)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(page, "utf-8")
    (out / "placerule.json").write_bytes(source if source is not None else
                                         (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    result = {"output": str(out), "files": ["index.html", "placerule.json"], "hash": doc_hash(doc), "payload": None,
              "label": None}
    if url is not None:
        payload = make_payload(url, doc_hash(doc))
        (out / "tag.ndef").write_bytes(ndef_uri_record(payload))
        result["files"].append("tag.ndef")
        result["payload"] = payload
        try:
            result["label"] = qr_svg(payload, out / "label.svg")
            result["files"].append("label.svg")
        except ImportError:
            result["label"] = "not written: segno is not installed (pip install 'placerule[qr]')"
    return result
