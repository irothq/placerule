# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Strict JSON reading: a duplicate key is an error. The plain parser keeps the last value silently,
so two readers (or a reader and a signer) could disagree about what a document says."""

import json


def _no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate key {key!r}")
        out[key] = value
    return out


def loads(text: str | bytes):
    return json.loads(text, object_pairs_hook=_no_duplicates)
