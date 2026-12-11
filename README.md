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
| `placerule door FILE -o DIR [--url URL] [--lang en\|de\|es\|fr]` | the door kit: a page that shows the rules of the place to people, the document, a QR label and an NFC tag |
| `placerule simulate FILE SCENARIO [-o REPORT] [--trace FILE] [--naive]` | robots in a grid world for a day, audited against the document (no ROS, no hardware) |

## What is where

| Path | Content |
|---|---|
| `placerule/schema/` | JSON Schema 2020-12, JSON-LD context, zone keyword list (de/en/es) |
| `placerule/` | validator, decision engine, canonical form and signature, IFC import, discovery, ROS bridge |
| `ros/placerule_ros/` | ROS 2 package (ament_python): Nav2 keepout and speed filter masks, sensor policy, read line |
| `js/placerule-reader.js` | independent reader in JavaScript, written from the SPEC only (hash and decisions, no validation) |
| `demo/index.html` | Placerule Light demo: draw rooms, write rules as sentences (de/en/es), get a document; works offline |
| `examples/` | 13 valid and 34 invalid documents, 111 hand-written decisions, IFC sample building, 2 simulation scenarios, a door kit |
| `corpus/` | two conformance corpora in the Prüfstand case format (decisions: 111 cases; validation: 47 cases) |
| `tools/` | generators for everything derived (examples, IFC sample, demo page, corpora) |

## The door page

```bash
.venv/bin/placerule door examples/valid/pro-hotel-rhein.json --url https://hotel.example/placerule/ -o /tmp/placerule-door
```

Writes a folder to put on any static web server: `index.html` (one self-contained page, no external
resource, a Content-Security-Policy pinned to its own script and style), `placerule.json` (what a robot
fetches), `label.svg` (the QR code, needs `placerule[qr]`) and `tag.ndef` (the NFC tag). The QR code opens
the page; the page shows the rules of the place in four languages (en, de, es, fr): which machine class may do
what in each zone at a chosen time and presence, the plan, and a table of every rule in words. It checks the
document it carries against the hash printed on the label (`#hr-hash=` in the address) and against
`placerule.json`, so a swapped page or file shows. A robot given the same address follows the page's
`<link rel="placerule">` to the document ([SPEC.md](SPEC.md) section 8). The document is shown as text only,
never as markup. An example is in `examples/door/pro-hotel-rhein/`.

## Simulation without hardware

```bash
.venv/bin/placerule simulate examples/valid/pro-hotel-rhein.json examples/sim/hotel-eg-evening.json
```

Robots move through a day in a grid world that uses the same keep-out and speed masks the ROS 2 node
publishes. They plan on the masks, wait for a zone that opens later, leave a zone that closes under them
and switch the camera off where the policy says so. An **auditor** then asks the decision engine at every
step, not the masks, whether the robot obeyed: it reports `entered_denied_zone`, `stayed_in_denied_zone`,
`too_fast` and `recording_denied_zone`. `--naive` runs the same robots ignoring Placerule and shows what
would have happened. Exit code 0 means no violation. The scenario format is checked on load
(`placerule/sim.py`); the simulation finds adapter mistakes: it is how the speed mask that rounded a
0.33 m/s limit up to 0.35 m/s, and the stale mask after a rule change, were found.

The ROS 2 node answers questions on `placerule/ask` (`{"zone": "H1-EG-KUECHE", "action": "enter"}`) on
`placerule/answer`, and builds its masks with a look-ahead (`lookahead_sec`) so they stay safe until the next
refresh.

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
