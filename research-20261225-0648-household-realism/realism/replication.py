"""Exploratory follow-up after seeing sparse five-day runs. Keep bridge untouched."""

import argparse
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pyarrow as pa
from homelearn.ingest import acquire
from homelearn.runtime import Cohort, environment, save, signature
from homelearn.storage import inventory, parquet

from . import ROOT
from .behavior import after_streak, counts, windows
from .datasets import PILOT, RUNS, TEST, YEAR, fingerprints
from .sampling import decisions, disconnect, disconnect_mask, ideal
from .world import generate

BASE = RUNS / "replication"


class Replication(Cohort):
    def key(self, index):
        if not 0 <= index < self.homes:
            raise IndexError(index)
        return f"H{3001 + index:04d}"


EXTRA = Replication("replication", 2048, 365, 2512070625)


def separate():
    known = {c.seed_at(i) for c in (TEST, PILOT, YEAR) for i in range(c.homes)}
    fresh = {EXTRA.seed_at(i) for i in range(EXTRA.homes)}
    if known & fresh or len(fresh) != EXTRA.homes:
        raise ValueError("overlapping seeds")


def one(i):
    w = generate(EXTRA, i)
    seed = EXTRA.seed_at(i)
    a = acquire(w.signals, w.commands, seed)
    actual = decisions(disconnect(a, disconnect_mask(w.signals.n, seed)))
    perfect = ideal(w)
    x = {k: actual[k].to_numpy() for k in actual.column_names}
    clean = {k: perfect[k].to_numpy() for k in perfect.column_names}
    row = {"home": EXTRA.key(i), **counts(x)}
    for name, mask in windows(clean).items():
        row[name + "_ideal"] = int(mask.sum())
    for kind in ("mode5", "range1_5", "exact5"):
        pred = after_streak(x, kind)
        for k in ("qualified", "matched", "missing", "n", "starts", "correct", "temps", "error", "hit"):
            row[kind + "_" + k] = float(pred.get(k, 0))
    if not np.isfinite(list(row.values())[1:]).all():
        raise ValueError(i)
    return row


def freeze():
    return {
        **fingerprints(),
        **{
            name: signature((ROOT / "realism" / (name + ".py")).read_text("utf8"))
            for name in ("behavior", "replication")
        },
    }


def replicate(workers):
    separate()
    before = freeze()
    rows = []
    with ProcessPoolExecutor(workers) as pool:
        for row in pool.map(one, range(EXTRA.homes)):
            rows.append(row)
            if len(rows) % 256 == 0:
                print(len(rows), "homes", flush=True)
    if before != freeze():
        raise RuntimeError("generator or analysis changed")
    path = BASE / "statistics.parquet"
    parquet(path, pa.Table.from_pylist(rows))
    save(
        BASE / "manifest.json",
        {
            "id": before,
            "cohort": EXTRA.info(),
            "files": inventory(BASE, [path]),
            "environment": environment(),
        },
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--workers", type=int, default=3)
    replicate(cli.parse_args().workers)
