"""Synthetic experiments. The upstream homelearn package is read only."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT.parent / "research-20261225-0311-wholehome-learning"
RUNS = ROOT / "runs"
EVIDENCE = ROOT / "evidence"

sys.path.insert(0, str(UPSTREAM))
