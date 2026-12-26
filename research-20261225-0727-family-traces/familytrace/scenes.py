"""Small offline audit excerpts. Contains synthetic truth, must stay outside the public packet tree."""

from collections import defaultdict

import numpy as np
import pyarrow.parquet as pq
from homelearn.runtime import digest, read, save, signature

from . import RUNS
from .building import solve
from .chains import BELL, CONTACT, STOVE
from .cohort import cases
from .devices import appliances
from .layout import OUT, TASKS, ZONES
from .life import lives
from .replay import EVIDENCE, verify
from .run import location
from .sensors import Probe, reading

BATH = "bath.air.rh"
WATER = "bath.water_heater.watts"
FLOW = "bath.shower.flow"
DINNER = (BELL, CONTACT, STOVE, "kitchen.hood.watts", "living.router.clients", "home.meter.net")
SCENES = {
    # range before & after an anchor minute, initial offset and channels. No hardcoded measurements.
    "two_doors": (28, 15, 2, DINNER),
    "absent": (9, 17, 2, DINNER),
    "unmatched": (9, 17, 9, DINNER),
    "baton": (32, 36, 18, (FLOW, WATER, BATH, "bath.light.on", "bath.exhaust.watts", "home.water.flow")),
    "both_and_light": (
        33,
        26,
        0,
        ("bedroom.ac.mode", WATER, BATH, "kitchen.light.on", FLOW, "bedroom.ac.watts"),
    ),
    "midnight": (
        20,
        24,
        2,
        (
            "living.tv.watts",
            "living.presence.motion",
            "living.light.on",
            "study.computer.watts",
            "living.router.clients",
            "home.meter.net",
        ),
    ),
}


def excerpt(name, t, b, inventory, packets, *, specs=SCENES):
    before, after, chosen, keys = specs[name]
    life = b.loads.life
    a = t - before
    z = t + after + 1
    if not 0 <= a < t < z <= life.n:
        raise ValueError("episode beyond simulated year")
    signals = []
    for channel in keys:
        # The analytic overlay includes uninstrumented sources, explicitly flagged as absent.
        code = inventory.get(channel)
        raw = reading(b, Probe(channel, "", "", 1, 1, 1))
        values = raw[a:z].astype(float).round(2).tolist()
        messages = []
        if code is not None:
            data = packets[packets.channel == code]
            lo = data.received_s.searchsorted(a * 60)
            hi = data.received_s.searchsorted(z * 60)
            rows = data.iloc[max(0, lo - 1) : hi]
            messages = [
                [int(p.received_s), int(p.device_s), round(float(p.value), 3)] for p in rows.itertuples()
            ]
        signals.append(dict(name=channel, truth=values, installed=code is not None, packets=messages))
    member = []
    for i, room in enumerate(life.zone):
        if i < life.members or np.any(room[a:z] != OUT):
            member.append(dict(index=i, rooms=room[a:z].tolist(), tasks=life.task[i, a:z].tolist()))
    return dict(
        key=name,
        home=life.case.key,
        members=life.members,
        first=a,
        last=z - 1,
        anchor=t,
        initial=t + chosen,
        person=member,
        channels=signals,
    )


def export(selection):
    by_home = defaultdict(list)
    for key in SCENES:
        by_home[selection[key]["home"]].append(key)
    results = {}
    for home, keys in by_home.items():
        case = next(c for c in cases("paired") if c.key == home)
        private, public = location(case)
        if any(digest(public / f) != d for f, d in read(private / "result.json")["packets"].items()):
            raise ValueError("receipt hash changed")
        b = solve(appliances(lives(case)))
        inventory = {x["name"]: i for i, x in enumerate(read(public / "channels.json"))}
        packets = pq.read_table(public / "packets.parquet", use_threads=False).to_pandas()
        for key in keys:
            results[key] = excerpt(key, selection[key]["minute"], b, inventory, packets)
        del b, packets
    payload = dict(tasks=TASKS, rooms=ZONES, scenes=[results[k] for k in SCENES])
    save(RUNS / "diagnostics" / "scenes.json", payload)
    print(len(results), "selected examples", signature(payload))


if __name__ == "__main__":
    verify()
    export(read(EVIDENCE / "events.json")["anchors"])
