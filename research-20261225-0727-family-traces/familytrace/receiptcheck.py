"""Run the packet observer, seal its candidates, then reconstruct synthetic actors for scoring only."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat

import numpy as np
import pyarrow.parquet as pq
from homelearn.runtime import digest, read, save, signature

from . import integrated, reconsider
from .adjustments import TARGET, changes, messages
from .building import ACTOR, MODE, SET
from .evenings import revise
from .observer import candidate_edits, evenings, sequences
from .report import EVIDENCE
from .run import files
from .variant import BASE, LOCK, cohort, inputs, inspect, paths
from .variation import choices

CACHE = BASE / "observation_audit"
SPAN = (3, 5, 7)
MODE_SENSOR = "bedroom.ac.mode"


def identity():
    cfg = inputs()
    anchor = read(EVIDENCE / "variation.json")["summary"]
    if cfg != read(LOCK) or signature(cfg) != anchor["stamp"]:
        raise ValueError("generator changed")
    return dict(batch=anchor["cohort"], audit=files(("receiptcheck", "observer")))


def observe_packets(public):
    catalog = {x["name"]: i for i, x in enumerate(read(public / "channels.json"))}
    if (TARGET in catalog) != (MODE_SENSOR in catalog):
        raise ValueError("unexpected installation")
    if TARGET not in catalog:
        return None
    channels = [catalog[TARGET], catalog[MODE_SENSOR]]
    tab = pq.read_table(
        public / "packets.parquet", filters=[("channel", "in", channels)], use_threads=False
    ).to_pandas()
    target, mode = [tab[tab.channel == i].to_records(index=False) for i in channels]
    edits, flags = candidate_edits(target, mode)
    records = evenings(mode, target)
    spans = {k: list(sequences(records, k)) for k in SPAN}
    return target, edits, flags, records, spans


def missed_stops(b, target, ix, flags):
    truth = b.op(SET)
    at = changes(truth)
    observed = target["received_s"][ix]
    expected = target["value"][ix]
    t = observed // 60
    low = target["received_s"][ix - 1] // 60
    off = np.r_[0, np.cumsum(truth == 0)]
    interruption = off[t] > off[low]
    rows = []
    for key, keep in flags.items():
        used = np.zeros(len(at), bool)
        match = np.zeros(len(ix), bool)
        for j in np.flatnonzero(keep):
            a, z = at.searchsorted([int((observed[j] - 120 + 59) // 60), int(t[j] + 1)])
            for u in range(a, z):
                if not used[u] and truth[at[u]] == expected[j]:
                    used[u] = match[j] = True
                    break
        rows.append(
            dict(
                rule=key,
                homes=1,
                edits=len(at),
                reports=int(keep.sum()),
                matched=int(match.sum()),
                unmatched=int((keep & ~match).sum()),
                unmatched_with_off=int((keep & ~match & interruption).sum()),
            )
        )
    return rows


def label(records, b):
    """Locate the actual time of a corresponding start. Do not infer an occupant from the packet."""
    owner = b.op(ACTOR)
    mode = b.op(MODE)
    setting = b.op(SET)
    starts = np.flatnonzero(owner)
    out = []
    for r in records:
        j = starts.searchsorted(r["t"] // 60, side="right") - 1
        if j >= 0:
            t = starts[j]
            if 0 <= r["t"] - 60 * t <= 120 and setting[t] == r["value"] and mode[t] == r["mode"]:
                out.append(dict(person=int(owner[t]), time=int(t * 60)))
                continue
        out.append(dict(person=0, time=-1))
    return out


def score_windows(records, actual, spans, home):
    results = []
    example = None
    for k, ids in spans.items():
        mixed = single = unclear = 0
        first = "none"
        for ix in ids:
            people = {r["person"] for r in actual[ix : ix + k]}
            if 0 in people:
                kind = "unclear"
                unclear += 1
            elif len(people) > 1:
                kind = "mixed"
                mixed += 1
                if k == 5 and not example:
                    example = [
                        dict(home=home, **r, **a)
                        for r, a in zip(records[ix : ix + k], actual[ix : ix + k], strict=True)
                    ]
            else:
                kind = "single"
                single += 1
            if first == "none":
                first = kind
        results.append(
            dict(
                days=k,
                homes=1,
                evenings=len(records),
                windows=len(ids),
                single=single,
                mixed=mixed,
                unclear=unclear,
                first_single=int(first == "single"),
                first_mixed=int(first == "mixed"),
                first_unclear=int(first == "unclear"),
                no_window=int(first == "none"),
            )
        )
    return results, example


def execute(c, row):
    path, public = paths(c)
    if digest(path) != row:
        raise ValueError("changed partition")
    anchor = inspect(c, signature(inputs()))["arms"]["remote"]["visibility"][0]
    visible = observe_packets(public)
    if visible is None:
        if anchor["homes"]:
            raise ValueError("unexpected sensor")
        return dict(gates=[], windows=[], example=None, signature=None, home=c.key)
    target, ix, flags, records, spans = visible
    frozen = signature(
        dict(
            records=records,
            indices=ix.tolist(),
            gates={k: v.tolist() for k, v in flags.items()},
            windows=spans,
        )
    )
    pair, plans = integrated.worlds(c)
    d, _ = revise(pair[1], plans)
    del pair
    b, _ = reconsider.solve(d, choices(d.life))
    if not np.array_equal(target, messages(b)):
        raise ValueError("different target channel")
    gates = missed_stops(b, target, ix, flags)
    g = gates[0]
    if (
        g["edits"] != anchor["equipped"]
        or g["matched"] != anchor["linked"]
        or g["reports"] != anchor["reported"]
    ):
        raise ValueError("target-only mismatch " + c.key)
    windows, example = score_windows(records, label(records, b), spans, c.key)
    return dict(home=c.key, gates=gates, windows=windows, example=example, signature=frozen)


def one(c, hashes, tag):
    path = CACHE / (c.key + ".json")
    if not path.exists():
        x = execute(c, hashes[c.key])
        save(path, dict(source=tag, data=x, checksum=signature(x)))
    r = read(path)
    if r["source"] != tag or r["data"]["home"] != c.key or signature(r["data"]) != r["checksum"]:
        raise ValueError("conflicting or corrupt result")
    return c.key, r["checksum"]


def run(workers):
    tag = identity()
    hashes = read(BASE / "private/study/complete.json")["homes"]
    if signature(hashes) != tag["batch"]:
        raise ValueError("cohort changed")
    done = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for i, (name, checksum) in enumerate(
            pool.map(one, cohort("study"), repeat(hashes), repeat(tag)), 1
        ):
            done[name] = checksum
            if i % 20 == 0 or i == 1:
                print("replay", i, name, flush=True)
    if tag != identity() or set(done) != set(hashes):
        raise ValueError("wrong batch")
    save(CACHE / "complete.json", dict(source=tag, checks=done))
    print("done", len(done), signature(done))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    run(parser.parse_args().workers)
