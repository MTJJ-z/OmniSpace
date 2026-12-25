"""Deterministic, disjoint home sets. The reserved set is write/validate only."""

from dataclasses import dataclass
from pathlib import Path

from homelearn.runtime import Cohort, read, signature
from homelearn.storage import settings
from homelearn.world.house import sample_profile

from . import ROOT, UPSTREAM

PROTOCOL = read(ROOT / "protocol.json")
RUNS = ROOT / "runs"
YEAR = settings(str(UPSTREAM / "configs" / "year.json"))


@dataclass(frozen=True)
class Reserved(Cohort):
    def key(self, index: int):
        if not 0 <= index < self.homes:
            raise IndexError(index)
        return f"H{PROTOCOL['test_first_id'] + index:04d}"


TEST = Reserved(**PROTOCOL["test"])
PILOT = Cohort(**PROTOCOL["pilot"])


def evaluation():
    for i in range(1, YEAR.homes):
        p = sample_profile(YEAR.key(i), YEAR.seed_at(i), YEAR.days)
        if p.climate == "mixed":
            yield i


def fingerprints():
    def inventory(base: Path, names):
        return {name: signature((base / name).read_text(encoding="utf8")) for name in names}

    ours = ("__init__", "activities", "climate", "datasets", "world", "sampling", "bridge")
    original = (
        "channels",
        "contracts",
        "features/catalog",
        "ingest",
        "labels",
        "observations",
        "prepare",
        "runtime",
        "storage",
        "world/appliances",
        "world/calendar",
        "world/house",
        "world/plant",
        "world/resident",
        "world/rooms",
        "world/simulate",
    )
    return {
        "protocol": signature(PROTOCOL),
        "generator": signature(inventory(ROOT, [f"realism/{m}.py" for m in ours])),
        "substrate": signature(inventory(UPSTREAM, [f"homelearn/{m}.py" for m in original])),
        "year": signature(YEAR.info()),
    }
