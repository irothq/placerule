// SPDX-FileCopyrightText: 2026 irot
// SPDX-License-Identifier: Apache-2.0
// Node entry for tests: reads {input} JSON on stdin, writes {doc, unparsed, too_many_rules} JSON.
const fs = require("fs");
const path = require("path");
const NL = require("./nl.js");

const keywords = JSON.parse(
  fs.readFileSync(path.join(__dirname, "..", "placerule", "schema", "zone-keywords.json"), "utf8"),
).zone_types;
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const mode = process.argv[2] || "document";
if (mode === "sentence") {
  process.stdout.write(JSON.stringify(NL.parseSentence(input.sentence, input.rooms || [], keywords)));
} else {
  process.stdout.write(JSON.stringify(NL.buildDocument(input, keywords)));
}
