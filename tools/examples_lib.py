# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Builds the generated examples: signed documents and the invalid cases of the manifest.

Signing key: the secret key of RFC 8032, section 7.1, TEST 1. It is public on purpose:
examples must be reproducible by anyone. Never use it for a real Placerule.
"""

import copy
import json
import re
from pathlib import Path

from placerule.sign import private_key_from_seed, sign

ROOT = Path(__file__).resolve().parent.parent
VALID = ROOT / "examples" / "valid"
INVALID = ROOT / "examples" / "invalid"

RFC8032_TEST1_SEED = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
EXAMPLE_KID = "example-only:rfc8032-test-1"
EXAMPLE_SIGNED_AT = "2026-12-15T10:00:00+01:00"

SIGNED = {
    "pro-hotel-rhein-signed.json": "pro-hotel-rhein.json",
    "light-familie-de-signed.json": "light-familie-de.json",
}


def load(path: Path) -> dict:
    return json.loads(path.read_text("utf-8"))


LONE_SURROGATE = re.compile("[\ud800-\udfff]")


def dumps(doc: dict) -> str:
    text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    # A lone surrogate (case HR004) cannot be written as UTF-8; JSON can still spell it as an escape.
    return LONE_SURROGATE.sub(lambda m: "\\u%04x" % ord(m.group()), text)


def signed_documents() -> dict[str, dict]:
    key = private_key_from_seed(RFC8032_TEST1_SEED)
    return {name: sign(load(VALID / base), key, EXAMPLE_KID, EXAMPLE_SIGNED_AT) for name, base in SIGNED.items()}


def _parent(doc, pointer: str):
    parts = [p.replace("~1", "/").replace("~0", "~") for p in pointer.split("/")[1:]]
    node = doc
    for p in parts[:-1]:
        node = node[int(p)] if isinstance(node, list) else node[p]
    return node, parts[-1]


def apply_ops(doc: dict, ops: list[dict]) -> dict:
    out = copy.deepcopy(doc)
    for op in ops:
        if op["op"] == "x-flip-signature":
            head, sig = out["signature"]["jws"].split("..")
            flipped = ("A" if sig[0] != "A" else "B") + sig[1:]
            out["signature"]["jws"] = head + ".." + flipped
            continue
        if op["op"] == "x-nest":  # value nested `depth` objects deep, too long to write by hand
            value: dict = {}
            for _ in range(op["depth"] - 1):
                value = {"a": value}
            op = {"op": "add", "path": op["path"], "value": value}
        node, key = _parent(out, op["path"])
        if isinstance(node, list):
            if op["op"] == "add":
                node.append(op["value"]) if key == "-" else node.insert(int(key), op["value"])
            elif op["op"] == "replace":
                node[int(key)] = op["value"]
            elif op["op"] == "remove":
                del node[int(key)]
        else:
            if op["op"] in ("add", "replace"):
                if op["op"] == "replace" and key not in node:
                    raise KeyError(op["path"])
                node[key] = op["value"]
            elif op["op"] == "remove":
                del node[key]
    return out


def manifest() -> dict:
    return load(INVALID / "manifest.json")


def invalid_documents() -> dict[str, dict]:
    signed = signed_documents()
    out = {}
    for case in manifest()["cases"]:
        base = signed[case["base"]] if case["base"] in signed else load(VALID / case["base"])
        out[case["name"] + ".json"] = apply_ops(base, case["ops"])
    return out


def all_generated() -> dict[Path, str]:
    files = {VALID / name: dumps(doc) for name, doc in signed_documents().items()}
    files.update({INVALID / name: dumps(doc) for name, doc in invalid_documents().items()})
    return files
