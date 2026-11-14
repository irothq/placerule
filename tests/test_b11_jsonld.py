# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B11: the JSON-LD context works in a real JSON-LD 1.1 processor (pyld), offline."""

import json

import pytest
from conftest import ROOT, VALID, load

from placerule.vocab import CONTEXT_URL, context

jsonld = pytest.importorskip("pyld.jsonld")
VOCAB = "https://irot.com/ns/placerule/0.1#"
ALIASES = {"id": "@id", "type": "@type"}
DOCS = sorted(VALID.glob("*.json")) + [ROOT / "examples" / "ifc" / "musterhaus-b.placerule.json"]


@pytest.fixture(autouse=True)
def offline_loader():
    def loader(url, options=None):
        if url == CONTEXT_URL:
            return {"contextUrl": None, "documentUrl": url, "document": context()}
        raise jsonld.JsonLdError(f"no network in tests: {url}", "jsonld.LoadDocumentError",
                                 code="loading document failed")
    previous = jsonld.get_document_loader()
    jsonld.set_document_loader(loader)
    yield
    jsonld.set_document_loader(previous)


def iri(term):
    """IRI of a term: its own @id in the context (e.g. rules -> hr:rule), else @vocab + term."""
    definition = context()["@context"].get(term)
    if isinstance(definition, dict) and "@id" in definition:
        return definition["@id"].replace("hr:", VOCAB)
    if isinstance(definition, str) and definition.startswith("hr:"):
        return definition.replace("hr:", VOCAB)
    return VOCAB + term


def keys_of(value, out):
    if isinstance(value, dict):
        for k, v in value.items():
            if k not in ("@context",):
                out.add(k)
            # values that the context declares as JSON literals are opaque to RDF
            if k not in ("defaults", "public_key_jwk"):
                keys_of(v, out)
    elif isinstance(value, list):
        for v in value:
            keys_of(v, out)
    return out


@pytest.mark.parametrize("path", DOCS, ids=[p.name for p in DOCS])
def test_document_expands_without_losing_a_field(path):
    doc = load(path)
    expanded = jsonld.expand(doc)
    text = json.dumps(expanded)
    for key in keys_of(doc, set()):
        if key in ALIASES:
            continue
        if len(key) == 2 and key.isalpha() and key.islower():
            continue  # language maps: {"de": "..."} become @language values
        assert f'"{iri(key)}"' in text, f"{key} dropped by the context"
    quads = jsonld.normalize(doc, {"algorithm": "URDNA2015", "format": "application/n-quads"})
    assert f"<{VOCAB}Placerule>" in quads and quads.count("\n") > 20


def test_labels_keep_their_language():
    doc = load(VALID / "pro-hotel-rhein.json")
    quads = jsonld.normalize(doc, {"algorithm": "URDNA2015", "format": "application/n-quads"})
    assert '"Erdgeschoss"@de' in quads and '"Ground floor"@en' in quads


def test_unknown_context_is_refused():
    doc = load(VALID / "pro-hotel-rhein.json")
    doc["@context"] = "https://example.org/other-context.jsonld"
    with pytest.raises(jsonld.JsonLdError):
        jsonld.expand(doc)
