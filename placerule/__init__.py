# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""Placerule 0.1 reference implementation: the rules of a place, readable by any robot."""

__version__ = "0.1.0"

from .canon import canonical_bytes, doc_hash  # noqa: E402,F401
from .validate import Report, validate  # noqa: E402,F401
