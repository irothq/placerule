# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Regenerate what the door page tests compare against:

- placerule/doorassets/placerule-reader.js: the copy of js/placerule-reader.js the page embeds,
- examples/door/pro-hotel-rhein/: the door kit of the hotel example (page, document, NFC tag, QR label if segno is installed).

Run after changing js/placerule-reader.js, placerule/doorassets/ or the hotel example.
"""

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from placerule.door import build  # noqa: E402
from placerule.jsonio import loads  # noqa: E402

URL = "https://hotel.example/placerule/"


def main() -> None:
    shutil.copyfile(ROOT / "js" / "placerule-reader.js", ROOT / "placerule" / "doorassets" / "placerule-reader.js")
    source = (ROOT / "examples" / "valid" / "pro-hotel-rhein.json").read_bytes()
    out = ROOT / "examples" / "door" / "pro-hotel-rhein"
    shutil.rmtree(out, ignore_errors=True)
    result = build(loads(source), out, URL, source=source)
    print("written", out.relative_to(ROOT), result["files"])


if __name__ == "__main__":
    main()
