"""Post hoc temporal controls on complete evening records. Read only the anonymous output panel."""

import argparse

import numpy as np
import pandas as pd
from homelearn.runtime import digest, read, save, seed_for, signature

from .observer import DAY_S
from .receiptcheck import SPAN, observe_packets
from .report import EVIDENCE, checksum, csv
from .run import files
from .variant import BASE, PLAN

CONTROLS = ("annual_weekday", "local_weekday", "fixed_dates")
METRICS = ("same_mode", "windows", "homes", "same_homes", "new_homes", "same_windows")
DRAWS = 1000
SOURCE = "within-home-order-1"
TABLE = EVIDENCE / "calendar.csv"
PROOF = EVIDENCE / "calendar.json"


def strata(mode, control):
    """Every slot has the same weekday. A fixed-date slot also retains its missingness and mode."""
    day = np.arange(len(mode))
    if control == "annual_weekday":
        return day % 7
    block = 7 * (day // 28) + day % 7
    if control == "local_weekday":
        return block
    if control == "fixed_dates":
        return (int(mode.max()) + 1) * block + mode
    raise ValueError(control)


def permute(groups, n, rng):
    slots = np.broadcast_to(np.arange(len(groups), dtype=np.int32), (n, len(groups))).copy()
    for group in np.unique(groups):
        places = np.flatnonzero(groups == group)
        if len(places) > 1:
            slots[:, places] = rng.permuted(slots[:, places], axis=1)
    return slots


def counts(panels, reference=None):
    """Vectorize the receipt rule over permutations. Check every unshuffled home against sequences()."""
    mode, clock, value = panels.transpose(2, 0, 1)
    same = mode > 0
    early = late = clock
    low = high = value
    totals = []
    for lag in range(1, max(SPAN)):
        same = same[:, :-1] & (mode[:, lag:] == mode[:, :-lag])
        early = np.minimum(early[:, :-1], clock[:, lag:])
        late = np.maximum(late[:, :-1], clock[:, lag:])
        low = np.minimum(low[:, :-1], value[:, lag:])
        high = np.maximum(high[:, :-1], value[:, lag:])
        if lag + 1 in SPAN:
            hit = same & (late - early <= 90 * 60) & (high - low <= 1)
            prior = hit if reference is None else reference[lag + 1]
            any_hit = hit.any(1)
            totals.append(
                np.stack(
                    [
                        same.sum(1),
                        hit.sum(1),
                        any_hit,
                        any_hit & prior.any(1),
                        any_hit & ~prior.any(1),
                        (hit & prior).sum(1),
                    ],
                    axis=1,
                )
            )
    return np.stack(totals, axis=1)


def daily(records, days):
    arr = np.zeros((days, 3), np.int32)
    for r in records:
        day = r["day"]
        if day != r["t"] // DAY_S or not 0 <= day < days or arr[day, 0] or r["mode"] <= 0:
            raise ValueError("invalid evening")
        arr[day] = (r["mode"], r["t"] % DAY_S, r["value"])
    return arr


def source():
    ref = read(EVIDENCE / "receipt.json")
    if ref["tables"]["receipt_windows.csv"] != checksum(EVIDENCE / "receipt_windows.csv"):
        raise ValueError("wrong reference counts")
    return dict(
        controls=list(CONTROLS),
        trials=DRAWS,
        seed=SOURCE,
        parent=signature(ref),
        code=files(("calendarcheck", "observer", "receiptcheck")),
    )


def collect():
    study = PLAN["study"]
    root = BASE / "public" / "study"
    names = [f"{study['prefix']}{i + 1:04d}" for i in range(study["homes"])]
    if sorted(p.name for p in root.iterdir()) != names:
        raise ValueError("public panel changed")
    shape = (len(SPAN), len(METRICS))
    original = np.zeros(shape, np.int64)
    results = {k: np.zeros((DRAWS, *shape), np.int64) for k in CONTROLS}
    hashes = {}
    movable = dict.fromkeys(CONTROLS, 0)
    moved = dict.fromkeys(CONTROLS, 0)
    equipped = evenings = 0
    for name in names:
        folder = root / name
        hashes[name] = [digest(folder / p) for p in ("channels.json", "packets.parquet")]
        observed = observe_packets(folder)
        if observed is None:
            continue
        *_, records, spans = observed
        arr = daily(records, study["days"])
        single = counts(arr[None])[0]
        if single[:, 1].tolist() != [len(spans[k]) for k in SPAN]:
            raise ValueError("different evening definitions " + name)
        reference = {}
        for k in SPAN:
            mask = np.zeros((1, study["days"] + 1 - k), dtype=bool)
            mask[0, [records[i]["day"] for i in spans[k]]] = True
            reference[k] = mask
        equipped += 1
        evenings += len(records)
        original += single
        for key in CONTROLS:
            rng = np.random.default_rng(seed_for(SOURCE, key, name))
            groups = strata(arr[:, 0], key)
            indexes = permute(groups, DRAWS, rng)
            movable[key] += int(np.sum((arr[:, 0] > 0) & (np.bincount(groups)[groups] > 1)))
            moved[key] += int(np.sum((arr[:, 0] > 0) & (indexes != np.arange(len(arr)))))
            results[key] += counts(arr[indexes], reference)
        if equipped % 25 == 0:
            print("compared", equipped, flush=True)
    if not np.array_equal(results["fixed_dates"][:, :, 0], np.tile(original[:, 0], (DRAWS, 1))):
        raise ValueError("start dates changed")
    for sample in results.values():
        if not np.array_equal(sample[:, :, 2], sample[:, :, 3] + sample[:, :, 4]):
            raise ValueError("household overlap")
        if (sample[:, :, 5] > np.minimum(original[:, 1], sample[:, :, 1])).any():
            raise ValueError("overlapping windows")
    return (
        original,
        results,
        dict(
            equipped=equipped,
            evenings=evenings,
            packets=signature(hashes),
            movable=movable,
            moved_per_draw={k: v / DRAWS for k, v in moved.items()},
        ),
    )


def summarize(observed, results):
    rows = []
    for i, days in enumerate(SPAN):
        for j, metric in enumerate(METRICS):
            for key, draws in results.items():
                data = draws[:, i, j]
                low, mid, high = np.percentile(data, [2.5, 50, 97.5], method="nearest")
                rows.append(
                    dict(
                        days=days,
                        metric=metric,
                        control=key,
                        observed=observed[i, j],
                        mean=data.mean(),
                        low=low,
                        median=mid,
                        high=high,
                    )
                )
    return pd.DataFrame(rows)


def verify():
    meta = read(PROOF)
    if meta["source"] != source() or meta["summary"] != checksum(TABLE):
        raise ValueError("changed temporal audit")
    obs = pd.read_csv(EVIDENCE / "receipt_windows.csv").set_index("days")
    rows = pd.read_csv(TABLE).set_index(["days", "metric", "control"], verify_integrity=True)
    if len(rows) != len(SPAN) * len(METRICS) * len(CONTROLS):
        raise ValueError("incomplete audit")
    for days in SPAN:
        x = obs.loc[days]
        if (x.homes, x.evenings) != (meta["panel"]["equipped"], meta["panel"]["evenings"]):
            raise ValueError("panel mismatch")
        for key in CONTROLS:
            if (
                not 0
                <= meta["panel"]["moved_per_draw"][key]
                <= meta["panel"]["movable"][key]
                <= x.evenings
            ):
                raise ValueError("impossible group exchange")
            if not np.isclose(
                rows.loc[(days, "homes", key), "mean"],
                rows.loc[(days, "same_homes", key), "mean"] + rows.loc[(days, "new_homes", key), "mean"],
            ):
                raise ValueError("incorrect household totals")
            for metric in METRICS:
                row = rows.loc[(days, metric, key)]
                if not 0 <= row.low <= row["median"] <= row.high:
                    raise ValueError("incorrect quantiles")
                if metric == "windows" and row.observed != x.windows:
                    raise ValueError("window count")
                if metric == "homes" and row.observed != x.homes - x.no_window:
                    raise ValueError("household count")
                if (
                    metric == "same_mode"
                    and key == "fixed_dates"
                    and not row.low == row.high == row.observed
                ):
                    raise ValueError("fixed nights changed")
    print("verified calendar controls", meta["panel"])


def run():
    tag = source()
    original, draws, panel = collect()
    summary = summarize(original, draws)
    if tag != source():
        raise ValueError("analysis changed")
    csv(TABLE, summary)
    save(PROOF, dict(source=tag, panel=panel, summary=checksum(TABLE)))
    print(summary[summary.days == 5].to_string(index=False))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("run", "verify"))
    if cli.parse_args().action == "run":
        run()
    verify()
