"""Run one isolated service instance per household. Materialize full traces and verifier results."""

import argparse
import gzip
import json
import time
import warnings
from dataclasses import asdict, dataclass

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

import numpy as np

from homelearn.batch import process, single_writer
from homelearn.runtime import (
    ROOT,
    encode,
    environment,
    read,
    save,
    seed_for,
    signature,
    source_signature,
    writing,
)
from homelearn.sandbox.replay import Household, replay
from homelearn.sandbox.verify import score
from homelearn.service.engine import Service
from homelearn.service.policy import Builder
from homelearn.service.types import Gate
from homelearn.storage import intact, inventory, settings

SOURCES = (
    "loop.py",
    "service",
    "sandbox",
    "features",
    "models",
    "world",
    "contracts.py",
    "observations.py",
    "runtime.py",
)


@dataclass(frozen=True)
class Experiment:
    name: str
    algorithm: str
    limit: int
    book: str
    gate: Gate

    @classmethod
    def load(cls, name):
        raw = read(ROOT / "configs" / "loops.json")[name]
        gate = Gate(**raw.pop("gate", {}))
        book = raw.pop("book", "core")
        return cls(name, **raw, gate=gate, book=book)

    def panel(self, cohort):
        rng = np.random.default_rng(seed_for("study-panel", cohort.seed))
        return rng.permutation(cohort.homes)[: self.limit].tolist()

    def path(self, cohort):
        return cohort.path / "loops" / self.name


def read_trace(base, key):
    with gzip.open(base / "traces" / (key + ".json.gz"), "rt", encoding="utf8") as fd:
        return json.load(fd)


def run_house(house, plan):
    agent = Service(house.profile.home.id, Builder(plan.algorithm, plan.book), plan.gate)
    with warnings.catch_warnings(record=True) as notifications:
        warnings.simplefilter("always")
        days, power = replay(house, agent)
    report = score(house, agent, days)
    trace = {
        "home": agent.household,
        "days": days,
        "journal": agent.journal,
        "versions": [asdict(v) for v in agent.versions],
        "interventions": power,
    }
    report["warnings"] = sorted(
        set(w.category.__name__ + ": " + str(w.message)[:140] for w in notifications)
    )
    return report, trace


def one(job):
    cohort, plan, index, uid = job
    key = cohort.key(index)
    base = plan.path(cohort)
    marker = base / "reports" / (key + ".json")
    if marker.is_file():
        prev = read(marker)
        if prev["id"] == uid and intact(base, prev["files"]):
            return prev, True
    for area in ("generation", "examples"):
        record = read(cohort.path / area / (key + ".json"))
        if not intact(cohort.path, record["files"]):
            raise ValueError(f"damaged {area} {key}")
    house = Household.load(cohort, index)
    report, trace = run_house(house, plan)
    output = base / "traces" / (key + ".json.gz")
    with writing(output) as tmp:
        tmp.write_bytes(gzip.compress(encode(trace).encode(), compresslevel=4, mtime=0))
    rec = {"id": uid, "key": key, "files": inventory(base, [output]), **report}
    save(marker, rec)
    return rec, False


def run(cohort, plan, workers=2):
    if cohort.partition == "blind":
        from homelearn.freeze import check_seal

        check_seal(cohort)
    base = plan.path(cohort)
    data = read(cohort.path / "examples.json")
    if cohort.info() != data["config"]:
        raise ValueError("configuration mismatch")
    source = source_signature(*SOURCES)
    panel = plan.panel(cohort)
    definition = {
        "cohort": cohort.info(),
        "data": data["dataset"],
        "examples": data["content"],
        "plan": asdict(plan),
        "features": signature(read(ROOT / "configs" / "recipes.json")),
        "source": source,
        "panel": [cohort.key(i) for i in panel],
    }
    uid = signature(definition)
    with single_writer(base):
        path = base / "definition.json"
        if path.exists() and read(path) != definition:
            raise RuntimeError("use a new plan name when changing a completed experiment")
        save(path, definition)
        start = time.monotonic()
        print(cohort.name, plan.name, len(panel), uid[:12], flush=True)
        records = []
        cached = 0
        for rec, skip in process(one, ((cohort, plan, i, uid) for i in panel), workers):
            cached += skip
            records.append(signature(rec))
        if source_signature(*SOURCES) != source:
            raise RuntimeError("policy or environment changed during replay")
        save(
            base / "finished.json",
            {
                "id": uid,
                "homes": len(records),
                "result": signature(records),
                "environment": environment(),
            },
        )
        print(
            plan.name,
            len(records),
            "verified",
            cached,
            "cached",
            round(time.monotonic() - start, 1),
            "seconds",
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort")
    parser.add_argument("plans", nargs="+")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    for name in args.plans:
        run(settings(args.cohort), Experiment.load(name), args.workers)
