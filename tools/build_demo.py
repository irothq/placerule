# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Build demo/index.html from demo/template.html, demo/nl.js and the zone keyword table.

One self-contained file: it opens from disk without a server and without network.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "demo" / "template.html"
OUT = ROOT / "demo" / "index.html"


def render() -> str:
    keywords = json.loads((ROOT / "placerule" / "schema" / "zone-keywords.json").read_text("utf-8"))["zone_types"]
    nl = (ROOT / "demo" / "nl.js").read_text("utf-8")
    html = TEMPLATE.read_text("utf-8")
    assert html.count("/*KEYWORDS*/") == 1 and html.count("/*NL_JS*/") == 1
    return html.replace("/*KEYWORDS*/", json.dumps(keywords, ensure_ascii=False)).replace("/*NL_JS*/", nl)


if __name__ == "__main__":
    OUT.write_text(render(), "utf-8")
    print(f"written {OUT}")
    sys.exit(0)
