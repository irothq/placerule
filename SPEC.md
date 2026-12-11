# Placerule 0.1 — Specification (draft)

Status: draft of the reference implementation, 2026. Not published. Identifiers are English; human
labels may be in any language (`label: {"de": …, "en": …, "es": …}`).

A **Placerule** is a document published by whoever is in charge of a place (owner, administrator,
municipality). It says, for that place: which zones exist, what each class of machine may do in each
zone and under which condition, and who is responsible. Any robot or teleoperator can read it without
an account. The reader keeps the hash of the version it read.

Placerule does not cite or encode law, does not certify anything, does not keep custody of logs and
is not a contract between parties. It states the will of the place's owner.

## 1. Document

| Field | Required | Content |
|---|---|---|
| `@context` | yes | `https://irot.com/ns/placerule/0.1/context.jsonld` (or an array containing it) |
| `type` | yes | `"Placerule"` |
| `placerule_version` | yes | `"0.1"` |
| `id` | yes | Stable id of the place's document: `urn:…` or `https://…`. Does not change between revisions. |
| `revision` | yes | Integer ≥ 1. Increases with every published change. |
| `profile` | yes | `light` (home), `pro` (building), `city` (public space). §3 |
| `language` | yes | Two-letter language of free texts. |
| `valid_from`, `valid_until` | from: yes | RFC 3339 date-time **with offset**. `valid_until` is exclusive. |
| `publisher` | yes | `{role, organisation?, contact}`. `contact` is a mailbox, never a person's name. |
| `place` | yes | `{name, kind: home\|building\|campus\|public_space, address?, timezone}`; `timezone` is an IANA name and is used for all time conditions. |
| `map` | yes | `{kind: ifc\|roomplan\|plan\|wgs84, ref?, unit?: "m", levels?: [{level, label?, elevation_m?}]}` |
| `zones` | yes | At least one zone. §2 |
| `rules` | yes | Possibly empty list. §4 |
| `defaults` | yes | Effect (`allow`/`deny`) for **every** action. No action is left implicit. |
| `responsible` | yes | `{role, contact, escalation?: {role, contact}}` |
| `signature` | no | §6 |
| `x-…` | no | Extensions. Readers ignore what they do not know. |

Any other top-level field is an error.

## 2. Zones

`{zone_id, zone_type, polygon, level?, label?, ifc_global_id?, roomplan_id?, critical_objects?,
allowed_task_types?, forbidden_task_types?}`

- `zone_id`: stable string per document, `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`, e.g. `B1-OG2-R214`.
- `zone_type` (closed list, kept by Placerule, shared with Aufgabenblatt): `room, corridor, bathroom,
  kitchen, stairs, elevator, lobby, storage, outdoor, patient_room, treatment_room, office, bedroom,
  technical_room, reception, public_sidewalk`.
- `polygon`: ≥ 3 distinct points `[x, y]` in the map frame (metres) or `[lon, lat]` for `wgs84`. The
  ring may be open or closed; it must not intersect itself.
- `level`: must be declared in `map.levels`.
- `critical_objects[]`: `{kind, position, label?}` with `kind` in `switchboard, gas_valve, water_valve,
  first_aid, defibrillator, oxygen, fire_extinguisher, stairs_edge, medication, other`; the position
  lies inside the zone.
- `allowed_task_types[]` / `forbidden_task_types[]`: task ids of Aufgabenblatt (`AB-<DOMAIN>-<TASK>-<NN>`)
  or wildcards (`AB-*`, `AB-CLEAN-*`, `AB-CLEAN-BATH-*`), each either a string or `{pattern, condition}`.

## 3. Profiles

| Profile | Map | Other |
|---|---|---|
| `light` | `roomplan` or `plan` | at most 10 rules |
| `pro` | `ifc` or `plan` | `map.levels` declared; every zone has a `level` |
| `city` | `wgs84` | `place.kind` = `public_space`; coordinates in range. Same pattern as MDS Policy (geofence + rule). |

## 4. Rules

`{rule_id, agent, agent_filter?, zone, action, effect, absolute?, condition?, requirement?, label?}`

- `agent`: `*` or a class: `cleaning_robot, transport_robot, delivery_robot, care_robot, drone,
  teleoperator, humanoid, other`. `agent_filter: {manufacturer?, model?}` narrows a concrete class.
- `zone`: `*`, a `zone_id`, or `{zone_type}`.
- `action`: one or a list of `enter, traverse, stop, manipulate, record_video, record_audio, speak,
  charge, use_lift, open_door`.
- `effect`: `allow`, `deny`, or `require` (allowed only when `requirement` is met).
- `absolute: true` (only with `deny`): no other rule can override it.
- `condition` (all given parts must hold): `time {from, to, days?}` in the place's time zone, `to` may be
  `24:00`, windows may cross midnight (`22:00`–`06:00`); `days` names the day on which the window
  **starts**. `when_present[]` holds if any listed presence is reported; `when_absent[]` holds if none
  is. Presence values: `people, children, patients, guests, staff, residents`; `people` means any
  reported presence. `mode[]` holds if the
  reported mode is listed: `normal, night, guests, cleaning, emergency, closed`.
- `requirement`: `{escort?, announce?, speed_max_mps?, max_duration_min?, notify?}`.

### 4.1 Decision

A query is `{agent_class, zone_id, action, at, manufacturer?, model?, presence?, mode?, task_type?}`.
`at` is a date-time with offset. `presence` and `mode` may be **unknown** (omitted).

1. If `at` is outside `[valid_from, valid_until)`, the document does not apply → §5.
2. **Tasks** (only if `task_type` is given and the zone is known): a matching forbidden entry whose
   condition holds → `deny` (`task_forbidden`). If the zone has allowed entries and none matches with
   its condition holding → `deny` (`task_not_allowed`).
3. **Candidates**: rules whose agent, filter, zone and action match and whose condition holds.
   *Unknown is cautious*: an unknown presence or mode makes the condition of a `deny` or `require` rule
   hold and the condition of an `allow` rule fail. The same applies to task entries (forbidden:
   holds; allowed: fails). An unknown `zone_id` only matches `*` rules.
4. Any candidate with `absolute: true` → `deny` (first such rule in document order).
5. Otherwise the most **specific** candidates win. Specificity = 3 × zone score + agent score;
   zone: `zone_id` 2, `{zone_type}` 1, `*` 0; agent: class with filter 2, class 1, `*` 0.
6. Among equally specific candidates: `deny` beats `require` beats `allow`. Requirements of all winning
   `require` rules are merged strictly (escort/announce: any; speed and duration: minimum; notify: all).
7. No candidate → `defaults[action]` (`default`).
8. **Passing through** means being in the zone: for `traverse`, the decision for `enter` (same query) is
   taken first. An absolute `enter` ban also bans `traverse`. A `traverse` answer that only comes from
   the defaults becomes `deny` (`enter_denied`) when `enter` is denied. A rule that decides `traverse`
   explicitly (e.g. "deliveries may cross the lobby") keeps its effect.

The answer names the deciding rule (`rule_id`, or `null` for defaults), the reason, the requirements,
and `{id, revision, hash}` of the document.

## 5. Without a valid Placerule

No document, a document that does not validate, a hash that does not match the expected one, or a
date outside its validity: the reader answers `deny` for `record_video` and `record_audio` and
`unregulated` for all other actions (the robot's own configuration applies). Reason `no_valid_placerule`.

## 6. Canonical form, hash, signature

- **Canonical form**: RFC 8785 (JCS) for the subset Placerule uses: keys sorted by UTF-16 code units,
  no whitespace, UTF-8. Numbers are IEEE doubles written the way ECMAScript prints them (RFC 8785
  section 3.2.2.3): `5e-05` is `0.00005`, `1e-7` stays `1e-7`, `1e20` is `100000000000000000000`, `1e21`
  is `1e+21`, an integral value has no fraction, an integer above 2^53 is first rounded to its double.
  Non-finite numbers and integers beyond a double are rejected.
- **Strict JSON**: a document with a duplicate object key is refused (the last value would win silently,
  and two readers could then disagree about what the document says).
- **Hash**: `sha256:` + hex of SHA-256 over the canonical form of the document **without** `signature`.
  This is the value a reader logs and that Aufgabenblatt pins in `placerule_ref {uri, version, hash}`
  (`version` = `revision`).
- **Signature** (optional in 0.1): `{alg: "EdDSA", kid, public_key_jwk: {kty: OKP, crv: Ed25519, x},
  signed_at, doc_hash, jws}`. `jws` is a detached JWS (`header..signature`): protected header
  `{"alg":"EdDSA","iat":signed_at,"kid":kid}`, payload = canonical form of the document without
  `signature`. Who may own the key (owner, administrator, EUDI wallet later) is not fixed by 0.1; a
  reader that pins a key does so out of band.

## 7. Validation codes

`HR001` schema · `HR002` NaN, Infinity or an integer beyond a double anywhere · `HR003` nesting deeper than
32 levels · `HR004` string with a lone surrogate (not valid Unicode), in a value or a key ·
`HR101` duplicate zone_id · `HR102` unknown zone in rule · `HR103` < 3 distinct points ·
`HR104` self-intersecting polygon · `HR105` duplicate rule_id · `HR107` valid_until not after valid_from ·
`HR108` empty time window · `HR109` unreadable date-time · `HR110` unknown time zone · `HR111` task both
allowed and forbidden · `HR112` require without requirement · `HR113` requirement without require ·
`HR114` absolute without deny · `HR115` agent_filter on `*` · `HR116` presence in when_present and
when_absent · `HR117` contradictory rules (same scope and condition, different effect) · `HR118` light
with > 10 rules · `HR119` profile does not match map/place · `HR120` WGS84 out of range · `HR121`
critical object outside its zone · `HR122` undeclared level · `HR123` signature hash mismatch ·
`HR124` signature does not verify · `HR125` duplicate ifc_global_id.
Warnings (document stays valid): `W106` zone_type selector matches no zone · `W201` recording allowed by default.

**Limits** (a reader may refuse anything larger): 5 000 zones, 2 000 rules, 500 points per polygon, 200 levels,
100 critical objects and 100 task entries per zone, 32 levels of nesting, 2 MB per document (§8).
Structural checks (`HR002`, `HR003`, `HR004`) run before anything else touches the document.
`HR117` is reported once per rule that contradicts an earlier one (the first earlier rule it contradicts).

**Queries** must use the closed vocabularies (agent class, action, presence, mode), a `zone_id` of 1–200
characters and, for `task_type`, a concrete Aufgabenblatt id (no wildcard). A reader refuses anything else
instead of guessing.

## 8. Discovery

A reader looks for the document in this order:

1. **Known URL**: given by the operator, or `https://<host>/.well-known/placerule.json` of the building's domain.
2. **QR code** at the door and on each floor.
3. **NFC tag** (NDEF message with one URI record, NFC Forum URI RTD, prefix codes 0x01–0x04).
4. Matter: not in 0.1 (possible future attribute; contribution to CSA).

QR and NFC carry the same **payload**: the document URL plus a fragment with the expected hash,
`https://hotel.example/.well-known/placerule.json#hr-hash=sha256:<64 hex>`. The fragment never reaches the
server and a phone camera simply opens the URL. A reader that finds a different hash, cannot reach the
URL, or gets something that does not validate answers as in §5. Remote documents are fetched over
`https` (plain `http` only to `localhost`), at most 2 MB, within a total time limit (a server that
sends a byte at a time is cut off). A redirect is followed only if its target is allowed by the same
rule: `https` to `http` or to another scheme is refused. A reader that takes the source from a QR
code or an NFC tag (anyone can write one) must not read local files from it. An NFC record is one
URI record; chunked records are not read. For a public space (`city`) the municipality
publishes the same document at a URL of its own, like an MDS Policy feed.

**Door page.** The URL on the label may be the address of a web page for people instead of the JSON
document: a page that names the document with `<link rel="placerule" type="application/ld+json" href="placerule.json">`.
A reader that gets HTML (the body starts with `<`) takes the first such link of the page (not one inside a
comment or a script) and fetches it **once**: on the same origin (same scheme and host, `https` or `http` to
`localhost`) for a page that came over the network, a file in the same folder for a page on disk. Any other
target is refused (`door_link_refused`), a page without the link is `no_placerule_link`, and the target
being a page again is `not_json`. The expected hash of the payload applies to the document found, not to the
page. A door page shows the document to people (zone by zone for a machine class, time and presence, on the
plan, as a table of rules) and compares the document it carries with the hash in the address and with the
file robots read; it must treat the document as untrusted text. The reference page is produced by
`placerule door`.

## 9. Relation to Aufgabenblatt

Placerule owns zones, agent classes and place actions. Aufgabenblatt owns task types and "done and how it
is checked". Each references the other; neither copies the other's content.
