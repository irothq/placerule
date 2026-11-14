# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Write the generated example files. Run: .venv/bin/python tools/build_examples.py"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from examples_lib import all_generated  # noqa: E402

if __name__ == "__main__":
    files = all_generated()
    for path, text in files.items():
        path.write_text(text, "utf-8")
    print(f"{len(files)} files written")
