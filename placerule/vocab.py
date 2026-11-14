# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Closed vocabularies of Placerule 0.1, read from the JSON Schema (single source)."""

import json
from functools import lru_cache
from importlib import resources

SCHEMA_FILE = "placerule-0.1.schema.json"
CONTEXT_FILE = "context-0.1.jsonld"
CONTEXT_URL = "https://irot.com/ns/placerule/0.1/context.jsonld"


@lru_cache(maxsize=1)
def schema() -> dict:
    text = resources.files("placerule").joinpath("schema", SCHEMA_FILE).read_text("utf-8")
    return json.loads(text)


@lru_cache(maxsize=1)
def context() -> dict:
    text = resources.files("placerule").joinpath("schema", CONTEXT_FILE).read_text("utf-8")
    return json.loads(text)


@lru_cache(maxsize=1)
def zone_keywords() -> list[tuple[str, list[str]]]:
    text = resources.files("placerule").joinpath("schema", "zone-keywords.json").read_text("utf-8")
    return [(t, list(words)) for t, words in json.loads(text)["zone_types"]]


def _enum(name: str) -> tuple[str, ...]:
    return tuple(schema()["$defs"][name]["enum"])


ZONE_TYPES = _enum("zone_type")
AGENT_CLASSES = _enum("agent_class")
ACTIONS = _enum("action")
PRESENCE = _enum("presence")
MODES = _enum("mode")
DAYS = _enum("day")
CRITICAL_KINDS = _enum("critical_kind")
EFFECTS = tuple(schema()["$defs"]["rule"]["properties"]["effect"]["enum"])

# Without a valid Placerule a reader must not record; everything else stays with the
# robot's own configuration ("unregulated"). SPEC section 6.
FALLBACK = {a: ("deny" if a in ("record_video", "record_audio") else "unregulated") for a in ACTIONS}
