"""Audit what was actually sampled per channel, with optional devices kept out of missingness."""

import argparse
from collections import Counter
from dataclasses import asdict, dataclass

import pyarrow.compute as pc
import pyarrow.parquet as pq

from homelearn.channels import Channel
from homelearn.contracts import DAY, STEP_MIN
from homelearn.runtime import read, save
from homelearn.storage import settings
from homelearn.studies.summary import table_csv


@dataclass
class Field:
    contract: Channel
    homes: int = 0
    changing: int = 0
    scheduled: int = 0
    observed: int = 0
    low: float | None = None
    high: float | None = None

    def add(self, n, observed, lo, hi):
        expected = (n + self.contract.every - 1) // self.contract.every
        if observed < 0 or observed > expected:
            raise ValueError("observation count contradicts cadence")
        self.homes += 1
        self.scheduled += expected
        self.observed += observed
        if observed:
            if lo is None or hi is None or lo > hi:
                raise ValueError("invalid min/max")
            self.changing += int(hi != lo)
            a, b = lo / self.contract.scale, hi / self.contract.scale
            self.low = min(self.low, a) if self.low is not None else a
            self.high = max(self.high, b) if self.high is not None else b

    def summary(self, name):
        zone, device, attribute = name.split(".")
        return {
            "channel": name,
            "room": zone,
            "device": device,
            "attribute": attribute,
            **asdict(self.contract),
            "period_minutes": STEP_MIN * self.contract.every,
            "homes": self.homes,
            "varying_homes": self.changing,
            "scheduled": self.scheduled,
            "observed": self.observed,
            "missing": 1 - self.observed / self.scheduled,
            "low": self.low,
            "high": self.high,
        }


def inspect_home(base, key, fields):
    folder = base / "public" / key
    schema = read(folder / "home.json")["channels"]
    samples = pq.read_metadata(folder / "signals.parquet")
    if set(samples.schema.names) != {"tick", "received", *schema}:
        raise ValueError("schema mismatch " + key)
    for i, k in enumerate(samples.schema.names):
        if k in ("tick", "received"):
            continue
        contract = Channel(**schema[k])
        dest = fields.setdefault(k, Field(contract))
        if dest.contract != contract:
            raise ValueError("inconsistent channel " + k)
        groups = [samples.row_group(j).column(i).statistics for j in range(samples.num_row_groups)]
        if any(g is None or not g.has_null_count for g in groups):
            raise ValueError("missing Parquet metadata " + k)
        observed = samples.num_rows - sum(g.null_count for g in groups)
        lo = min((g.min for g in groups if g.has_min_max), default=None)
        hi = max((g.max for g in groups if g.has_min_max), default=None)
        dest.add(samples.num_rows, observed, lo, hi)
    commands = pq.read_table(
        folder / "events.parquet", columns=["tick", "received", "source", "member"], use_threads=False
    )
    if pc.any(pc.less(commands["received"], commands["tick"])).as_py():
        raise ValueError("event seen before generation")
    if pc.any(
        pc.not_equal(pc.equal(commands["source"], "person"), pc.is_valid(commands["member"]))
    ).as_py():
        raise ValueError("incorrect attribution")
    events = {item["values"]: item["counts"] for item in commands["source"].value_counts().to_pylist()}
    return samples.num_rows, events


def audit_channels(cohort):
    dataset = read(cohort.path / "dataset.json")
    fields = {}
    frames = 0
    edges = Counter()
    for index in range(cohort.homes):
        n, events = inspect_home(cohort.path, cohort.key(index), fields)
        if n != cohort.days * DAY:
            raise ValueError("incomplete timeline")
        frames += n
        edges.update(events)
    rows = [fields[k].summary(k) for k in sorted(fields)]
    totals = dataset["totals"]
    if (
        sorted(fields) != sorted(dataset["channels"])
        or totals["events"] != edges.total()
        or frames != totals["frames"]
    ):
        raise ValueError("incomplete audit")
    planned = sum(r["scheduled"] for r in rows if r["source"] != "health")
    observed = sum(r["observed"] for r in rows if r["source"] != "health")
    if totals["scheduled"] != planned or totals["lost"] != planned - observed:
        raise ValueError("cadence or lost reading count inconsistent")
    if any(not r["observed"] for r in rows):
        raise ValueError("empty channel in data")
    result = {
        "data": dataset["content"],
        "edges": dict(edges),
        "frames": frames,
        "zones": dict(Counter(r["room"] for r in rows)),
        "sources": dict(Counter(r["source"] for r in rows)),
        "points": observed,
        "scheduled": planned,
        "fields": rows,
    }
    save(cohort.path / "channels.json", result)
    table_csv(cohort.path / "channels.csv", rows)
    print(
        cohort.name,
        len(rows),
        "fields,",
        observed,
        "observations,",
        edges,
        "within-home constant:",
        [r["channel"] for r in rows if not r["varying_homes"]],
        flush=True,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cohorts", nargs="+")
    for item in cli.parse_args().cohorts:
        audit_channels(settings(item))
