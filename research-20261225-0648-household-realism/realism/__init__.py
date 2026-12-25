"""Synthetic evenings. Import the checked-out, read-only homelearn substrate."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT.parent / "research-20261225-0311-wholehome-learning"
sys.path.insert(0, str(UPSTREAM))

from homelearn.runtime import ROOT as IMPORTED  # noqa: E402
from homelearn.runtime import configure  # noqa: E402

if IMPORTED != UPSTREAM:
    raise ImportError(IMPORTED)
configure()
