// SPDX-FileCopyrightText: 2026 irot
// SPDX-License-Identifier: Apache-2.0
// Node entry: stdin {docs: {name: doc|null}, queries: [{doc, expected_hash?, q}]} -> stdout {hashes, answers}.
const crypto = require("crypto");
const fs = require("fs");
const R = require("./placerule-reader.js");

const sha256hex = (text) => crypto.createHash("sha256").update(Buffer.from(text, "utf8")).digest("hex");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const hashes = {};
for (const [name, doc] of Object.entries(input.docs)) hashes[name] = doc ? R.docHash(doc, sha256hex) : null;
const answers = (input.queries || []).map(({ doc, expected_hash, q }) =>
  R.reader(input.docs[doc], { sha256hex, expectedHash: expected_hash }).ask(q));
process.stdout.write(JSON.stringify({ hashes, answers }));
