# irot Placerule 0.1 — reference implementation (draft)

A **Placerule** is the rules of a place for robots: published by whoever is in charge of the place
(owner, building operator, municipality), readable by any robot or teleoperator without an account.
Which zones exist, what each class of machine may do there, under which condition, and who is
responsible. The reader keeps the hash of the version it read. Specification: [SPEC.md](SPEC.md).

Status: draft 0.1. The namespace `https://irot.com/ns/placerule/0.1/` is not served yet; the
context ships inside the package (`placerule/schema/`).

## Quick start

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[ifc,qr,jsonld,test]'
```

```bash
.venv/bin/placerule validate examples/valid/pro-hotel-rhein.json
```

```bash
.venv/bin/placerule ask examples/valid/pro-hotel-rhein.json --agent transport_robot --zone H1-EG-KUECHE --action enter --at 2027-03-10T23:30:00+01:00
```

The answer names the effect (`allow`, `deny`, `require` with requirements, or `unregulated` without a
valid document), the deciding rule, the reason and `{id, revision, hash}` of the document.
Omitted `--presence` / `--mode` mean *unknown*, and unknown is cautious (SPEC 4.1).

| Command | What it does |
|---|---|
| `placerule validate FILE...` | schema + semantic rules, codes `HR001`–`HR125`, warnings `W106`, `W201` (SPEC 7) |
| `placerule ask FILE --agent --zone --action [--at --presence --mode --task --manufacturer --model --expect-hash]` | one decision |
| `placerule hash FILE` | `sha256:` over the canonical form without signature (SPEC 6) |
| `placerule keygen -o key.pem` / `placerule sign FILE --key --kid -o OUT` | Ed25519 signature, detached JWS |
| `placerule from-ifc MODEL.ifc --meta META.json -o OUT` / `placerule ifc-check FILE MODEL.ifc` | zones from IfcSpace footprints, round-trip check |
| `placerule qr FILE --url URL -o label.svg` / `placerule ndef FILE --url URL -o tag.ndef` | door label and NFC tag with `URL#hr-hash=sha256:…` (SPEC 8) |
| `placerule discover PAYLOAD` | what a robot would load from a URL, path, QR payload or `--ndef` file |

## What is where

| Path | Content |
|---|---|
| `placerule/schema/` | JSON Schema 2020-12, JSON-LD context, zone keyword list (de/en/es) |
| `placerule/` | validator, decision engine, canonical form and signature, IFC import, discovery, ROS bridge |
| `ros/placerule_ros/` | ROS 2 package (ament_python): Nav2 keepout and speed filter masks, sensor policy, read line |
| `js/placerule-reader.js` | independent reader in JavaScript, written from the SPEC only (hash and decisions, no validation) |
| `demo/index.html` | Placerule Light demo: draw rooms, write rules as sentences (de/en/es), get a document; works offline |
| `examples/` | 13 valid and 34 invalid documents, 111 hand-written decisions, IFC sample building |
| `corpus/` | two conformance corpora in the Prüfstand case format (decisions: 111 cases; validation: 47 cases) |
| `tools/` | generators for everything derived (examples, IFC sample, demo page, corpora) |

## Conformance

An implementation is conformant to 0.1 when it passes both corpora with the Prüfstand runner:

```bash
pruefstand pruefe corpus/placerule --adapter lokal --ziel placerule.corpus:antwort --mindeststatus entwurf
```

```bash
pruefstand pruefe corpus/placerule-validierung --adapter lokal --ziel placerule.corpus:validierung --mindeststatus entwurf
```

Other languages use the runner's `cli`, `http` or `mcp` adapter. All cases are status `entwurf`
(written once, not yet reviewed by a second person).

## Tests

```bash
.venv/bin/python -m pytest -q
```

Node 22 is needed for the demo and the JavaScript reader. Nothing in this repository needs a network.

## Not verified yet

- No run on a real ROS 2 / Nav2 / Gazebo installation (the node is tested against stand-in modules).
- The Open-RMF export is provisional until open-rmf/rmf_site PR 452 is merged.
- The QR label has not been read by a scanner.

The JSON-LD context is checked with pyld (JSON-LD 1.1): every example expands without losing a field
and normalises to RDF (URDNA2015).

## Licence

- Code (Python package, JavaScript reader, ROS 2 package, demo, tools, tests): [Apache-2.0](LICENSES/Apache-2.0.txt).
- Specification, JSON Schema, JSON-LD context, zone keyword list, corpora, examples and documentation:
  [CC BY 4.0](LICENSES/CC-BY-4.0.txt).

Each source file carries an SPDX header; [REUSE.toml](REUSE.toml) assigns the rest.

irot
