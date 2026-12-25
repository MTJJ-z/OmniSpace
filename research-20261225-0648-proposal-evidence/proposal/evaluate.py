"""First offer on natural labels. A cold restart later in the year is a temporal test."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path

import pandas as pd
from homelearn.contracts import DAY
from homelearn.runtime import configure, digest, read, save, signature

from . import EVIDENCE, RUNS
from .metrics import tables
from .panel import read_home
from .policy import FOLLOW, METHODS, WINDOW, choose
from .scoring import evaluate


def reset(events, offset):
    return [
        replace(
            e,
            day=e.day - offset,
            cue=replace(e.cue, day=e.day - offset, tick=e.cue.tick - offset * DAY) if e.cue else None,
        )
        for e in events
    ]


def one(path, *, model, window, offsets):
    house = read_home(path)
    rows = []
    for offset in offsets:
        end = offset + window + FOLLOW
        if len(house) < end:
            raise ValueError(f"{path.name}: need at least {end} days")
        events = reset(house[offset:end], offset)
        asks = choose(events[:window], path.stem, model)
        rows.extend(
            dict(origin=offset + 1, **evaluate(path.stem, m, asks.get(m), events, window))
            for m in METHODS
        )
    return rows, (path.name, digest(path))


def run(folder, out, workers=3, window=WINDOW, offsets=(0, 180)):
    from .freeze import check

    lock = check()
    sources = sorted(folder.glob("H*.parquet"))
    if (
        not sources
        or min(offsets) < 0
        or len(set(offsets)) != len(offsets)
        or not 1 <= window <= WINDOW
    ):
        raise ValueError("empty dataset or invalid windows")
    out.mkdir(parents=True, exist_ok=True)
    model = read(EVIDENCE / "model.json")
    job = partial(one, model=model, window=window, offsets=offsets)
    with ProcessPoolExecutor(workers, initializer=configure) as pool:
        records, hashes = zip(*pool.map(job, sources, chunksize=10), strict=True)
    data = pd.DataFrame([r for group in records for r in group])
    for k in (
        "n",
        "hit",
        "score",
        "condition",
        "mae",
        "starts",
        "modes",
        "quiet",
        "unknown",
        "first",
        "correct",
        "manual",
        "exact",
    ):
        if k not in data:
            data[k] = float("nan")
    data.to_csv(out / "offers.csv", index=False, float_format="%.10f")
    reports = tables(data, window)
    for name, rows in reports.items():
        pd.DataFrame(rows).to_csv(out / f"{name}.csv", index=False, float_format="%.8f")
    save(
        out / "identity.json",
        dict(
            homes=len(hashes),
            data=signature(hashes),
            offsets=list(offsets),
            window=window,
            follow=FOLLOW,
            lock=lock,
        ),
    )
    print(
        out.name,
        pd.DataFrame(reports["summary"])[
            ["origin", "budget", "method", "offers", "day", "d5", "d30", "rate", "coverage", "ece"]
        ].to_string(index=False),
        sep="\n",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("examples", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--window", type=int, default=WINDOW)
    parser.add_argument("--offsets", type=int, nargs="+", default=[0])
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    if not args.name.replace("-", "").replace("_", "").isalnum():
        parser.error("choose an alphanumeric run name")
    configure()
    run(args.examples, RUNS / args.name, args.workers, args.window, tuple(args.offsets))
