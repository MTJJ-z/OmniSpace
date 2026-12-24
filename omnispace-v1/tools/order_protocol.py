"""Fixture scope, reproducible allocation and source fingerprints. No trial outcomes."""

import hashlib
import random
from itertools import product
from pathlib import Path

from .bed_trial.gate import ORDERED

PROFILES = ("same", "late", "fresh", "echo", "recovered", "before", "moved", "restored")
ORDER_SEED = 19702


def schedule(rounds):
    rng = random.Random(ORDER_SEED)
    for cycle in range(1, rounds + 1):
        pairs = list(product(ORDERED, PROFILES))
        rng.shuffle(pairs)
        for key, profile in pairs:
            yield cycle, key, profile


def source_digest():
    folder = Path(__file__).parent / "bed_trial"
    return {
        name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
        for name in ("__init__.py", "gate.py")
    }
