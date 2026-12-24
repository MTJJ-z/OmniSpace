"""Fixture scope and reproducible allocation. No trial outcomes."""

import random
from itertools import product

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
