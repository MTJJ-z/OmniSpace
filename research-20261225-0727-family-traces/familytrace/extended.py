"""Append three independently selected audit examples to the original six."""

import argparse

import numpy as np
import pyarrow.parquet as pq
from homelearn.runtime import digest, read, save, signature

from . import RUNS
from .exposure import unplugged
from .housework import INLET, RICE, WASHER
from .integrated import BASE, FROZEN, cases, identity, inspect, targets, worlds
from .layout import BALCONY, SHOWER, edges
from .report import EVIDENCE
from .run import files
from .scenes import BATH, FLOW, SCENES, WATER, excerpt
from .variation import choices, integrate

EXTRA = {
    "pause": (10, 14, 2, (FLOW, WATER, BATH, "bath.light.on", "bath.exhaust.watts", "home.water.flow")),
    "unplug": (
        54,
        63,
        46,
        (
            RICE,
            "kitchen.light.on",
            "home.meter.net",
            "kitchen.fridge.open",
            "kitchen.hob.watts",
            "living.tv.watts",
        ),
    ),
    "wash": (
        10,
        108,
        22,
        (
            WASHER,
            INLET,
            "home.water.flow",
            "balcony.light.on",
            "balcony.presence.motion",
            "home.meter.net",
        ),
    ),
}


def qualifying(key, d, arr):
    clock = arr.received_s.to_numpy() // 60
    data = arr.value.to_numpy()
    width, tail, _, _ = EXTRA[key]
    if key == "unplug":
        off = unplugged(d[RICE], d.life.case.seed)
        for t in edges(d[RICE] > 0)[1]:
            if t <= width or t + tail >= d.life.n or not off[t : t + tail + 1].all():
                continue
            i = clock.searchsorted(t) - 1
            if (
                i >= 0
                and t - clock[i] <= 25
                and 15 < data[i] < 48
                and not d[RICE][t : t + tail + 1].any()
            ):
                return int(t)
    if key == "pause":
        a, z = edges(d[FLOW] > 0)
        for j in np.flatnonzero(a[1:] - z[:-1] == 4):
            t = z[j]
            if t <= width or t + tail >= d.life.n:
                continue
            if not (d.life.task[:, t - 1 : t + 5] == SHOWER).all(axis=1).any():
                continue
            previous = clock.searchsorted(t) - 1
            if (
                previous >= 0
                and data[previous] > 3
                and (data[clock == t] < 1).any()
                and (data[clock == t + 4] > 3).any()
            ):
                return int(t)
    if key == "wash":
        for t, z in zip(*edges(d[WASHER] > 0), strict=True):
            if t <= width or t + tail >= d.life.n or not 54 <= z - t <= tail:
                continue
            if d.occupied[t + 22, BALCONY] or d[WASHER][t + 22] == 0:
                continue
            if np.unique(data[(clock >= t) & (clock < z)]).size >= 5:
                return int(t)
    return None


def append(preview=False):
    cfg = identity()
    if cfg != read(FROZEN):
        raise ValueError("source changed")
    if not preview:
        marker = read(BASE / "private/audit/complete.json")
        if signature(marker["homes"]) != read(EVIDENCE / "integrated.json")["summary"]["batch"]:
            raise ValueError("not the reported cohort")
    path = RUNS / "diagnostics" / "scenes.json"
    original = read(path)
    ordered = [x for x in original["scenes"] if x["key"] in SCENES]
    if [x["key"] for x in ordered] != list(SCENES):
        raise ValueError("run familytrace.scenes first")
    found = {}
    for c in cases("audit"):
        if len(found) == len(EXTRA):
            break
        record, public = targets(c)
        if not preview and digest(record) != marker["homes"][c.key]:
            raise ValueError("changed source")
        catalog = {r["name"]: i for i, r in enumerate(read(public / "channels.json"))}
        consider = [
            k
            for k, s in EXTRA.items()
            if k not in found and s[3][0] in catalog and (k != "wash" or INLET in catalog)
        ]
        if not consider:
            continue
        inspect(c, signature(cfg), True)
        _, d = worlds(c)[0]
        b = integrate(d, choices(d.life))
        p = pq.read_table(public / "packets.parquet", use_threads=False).to_pandas()
        for key in consider:
            first = EXTRA[key][3][0]
            minute = qualifying(key, d, p[p.channel == catalog[first]])
            if minute is not None:
                found[key] = excerpt(key, minute, b, catalog, p, specs=EXTRA)
                print(c.key, key, minute, flush=True)
        del d, b, p
    if set(found) != set(EXTRA):
        raise ValueError("missing cases")
    original["scenes"] = ordered + [found[k] for k in EXTRA]
    save(path, original)
    summary = dict(
        source=files(("extended", "scenes")),
        batch=signature(cfg),
        anchors={k: dict(home=v["home"], minute=v["anchor"]) for k, v in found.items()},
        rows=len(original["scenes"]),
        checksum=signature(original),
    )
    if not preview:
        save(EVIDENCE / "excerpts.json", summary)
    print(summary)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--preview", action="store_true", help="Inspect completed cases while the batch is still running"
    )
    append(cli.parse_args().preview)
