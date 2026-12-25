"""Paired world experiments. No path or CLI option for the reserved cohort."""

import argparse
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from homelearn.contracts import AC, DAY, STEP_MIN, Mode
from homelearn.ingest import acquire
from homelearn.labels import LAST_SLOT, START_SLOT
from homelearn.runtime import environment, read, save, signature
from homelearn.storage import intact, inventory, parquet
from homelearn.world.house import stream

from . import ROOT
from .climate import month, station
from .datasets import RUNS, YEAR, evaluation, fingerprints
from .sampling import POST, PRE, Packets, decisions, disconnect, disconnect_mask, ideal
from .world import VARIANTS, World, generate

BASE = RUNS / "evaluation"


def nights(asleep):
    """Night beginning on d. Omit partial nights, naps and records outside study limits."""
    starts = np.flatnonzero(np.diff(asleep.astype(int), prepend=0) == 1)
    ends = np.flatnonzero(np.diff(asleep.astype(int), append=0) == -1) + 1
    valid = ((starts % DAY >= 102) | (starts % DAY < 24)) & (starts > 0) & (ends < len(asleep))
    day = (starts - 24) // DAY
    valid &= (ends - starts >= 18) & (ends - starts <= 78) & (day >= 0)
    valid &= ((day + 1) * DAY + 24 <= ends) & (ends < (day + 1) * DAY + 72)
    onset = np.full(len(asleep) // DAY, np.nan)
    wake = onset.copy()
    midnight = (day[valid] + 1) * DAY
    onset[day[valid]] = (starts[valid] - midnight) * STEP_MIN
    wake[day[valid]] = (ends[valid] - midnight) * STEP_MIN
    return onset, wake


def diagnostics(w: World):
    s = w.signals
    days = s.n // DAY
    d = np.arange(days)

    def daily(x):
        return x.reshape(-1, DAY)

    live = daily(s["home.occupancy.bedroom_entry"])[:, START_SLOT : LAST_SLOT + 1]
    count = live.sum(axis=1)
    first = live.argmax(axis=1) + START_SLOT
    prior = (d * DAY + first)[:, None] - np.arange(1, 13)
    shower = s["bath.shower.on"] & (s["home.occupancy.p1"] == 2)
    onset, wake = nights(s["home.occupancy.sleep"])
    trip = s["home.calendar.trip"][::DAY]
    onset[trip] = np.nan
    wake[trip] = np.nan
    modes = daily(s[AC + ".mode"])
    settings = daily(s[AC + ".target"])
    starts = [e for e in w.commands if e.attribute == "mode" and e.value != Mode.OFF]
    t = np.array([e.tick for e in starts], dtype=int)
    mode = s[AC + ".mode"][t]
    wanted = s[AC + ".target"][t]
    p1 = np.array([e.member == "P1" for e in starts], dtype=bool)
    cool = mode == 1
    active = modes > 0
    cooling = modes == 1

    def counts(keep):
        return np.bincount(t[keep] // DAY, minlength=days)

    result = {
        "day": d,
        "month": month(s["home.calendar.day_of_year"][::DAY]),
        "weekday": s["home.calendar.weekday"][::DAY],
        "sleep_onset_min": onset,
        "wake_min": wake,
        "entries": count,
        "first_min": np.where(count > 0, first * STEP_MIN, np.nan),
        "after_shower": (count > 0) & shower[prior].any(axis=1),
        "after_cooking": (count > 0) & s["kitchen.hob.on"][prior].any(axis=1),
        "after_door": (count > 0) & s["entry.contact.open"][prior].any(axis=1),
        "bedroom_c": daily(s["bedroom.air.temp"]).mean(axis=1),
        "outside_c": daily(s["outside.station.temp"]).mean(axis=1),
        "minutes": active.sum(axis=1) * STEP_MIN,
        "heat_min": (modes == 2).sum(axis=1) * STEP_MIN,
        "on_0200": active[:, 12],
        "on_2200": active[:, 132],
        "p1_starts": counts(p1),
        "other_starts": counts(~p1),
        "p1_outside": counts(p1 & ((t % DAY <= START_SLOT) | (t % DAY > LAST_SLOT + 3))),
        "cool_starts": counts(cool),
        "band_starts": counts(cool & (wanted >= 24) & (wanted <= 28)),
        "cool_ticks": cooling.sum(axis=1),
        "band_ticks": (cooling & (settings >= 24) & (settings <= 28)).sum(axis=1),
    }
    for setting in range(16, 31):
        result[f"degrees_{setting}"] = (cooling & (settings == setting)).sum(axis=1)
    return pa.table({**result, **w.latent})


def identity():
    return {**fingerprints(), "experiment": signature((ROOT / "realism/evaluate.py").read_text("utf8"))}


def run(job):
    variant, i, batch, sample = job
    base = BASE / variant
    home = YEAR.key(i)
    marker = base / "records" / (home + ".json")
    if marker.exists():
        previous = read(marker)
        if previous["id"] == batch and intact(base, previous["files"]):
            return previous
    seed = YEAR.seed_at(i)
    world = generate(YEAR, i, variant)
    data = acquire(world.signals, world.commands, seed)
    files = []

    def save_table(folder, table):
        path = base / folder / (home + ".parquet")
        parquet(path, table)
        files.append(path)

    save_table("sealed/days", diagnostics(world))
    save_table("sealed/ideal", ideal(world))
    failed = disconnect_mask(world.signals.n, seed)
    if variant == "revised":
        save_table("standard_link", decisions(data))
        scattered = stream(seed, "permutation").permutation(failed)
        save_table("random_link", decisions(disconnect(data, scattered)))
    if variant != "original":
        data = disconnect(data, failed)
    public = decisions(data)
    save_table("examples", public)
    original = YEAR.path / "examples" / (home + ".parquet")
    matched = variant == "original" and original.exists()
    if matched and not public.equals(pq.read_table(original)):
        raise ValueError(f"reference mismatch {home}")
    if sample and variant == "revised":
        save_table("before", public.select(PRE))
        save_table("after", public.select(["day", *POST]))
        save_table("public/signals", data.samples)
        save_table("public/events", data.actions)
        spec = base / "public" / (home + ".json")
        save(spec, Packets(data).describe())
        files.append(spec)
    rec = {
        "id": batch,
        "home": home,
        "station": station(seed),
        "variant": variant,
        "matched": matched,
        "channels": sorted(data.channels),
        "quality": data.quality,
        "files": inventory(base, files),
    }
    save(marker, rec)
    return rec


def generate_all(workers):
    homes = list(evaluation())
    batch = identity()
    jobs = [(v, i, batch, i in homes[:3]) for i in homes for v in VARIANTS]
    channels, matches, hashes = set(), 0, []
    with ProcessPoolExecutor(workers) as pool:
        for step, rec in enumerate(pool.map(run, jobs), 1):
            channels.update(rec["channels"])
            matches += rec["matched"]
            hashes.append(signature(rec))
            if step % 120 == 0:
                print(step, "/", len(jobs), flush=True)
    if batch != identity():
        raise RuntimeError("experiment changed while running")
    manifest = {
        "id": batch,
        "homes": [YEAR.key(i) for i in homes],
        "variants": list(VARIANTS),
        "channels": sorted(channels),
        "original_equal": matches,
        "hashes": hashes,
        "environment": environment(),
    }
    save(BASE / "manifest.json", manifest)
    print(len(homes), "paired homes", matches, "original homes matched", len(channels), "channels")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--workers", type=int, default=3)
    generate_all(cli.parse_args().workers)
