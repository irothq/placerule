# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

VALID = ROOT / "examples" / "valid"
INVALID = ROOT / "examples" / "invalid"


def load(path: Path) -> dict:
    return json.loads(path.read_text("utf-8"))


@pytest.fixture
def hotel() -> dict:
    return load(VALID / "pro-hotel-rhein.json")


@pytest.fixture
def klinik() -> dict:
    return load(VALID / "pro-klinik-station.json")
