# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Command line: placerule validate | ask | hash | sign | keygen (and B3/B5 commands)."""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding, NoEncryption, PrivateFormat, load_pem_private_key)

from .canon import doc_hash
from .decide import Engine, make_query
from .discovery import MAX_BYTES
from .jsonio import loads
from .sign import sign
from .validate import validate

EXIT_OK, EXIT_INVALID, EXIT_USAGE = 0, 1, 2


def _load(path: str):
    try:
        if Path(path).stat().st_size > MAX_BYTES:
            raise SystemExit(f"placerule: {path} is too large (limit {MAX_BYTES // 1024 // 1024} MB, SPEC 7)")
        return loads(Path(path).read_text("utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"placerule: file not found: {path}")
    except RecursionError:
        raise SystemExit(f"placerule: not JSON: {path}: nested too deeply")
    except ValueError as e:  # JSON syntax, invalid UTF-8, or a duplicate key
        raise SystemExit(f"placerule: not JSON: {path}: {e}")
    except OSError as e:
        raise SystemExit(f"placerule: cannot read {path}: {e.strerror or type(e).__name__}")


def _print_json(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_validate(args) -> int:
    worst = EXIT_OK
    results = []
    for path in args.files:
        doc = _load(path)
        rep = validate(doc)
        results.append({"file": path, "valid": rep.ok, "hash": doc_hash(doc) if rep.ok else None,
                        "errors": [i.as_dict() for i in rep.errors], "warnings": [i.as_dict() for i in rep.warnings]})
        if not rep.ok:
            worst = EXIT_INVALID
    if args.json:
        _print_json(results if len(results) > 1 else results[0])
    else:
        for r in results:
            state = "OK" if r["valid"] else "INVALID"
            print(f"{state} {r['file']} ({len(r['errors'])} errors, {len(r['warnings'])} warnings)")
            for i in r["errors"] + r["warnings"]:
                print(f"  {i['code']} {i['path'] or '/'} {i['message']}")
    return worst


def cmd_ask(args) -> int:
    doc = _load(args.file)
    if not isinstance(doc, dict):  # `null` or a list is a broken document, not a missing one
        doc = {}
    q = {"agent": args.agent, "zone": args.zone, "action": args.action,
         "at": args.at or datetime.now().astimezone().isoformat(timespec="seconds")}
    if args.presence is not None:
        q["presence"] = [] if args.presence in ("", "none") else args.presence.split(",")
    for key in ("mode", "task", "manufacturer", "model"):
        if getattr(args, key) is not None:
            q[key] = getattr(args, key)
    try:
        query = make_query(q)
    except ValueError as e:
        print(f"placerule: {e}", file=sys.stderr)
        return EXIT_USAGE
    _print_json(Engine(doc, expected_hash=args.expect_hash).ask(query))
    return EXIT_OK


def cmd_hash(args) -> int:
    doc = _load(args.file)
    try:
        print(doc_hash(doc))
    except (ValueError, TypeError, RecursionError) as e:
        print(f"placerule: no canonical form: {type(e).__name__}: {e}", file=sys.stderr)
        return EXIT_INVALID
    return EXIT_OK


def cmd_sign(args) -> int:
    doc = _load(args.file)
    try:
        key = load_pem_private_key(Path(args.key).read_bytes(), password=None)
    except OSError as e:
        print(f"placerule: cannot read key {args.key}: {e.strerror or type(e).__name__}", file=sys.stderr)
        return EXIT_USAGE
    except (ValueError, TypeError, UnsupportedAlgorithm):
        print(f"placerule: {args.key} is not a usable private key (unencrypted PEM, PKCS8, Ed25519)", file=sys.stderr)
        return EXIT_USAGE
    if not isinstance(key, Ed25519PrivateKey):
        print("placerule: key is not Ed25519", file=sys.stderr)
        return EXIT_USAGE
    signed_at = args.signed_at or datetime.now().astimezone().isoformat(timespec="seconds")
    out = sign(doc, key, args.kid, signed_at)
    rep = validate(out)
    if not rep.ok:
        print("placerule: refusing to sign an invalid document", file=sys.stderr)
        for i in rep.errors:
            print(f"  {i.code} {i.path or '/'} {i.message}", file=sys.stderr)
        return EXIT_INVALID
    try:
        Path(args.output).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", "utf-8")
    except OSError as e:
        print(f"placerule: cannot write {args.output}: {e.strerror or type(e).__name__}", file=sys.stderr)
        return EXIT_USAGE
    print(out["signature"]["doc_hash"])
    return EXIT_OK


def cmd_keygen(args) -> int:
    path = Path(args.output)
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    try:
        # Created with mode 0600 from the start (and never over an existing file): there is no
        # moment in which the private key is readable by others.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print(f"placerule: {path} exists, not overwritten", file=sys.stderr)
        return EXIT_USAGE
    except OSError as e:
        print(f"placerule: cannot write {path}: {e.strerror or type(e).__name__}", file=sys.stderr)
        return EXIT_USAGE
    with os.fdopen(fd, "wb") as fh:
        fh.write(pem)
    print(f"private key written to {path} (keep it out of git)")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="placerule", description="Placerule 0.1 reference tools")
    sub = p.add_subparsers(dest="command", required=True)

    v = sub.add_parser("validate", help="validate one or more documents")
    v.add_argument("files", nargs="+")
    v.add_argument("--json", action="store_true")
    v.set_defaults(func=cmd_validate)

    a = sub.add_parser("ask", help="ask what an agent may do in a zone")
    a.add_argument("file")
    a.add_argument("--agent", required=True)
    a.add_argument("--zone", required=True)
    a.add_argument("--action", required=True)
    a.add_argument("--at", help="date-time with offset; default: now")
    a.add_argument("--presence", help="comma list (people,children,...); 'none' = nobody; omit = unknown")
    a.add_argument("--mode", help="omit = unknown")
    a.add_argument("--task", help="Aufgabenblatt task id")
    a.add_argument("--manufacturer")
    a.add_argument("--model")
    a.add_argument("--expect-hash", help="answer as without Placerule unless the document has this hash")
    a.set_defaults(func=cmd_ask)

    h = sub.add_parser("hash", help="print the document hash (sha256 of the canonical form, without signature)")
    h.add_argument("file")
    h.set_defaults(func=cmd_hash)

    s = sub.add_parser("sign", help="sign a document with an Ed25519 key (PEM, PKCS8)")
    s.add_argument("file")
    s.add_argument("--key", required=True)
    s.add_argument("--kid", required=True)
    s.add_argument("--signed-at")
    s.add_argument("-o", "--output", required=True)
    s.set_defaults(func=cmd_sign)

    k = sub.add_parser("keygen", help="create an Ed25519 private key (PEM)")
    k.add_argument("-o", "--output", required=True)
    k.set_defaults(func=cmd_keygen)

    fi = sub.add_parser("from-ifc", help="build a Placerule-Pro document from IfcSpace footprints")
    fi.add_argument("ifc")
    fi.add_argument("--meta", required=True, help="JSON with id, revision, place, publisher, rules, ...")
    fi.add_argument("--prefix", default="B1", help="building prefix of zone ids (default B1)")
    fi.add_argument("--ref", help="map.ref to write (default: the IFC path as given)")
    fi.add_argument("-o", "--output", required=True)
    fi.set_defaults(func=cmd_from_ifc)

    ic = sub.add_parser("ifc-check", help="round trip: every IfcSpace has a zone and every linked zone a space")
    ic.add_argument("file")
    ic.add_argument("ifc")
    ic.set_defaults(func=cmd_ifc_check)

    qr = sub.add_parser("qr", help="QR label (SVG) with the document URL and its hash")
    qr.add_argument("file", help="the document that will be published at --url")
    qr.add_argument("--url", required=True)
    qr.add_argument("-o", "--output", required=True)
    qr.set_defaults(func=cmd_qr)

    nd = sub.add_parser("ndef", help="NFC tag content (NDEF URI record) with the document URL and its hash")
    nd.add_argument("file")
    nd.add_argument("--url", required=True)
    nd.add_argument("-o", "--output", required=True, help="binary NDEF message")
    nd.set_defaults(func=cmd_ndef)

    dr = sub.add_parser("door", help="the door kit: a page that shows the rules of the place, the document, a QR label and an NFC tag")
    dr.add_argument("file", help="the Placerule document")
    dr.add_argument("-o", "--output", required=True, help="folder to write (put it on any static web server)")
    dr.add_argument("--url", help="where the folder will be served; with it the QR label and the NFC tag are written")
    dr.add_argument("--lang", choices=["en", "de", "es", "fr"], help="language the page opens in (default: the document's)")
    dr.set_defaults(func=cmd_door)

    sm = sub.add_parser("simulate", help="run robots through a day in a grid world and audit them against the document")
    sm.add_argument("file", help="the Placerule document")
    sm.add_argument("scenario", help="scenario JSON: grid, start, robots and their missions")
    sm.add_argument("-o", "--output", help="write the full report (JSON)")
    sm.add_argument("--trace", help="write every step as JSON lines")
    sm.add_argument("--naive", action="store_true", help="robots ignore masks and sensor policy: what happens without Placerule")
    sm.set_defaults(func=cmd_simulate)

    di = sub.add_parser("discover", help="resolve a URL, path, QR payload or NDEF file and report what a robot would load")
    di.add_argument("payload", nargs="?")
    di.add_argument("--ndef", help="read the payload from a binary NDEF file")
    di.set_defaults(func=cmd_discover)
    return p


def _payload_for(args) -> str:
    """Payload for a label. ValueError (bad URL) is a usage error; an invalid document ends the run."""
    from .discovery import check_label_url, make_payload
    check_label_url(args.url)
    doc = _load(args.file)
    rep = validate(doc)
    if not rep.ok:
        raise SystemExit(f"placerule: {args.file} is not valid; no label for an invalid document")
    return make_payload(args.url, doc_hash(doc))


def cmd_qr(args) -> int:
    from .discovery import qr_svg
    try:
        payload = _payload_for(args)
        try:
            info = qr_svg(payload, args.output)
        except ValueError:  # segno: data overflow
            print(f"placerule: the payload is too long for a QR code ({len(payload)} characters); "
                  "use a shorter URL", file=sys.stderr)
            return EXIT_USAGE
    except ValueError as e:
        print(f"placerule: {e}", file=sys.stderr)
        return EXIT_USAGE
    except OSError as e:
        print(f"placerule: cannot write {args.output}: {e.strerror or type(e).__name__}", file=sys.stderr)
        return EXIT_USAGE
    _print_json({"payload": payload, "output": args.output, **info})
    return EXIT_OK


def cmd_ndef(args) -> int:
    from .discovery import ndef_uri_record
    try:
        payload = _payload_for(args)
        data = ndef_uri_record(payload)
        Path(args.output).write_bytes(data)
    except ValueError as e:
        print(f"placerule: {e}", file=sys.stderr)
        return EXIT_USAGE
    except OSError as e:
        print(f"placerule: cannot write {args.output}: {e.strerror or type(e).__name__}", file=sys.stderr)
        return EXIT_USAGE
    _print_json({"payload": payload, "output": args.output, "bytes": len(data)})
    return EXIT_OK


def cmd_discover(args) -> int:
    from .discovery import discover
    if args.ndef:
        try:
            payload = Path(args.ndef).read_bytes()
        except OSError as e:
            print(f"placerule: cannot read {args.ndef}: {e.strerror or type(e).__name__}", file=sys.stderr)
            return EXIT_USAGE
    elif args.payload:
        payload = args.payload
    else:
        print("placerule: give a payload or --ndef", file=sys.stderr)
        return EXIT_USAGE
    try:
        _engine, info = discover(payload)
    except ValueError as e:
        print(f"placerule: {e}", file=sys.stderr)
        return EXIT_USAGE
    _print_json(info)
    return EXIT_OK if info["valid"] else EXIT_INVALID


def cmd_from_ifc(args) -> int:
    from .ifc import from_ifc
    try:
        doc, notes = from_ifc(args.ifc, _load(args.meta), prefix=args.prefix, ref=args.ref)
    except (ValueError, RuntimeError) as e:
        print(f"placerule: {e}", file=sys.stderr)
        return EXIT_USAGE
    rep = validate(doc)
    try:
        Path(args.output).write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", "utf-8")
    except OSError as e:
        print(f"placerule: cannot write {args.output}: {e.strerror or type(e).__name__}", file=sys.stderr)
        return EXIT_USAGE
    _print_json({"output": args.output, "zones": len(doc["zones"]), "valid": rep.ok, "notes": notes,
                 "errors": [i.as_dict() for i in rep.errors]})
    return EXIT_OK if rep.ok else EXIT_INVALID


def cmd_ifc_check(args) -> int:
    from .ifc import ifc_check
    try:
        result = ifc_check(_load(args.file), args.ifc)
    except (ValueError, RuntimeError) as e:
        print(f"placerule: {e}", file=sys.stderr)
        return EXIT_USAGE
    _print_json(result)
    return EXIT_OK if not result["spaces_without_zone"] and not result["zones_without_space"] else EXIT_INVALID


def cmd_door(args) -> int:
    from .door import build
    doc = _load(args.file)
    rep = validate(doc)
    if not rep.ok:
        print(f"placerule: {args.file} is not valid ({', '.join(rep.codes())}); no door page for an invalid document",
              file=sys.stderr)
        return EXIT_INVALID
    try:
        result = build(doc, args.output, args.url, args.lang, source=Path(args.file).read_bytes())
    except ValueError as e:
        print(f"placerule: {e}", file=sys.stderr)
        return EXIT_USAGE
    except OSError as e:
        print(f"placerule: cannot write {args.output}: {e.strerror or type(e).__name__}", file=sys.stderr)
        return EXIT_USAGE
    _print_json(result)
    return EXIT_OK


def cmd_simulate(args) -> int:
    from .sim import load_scenario, simulate, write_trace
    doc = _load(args.file)
    engine = Engine(doc)
    if not engine.valid:
        print(f"placerule: {args.file} is not valid ({engine.problem}); nothing to simulate", file=sys.stderr)
        return EXIT_INVALID
    try:
        scenario = load_scenario(args.scenario, doc)
    except (ValueError, OSError) as e:
        print(f"placerule: scenario {args.scenario}: {e}", file=sys.stderr)
        return EXIT_USAGE
    trace = [] if args.trace else None
    report = simulate(engine, scenario, naive=args.naive, trace=trace)
    try:
        if args.output:
            Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf-8")
        if args.trace:
            write_trace(args.trace, trace)
    except OSError as e:
        print(f"placerule: cannot write: {e.strerror or type(e).__name__}", file=sys.stderr)
        return EXIT_USAGE
    _print_json({"summary": report["summary"], "robots": [{k: r[k] for k in ("id", "agent", "distance_m", "evacuations",
                 "violation_count")} | {"missions": [m["status"] for m in r["missions"]]} for r in report["robots"]],
                 "violations": report["violations"][:10]})
    return EXIT_OK if report["summary"]["ok"] else EXIT_INVALID


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
