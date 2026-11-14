# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Canonical JSON and document hash (SPEC section 7).

Canonical form follows RFC 8785 (JCS) for the subset Placerule uses: object keys sorted,
no insignificant whitespace, UTF-8, numbers as IEEE doubles written the way ECMAScript
prints them (RFC 8785 section 3.2.2.3). Non-finite numbers are rejected.
"""

import hashlib
import json
import math
from decimal import Decimal


def _js_number(x: float) -> str:
    """ECMAScript Number::toString for a finite double: shortest round-trip digits, positional
    notation for 1e-6 <= |x| < 1e21, exponent notation otherwise."""
    if x == 0:
        return "0"
    sign = "-" if x < 0 else ""
    _, digits, exp = Decimal(repr(abs(x))).as_tuple()
    digits = list(digits)
    while len(digits) > 1 and digits[-1] == 0:
        digits.pop()
        exp += 1
    ds, k = "".join(map(str, digits)), len(digits)
    n = k + exp  # value = 0.ds * 10**n
    if k <= n <= 21:
        body = ds + "0" * (n - k)
    elif 0 < n <= 21:
        body = ds[:n] + "." + ds[n:]
    elif -6 < n <= 0:
        body = "0." + "0" * -n + ds
    else:
        e = n - 1
        body = ds[0] + ("." + ds[1:] if k > 1 else "") + "e" + ("+" if e >= 0 else "-") + str(abs(e))
    return sign + body


def _normalize(value):
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int):
        if abs(value) <= 2**53:
            return value
        try:
            return float(value)  # JSON numbers are doubles; beyond 2**53 a reader has rounded already
        except OverflowError:
            raise ValueError("number out of range for a double") from None
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite number cannot be canonicalized")
        if value.is_integer() and abs(value) < 2**53:
            return int(value)
        return value
    if isinstance(value, list):
        return [_normalize(v) for v in value]
    if isinstance(value, dict):
        return {k: _normalize(v) for k, v in value.items()}
    raise TypeError(f"not JSON: {type(value).__name__}")


def _utf16_key(key: str):
    return key.encode("utf-16-be")


def _dump(value) -> str:
    if isinstance(value, dict):
        items = sorted(value.items(), key=lambda kv: _utf16_key(kv[0]))
        return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + _dump(v) for k, v in items) + "}"
    if isinstance(value, list):
        return "[" + ",".join(_dump(v) for v in value) + "]"
    if isinstance(value, float):
        return _js_number(value)
    return json.dumps(value, ensure_ascii=False)


def canonical_bytes(value) -> bytes:
    return _dump(_normalize(value)).encode("utf-8")


def unsigned(doc: dict) -> dict:
    if not isinstance(doc, dict):
        raise TypeError("a Placerule document is a JSON object")
    return {k: v for k, v in doc.items() if k != "signature"}


def doc_hash(doc: dict) -> str:
    """sha256 over the canonical form of the document without its signature."""
    return "sha256:" + hashlib.sha256(canonical_bytes(unsigned(doc))).hexdigest()
