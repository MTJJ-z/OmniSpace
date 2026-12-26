"""How household runs survive a strictly pre-start temperature requirement (exploratory)."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat

import numpy as np
import pyarrow.parquet as pq
from homelearn.runtime import digest, read, save, signature

from . import integrated, reconsider
from .adjustments import messages
from .building import TEMP
from .evenings import revise
from .layout import BED
from .receiptcheck import identity, label, observe_packets
from .run import files
from .variant import BASE, cohort, inputs, inspect, paths
from .variation import choices

CACHE = BASE / "pre_start"
CHANNELS = ("bedroom.air.temp", "outside.station.temp")
MODES = ("clock", "indoor", "indoor_outdoor")


def version():
    return dict(parent=identity(), source=files(("environment",)))


def prior(series, now):
    # The verified start can be up to 120 s before the mode receipt. Exclude that entire interval.
    i = series["received_s"].searchsorted(now - 120) - 1
    if i < 0 or now - int(series["received_s"][i]) > 2700:
        return None
    return round(float(series["value"][i]), 1)


def read_conditions(public, records):
    ids = {p["name"]: i for i, p in enumerate(read(public / "channels.json"))}
    available = {key: ids[key] for key in CHANNELS if key in ids}
    if not available:
        return {}
    frame = pq.read_table(
        public / "packets.parquet",
        filters=[("channel", "in", list(available.values()))],
        use_threads=False,
    ).to_pandas()
    result = {}
    for k, index in available.items():
        series = frame[frame.channel == index].to_records(index=False)
        result[k] = [prior(series, x["t"]) for x in records]
    return result


def qualifies(conditions, span, key):
    need = CHANNELS[: 2 if key == "indoor_outdoor" else 1]
    if key == "clock":
        return True
    for channel in need:
        if channel not in conditions:
            return False
        values = conditions[channel][span]
        if None in values or np.ptp(values) > (2 if channel == CHANNELS[0] else 4):
            return False
    return True


def score(data, actual, conditions, b):
    result = []
    for ix in data:
        region = slice(ix, ix + 5)
        people = [x["person"] for x in actual[region]]
        valid = 0 not in people
        aligned = "unclear" if not valid else ("single" if len(set(people)) == 1 else "mixed")
        gap = None
        outside = None
        if valid:
            t = [x["time"] // 60 for x in actual[region]]
            gap = float(np.ptp(b.climate[t, BED, TEMP]))
            outside = float(np.ptp(b.loads.exterior[t, 0]))
        readings = {k: conditions[k][region] if k in conditions else [None] * 5 for k in CHANNELS}
        result.append(
            dict(
                index=ix,
                people=people,
                label=aligned,
                inside=readings[CHANNELS[0]],
                outside=readings[CHANNELS[1]],
                true_inside=gap,
                true_outside=outside,
                matches={k: qualifies(conditions, region, k) for k in MODES},
            )
        )
    return result


def inspect_case(c, file):
    private, public = paths(c)
    if digest(private) != file:
        raise ValueError("record mismatch")
    inspect(c, signature(inputs()))
    visible = observe_packets(public)
    if visible is None:
        return dict(home=c.key, equipped=False, windows=[])
    target, _, _, records, spans = visible
    ids = spans[5]
    inputs_observed = read_conditions(public, records)
    row = dict(home=c.key, equipped=True, channels=list(inputs_observed), windows=[])
    if not ids:
        return row
    pair, plans = integrated.worlds(c)
    d, _ = revise(pair[1], plans)
    del pair
    b, _ = reconsider.solve(d, choices(d.life))
    if not np.array_equal(target, messages(b)):
        raise ValueError("different channel")
    actual = label(records, b)
    row["windows"] = score(ids, actual, inputs_observed, b)
    row["n"] = d.life.members
    row["records"] = [x | a for x, a in zip(records, actual, strict=True)]
    return row


def one(c, hashes, stamp):
    path = CACHE / (c.key + ".json")
    if not path.exists():
        stats = inspect_case(c, hashes[c.key])
        save(path, dict(source=stamp, checksum=signature(stats), data=stats))
    record = read(path)
    if (
        record["source"] != stamp
        or record["data"]["home"] != c.key
        or signature(record["data"]) != record["checksum"]
    ):
        raise ValueError("stale record")
    return c.key, record["checksum"]


def run(workers):
    stamp = version()
    hashes = read(BASE / "private/study/complete.json")["homes"]
    if signature(hashes) != stamp["parent"]["batch"]:
        raise ValueError("unexpected cohort")
    done = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for i, (key, mark) in enumerate(pool.map(one, cohort("study"), repeat(hashes), repeat(stamp)), 1):
            done[key] = mark
            if i % 30 == 0:
                print("temperature replay", i, flush=True)
    if version() != stamp or set(done) != set(hashes):
        raise ValueError("source or cohort mismatch")
    save(CACHE / "complete.json", dict(source=stamp, checks=done))
    print("verified", len(done), signature(done))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    run(cli.parse_args().workers)
