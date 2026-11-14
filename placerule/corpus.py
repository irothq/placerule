# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Adapters for the Prüfstand runner:
`pruefstand pruefe corpus/placerule --adapter lokal --ziel placerule.corpus:antwort` and
`pruefstand pruefe corpus/placerule-validierung --adapter lokal --ziel placerule.corpus:validierung`.

Request: {"eingabe": {"anfrage": <query>}, "dateien": {"placerule": {"sha256": ..., "pfad": ...}}}.
Answer: effect, rule_id, reason, requirements, source of the decision (SPEC 4.1).
"""

import json
from functools import lru_cache

from .decide import Engine, make_query
from .validate import validate

ANSWER_FIELDS = ("effect", "rule_id", "reason", "requirements", "source")


@lru_cache(maxsize=32)
def _engine(path: str, sha256: str) -> Engine:
    with open(path, encoding="utf-8") as fh:
        return Engine(json.load(fh))


def antwort(anfrage: dict) -> dict:
    datei = anfrage["dateien"]["placerule"]
    result = _engine(datei["pfad"], datei["sha256"]).ask(make_query(anfrage["eingabe"]["anfrage"]))
    return {k: result[k] for k in ANSWER_FIELDS if k in result}


def validierung(anfrage: dict) -> dict:
    """Adapter for corpus placerule-validierung: is the document valid, which codes (SPEC 7)."""
    with open(anfrage["dateien"]["placerule"]["pfad"], encoding="utf-8") as fh:
        rep = validate(json.load(fh))
    return {"valid": rep.ok,
            "fehlercodes": sorted({i.code for i in rep.errors}),
            "warncodes": sorted({i.code for i in rep.warnings})}
