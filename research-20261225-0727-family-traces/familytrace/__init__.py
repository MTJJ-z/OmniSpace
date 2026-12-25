"""Minute-resolution, synthetic whole-home traces. Earlier experiments are read-only."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOUSEHOLD = ROOT.parent / "research-20261225-0648-household-realism"
ORIGINAL = ROOT.parent / "research-20261225-0311-wholehome-learning"
sys.path[:0] = [str(HOUSEHOLD), str(ORIGINAL)]

import realism  # noqa: E402
from homelearn.runtime import ROOT as BASE  # noqa: E402
from homelearn.runtime import read  # noqa: E402

if BASE != ORIGINAL or realism.ROOT != HOUSEHOLD:
    raise ImportError("Unexpected homelearn/realism installation")

PROTOCOL = read(ROOT / "protocol.json")
RUNS = ROOT / "runs"
