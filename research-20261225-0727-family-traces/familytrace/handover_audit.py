"""Screen old and new calendars independently of all physics and of sensor reports."""

import argparse
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
from homelearn.runtime import read, save, signature

from .bathing import Visits
from .cohort import cases
from .experiment import jobs
from .handover import by_person
from .integrated import cases as more
from .layout import DAY, SHOWER, edges
from .life import lives
from .report import EVIDENCE, checksum, csv
from .run import files
from .waterstudy import homes


def panels():
    return dict(
        paired=cases("paired"),
        replication=cases("replication"),
        check=jobs("check"),
        water=homes(),
        audit=more("audit"),
    )


def screen(c):
    life = lives(c)
    active = life.task[: life.members] == SHOWER
    u = by_person(life)
    prev = active[:, :-1]
    now = active[:, 1:]
    direct = np.flatnonzero(prev.any(axis=0) & now.any(axis=0) & ~(prev & now).any(axis=0)) + 1
    matched = u.start[1:][u.start[1:] == u.end[:-1]]
    if not np.array_equal(direct, matched):
        raise ValueError("handover time")
    first, end = edges(active.any(axis=0))
    extra = len(u.start) - len(first)
    if extra != len(direct) or (u.end - u.start).sum() != active.sum():
        raise ValueError("lost activity")
    legacy_raises = False
    try:
        old = Visits.from_life(life)
    except ValueError as exc:
        if str(exc) != "visit changed owner":
            raise
        legacy_raises = True
    if not extra and not (
        np.array_equal(old.start, u.start)
        and np.array_equal(old.end, u.end)
        and np.array_equal(old.owner, u.owner)
    ):
        raise ValueError("change without a handoff")
    rows = [
        dict(
            panel=c.group,
            home=c.key,
            day=int(t // DAY + 1),
            minute=int(t),
            local_hour=int((t % DAY) // 60),
            local_minute=int(t % 60),
            earlier=int(np.argmax(active[:, t - 1]) + 1),
            later=int(np.argmax(active[:, t]) + 1),
            legacy_raises=int(legacy_raises),
        )
        for t in direct
    ]
    return dict(
        panel=c.group,
        homes=1,
        spans=len(end),
        visits=len(u.start),
        adjacent=extra,
        affected=int(extra > 0),
        rejected=int(legacy_raises),
        minutes=int(active.sum()),
    ), rows


def key():
    return dict(
        seeds=signature(
            {name: [(c.key, c.seed, c.days) for c in panel] for name, panel in panels().items()}
        ),
        files=files(("bathing", "layout", "life", "handover", "handover_audit")),
    )


def run(workers):
    tag = key()
    counts = []
    events = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for label, cohort in panels().items():
            for summary, rows in pool.map(screen, cohort, chunksize=2):
                counts.append(summary)
                events.extend(rows)
            print(label, len(counts), len(events), flush=True)
    if tag != key():
        raise ValueError("changed cohort")
    frames = dict(
        handovers=pd.DataFrame(counts).groupby("panel", as_index=False).sum(),
        adjoining=pd.DataFrame(events),
    )
    meta = {}
    for name, df in frames.items():
        path = EVIDENCE / (name + ".csv")
        csv(path, df)
        meta[path.name] = checksum(path)
        print(df.head(10).to_string(index=False))
    save(EVIDENCE / "handovers.json", dict(inputs=tag, tables=meta))
    verify()


def verify():
    manifest = read(EVIDENCE / "handovers.json")
    if manifest["inputs"] != key() or any(
        checksum(EVIDENCE / k) != v for k, v in manifest["tables"].items()
    ):
        raise ValueError("receipt")
    df = pd.read_csv(EVIDENCE / "handovers.csv")
    rows = pd.read_csv(EVIDENCE / "adjoining.csv")
    if not (df.spans + df.adjacent == df.visits).all() or df.adjacent.sum() != len(rows):
        raise ValueError("counts")
    if (rows.earlier == rows.later).any() or not ((rows.home == "Y0149") & (rows.minute == 54511)).any():
        raise ValueError("expected boundary")
    for row in df.itertuples():
        if row.homes != len(panels()[row.panel]):
            raise ValueError("cohort")
    print("verified", df.homes.sum(), "bathroom calendars", signature(manifest["tables"]))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("run", "verify"))
    cli.add_argument("--workers", type=int, choices=range(1, 5), default=2)
    args = cli.parse_args()
    run(args.workers) if args.action == "run" else verify()
