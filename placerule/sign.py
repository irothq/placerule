# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Ed25519 signature as detached JWS over the canonical document (SPEC section 7).

The signature proves that the holder of the key published exactly this document. Who owns
the key (owner, administrator, municipality) is not decided by Placerule 0.1.
"""

import base64
import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from .canon import canonical_bytes, doc_hash, unsigned


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64u_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def private_key_from_seed(seed: bytes) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(seed)


def public_jwk(key: Ed25519PrivateKey | Ed25519PublicKey) -> dict:
    pub = key.public_key() if isinstance(key, Ed25519PrivateKey) else key
    raw = pub.public_bytes(Encoding.Raw, PublicFormat.Raw)
    return {"kty": "OKP", "crv": "Ed25519", "x": b64u(raw)}


def _header(kid: str, signed_at: str) -> str:
    return b64u(json.dumps({"alg": "EdDSA", "kid": kid, "iat": signed_at}, separators=(",", ":"),
                           sort_keys=True).encode("utf-8"))


def sign(doc: dict, key: Ed25519PrivateKey, kid: str, signed_at: str) -> dict:
    """Return a copy of doc with a fresh signature block."""
    body = unsigned(doc)
    header = _header(kid, signed_at)
    signing_input = (header + "." + b64u(canonical_bytes(body))).encode("ascii")
    sig = key.sign(signing_input)
    out = dict(body)
    out["signature"] = {
        "alg": "EdDSA",
        "kid": kid,
        "public_key_jwk": public_jwk(key),
        "signed_at": signed_at,
        "doc_hash": doc_hash(body),
        "jws": header + ".." + b64u(sig),
    }
    return out


def verify(doc: dict) -> tuple[bool, str]:
    """Check the signature block. Returns (ok, reason). reason is one of
    'ok', 'hash_mismatch', 'header_mismatch', 'bad_signature', 'malformed'."""
    sig = doc.get("signature")
    if not isinstance(sig, dict):
        return False, "malformed"
    if sig.get("doc_hash") != doc_hash(doc):
        return False, "hash_mismatch"
    try:
        header_b64, empty, sig_b64 = sig["jws"].split(".")
        header = json.loads(b64u_decode(header_b64))
        pub = Ed25519PublicKey.from_public_bytes(b64u_decode(sig["public_key_jwk"]["x"]))
        signature = b64u_decode(sig_b64)  # bad padding or non-ASCII text: malformed, not a crash
    except (KeyError, ValueError, TypeError, AttributeError):
        return False, "malformed"
    if empty != "" or header != {"alg": "EdDSA", "kid": sig["kid"], "iat": sig["signed_at"]}:
        return False, "header_mismatch"
    signing_input = (header_b64 + "." + b64u(canonical_bytes(unsigned(doc)))).encode("ascii")
    try:
        pub.verify(signature, signing_input)
    except InvalidSignature:
        return False, "bad_signature"
    return True, "ok"
