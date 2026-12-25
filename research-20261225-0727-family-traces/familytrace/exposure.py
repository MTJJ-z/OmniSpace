"""How installation, event semantics and appliance-specific disconnections change the record."""

from dataclasses import replace

import numpy as np
from homelearn.world.house import stream

from .housework import RICE
from .layout import BED, DAY, ENTRY, KITCHEN, LIVING, OUT, ROOMS, SECOND, STUDY, edges, rises
from .sensors import RADIO, _measure, _outages, _recovery, _send, motion

SIX = (BED, SECOND, LIVING, STUDY, KITCHEN, ENTRY)


def unplugged(watts, seed):
    """Disconnect the monitor rather than the cooker. Some residents eventually bypass the meter."""
    rng = stream(seed, "habits/plug")
    off = np.zeros(len(watts), bool)
    a, z = edges(watts > 0)
    propensity = rng.beta(1.35, 1.3)
    bypass = rng.random() < 0.26
    change = rng.uniform(0.43, 0.94) * len(watts)
    for j, stop in enumerate(z):
        if stop == len(watts):
            continue
        if bypass and stop > change:
            off[stop:] = True
            break
        if rng.random() < propensity:
            end = a[j + 1] if j + 1 < len(a) else len(watts)
            off[stop : max(stop, end - int(rng.integers(0, 6)))] = True
    return off


def loss_clock(ordinary, unplug):
    """An unpowered plug cannot record or forward a buffered sample across power loss."""
    release, _, _ = _recovery(ordinary)
    _, starts, ends = _recovery(ordinary | unplug)
    total = np.r_[0, np.cumsum(unplug, dtype=np.int32)]
    block = total[np.minimum(release + 1, len(unplug))] != total[:-1]
    release[block] = len(unplug)
    return release, starts, ends


def last_state(packet, n):
    """As of the end of each minute. A value reaching its heartbeat limit is stale."""
    t = packet["received_s"] // 60
    if len(t) and (np.any(np.diff(t) < 0) or t[-1] >= n or t[0] < 0):
        raise ValueError("receipt time")
    last = np.full(n, -1, np.int32)
    idx = np.flatnonzero(np.r_[t[1:] != t[:-1], True]) if len(t) else np.empty(0, int)
    last[t[idx]] = idx
    np.maximum.accumulate(last, out=last)
    known = last >= 0
    hot, warm = np.zeros(n, bool), np.zeros(n, bool)
    age = np.full(n, n + 1, np.int32)
    if len(t):
        x = packet["value"][last]
        hot = known & (x > 50)
        warm = known & (x > 10) & ~hot
        age[known] = np.flatnonzero(known) - t[last[known]]
    return hot, warm, age


def meter_scores(watts, packet, off, ttl):
    """The decoder has access only to packets. True cycles, state, and disconnections are for scoring."""
    hot, warm, age = last_state(packet, len(watts))
    valid = age < ttl
    cook = watts > 50
    keep = (watts > 0) & ~cook
    a, z = edges(cook)
    use = (a > 0) & (z < len(watts))
    a, z = a[use], z[use]
    seen = rises(hot & valid)
    inside = seen.searchsorted(z) - seen.searchsorted(a)
    return dict(
        homes=1,
        minutes=len(watts),
        unplugged=int(off.sum()),
        receipts=len(packet),
        cycles=len(a),
        starts=len(seen),
        matched=int((inside > 0).sum()),
        duplicates=int(np.maximum(0, inside - 1).sum()),
        other=int(len(seen) - inside.sum()),
        cook_min=int(cook.sum()),
        warm_min=int(keep.sum()),
        unplug_cook=int((off & cook).sum()),
        hit_cook=int((hot & valid & cook).sum()),
        hit_warm=int((warm & valid & keep).sum()),
        off_min=int((watts == 0).sum()),
        still_on=int(((watts == 0) & (hot | warm)).sum()),
        still_on_recent=int(((watts == 0) & (hot | warm) & valid).sum()),
        unknown=int((~valid).sum()),
    )


def disconnect(b, obs):
    """Compare three plug histories on the same calendar. Return only the habit arm to the gateway."""
    if RICE not in obs.channels():
        return obs, []
    i = obs.channels()[RICE]
    p = obs.probes[i]
    life = b.loads.life
    seed = life.case.seed
    watts = b.loads[RICE]
    habit = unplugged(watts, seed)
    shift = stream(seed, "plug-control").integers(4, 49) * 7 * DAY
    probe = _measure(b, p)
    n = len(watts)
    gateway = _outages(n, stream(seed, "gateway"), 18, True)
    radio = RADIO[p.link]
    ordinary = gateway | _outages(n, stream(seed, "outage/" + p.link + "/" + p.device), radio.interval)
    same = obs.packets["channel"] == i
    result = []
    replacement = None
    for scenario, off in [
        ("ordinary", np.zeros(n, bool)),
        ("shifted", np.roll(habit, shift)),
        ("habit", habit),
    ]:
        arr, stats = _send(probe, p, i, seed, *loss_clock(ordinary, off))
        packet = arr[np.argsort(arr["received_s"], kind="stable")]
        if len(packet) and off[packet["received_s"] // 60].any():
            raise ValueError("unpowered receipt")
        if scenario == "ordinary" and not np.array_equal(packet, obs.packets[same]):
            raise ValueError("ordinary meter replay")
        if scenario == "habit":
            replacement = packet, stats
        result.append(dict(mask=scenario, **meter_scores(watts, packet, off, p.heartbeat)))
    if result[1]["unplugged"] != result[2]["unplugged"]:
        raise ValueError("changed missing minutes")
    events, stats = replacement
    packets = np.concatenate((obs.packets[~same], events))
    packets = packets[np.argsort(packets["received_s"], kind="stable")]
    logs = obs.diagnostics.copy()
    logs[i] = stats
    return replace(obs, packets=packets, diagnostics=logs), result


def six_room_motion(b, obs):
    """CN-OBEE-style concurrent motion, not a count of named people."""
    d = b.loads
    life = d.life
    if life.members != 3:
        return []
    names = obs.channels()
    n = life.n
    counts = {key: np.zeros(n, np.int8) for key in ("installed_reports", "held", "onsets", "entry_exit")}
    sensors = 0
    for room in SIX:
        key = ROOMS[room] + ".presence.motion"
        if key in names:
            sensors += 1
            p = obs.packets
            x = p[(p["channel"] == names[key]) & (p["value"] > 0)]["received_s"]
            counts["installed_reports"][np.unique(x // 60)] += 1
        held = motion(b, room)
        counts["held"] += held
        counts["onsets"][rises(held)] += 1
        # A sensor may fire on the way out as well as on the way in, in the same minute.
        leaving = ((life.zone[:, :-1] == room) & (life.zone[:, 1:] != room)).any(axis=0)
        event = np.zeros(n, bool)
        event[rises(held)] = True
        rng = stream(life.case.seed, "pir-exit/" + key)
        event[1:] |= leaving & (rng.random(n - 1) < rng.uniform(0.42, 0.83))
        counts["entry_exit"] += event
    visitors = (life.zone[life.members :] != OUT).any(axis=0)
    rows = []
    for key, x in counts.items():
        rows.append(
            dict(
                method=key,
                homes=1,
                sensors=sensors if key == "installed_reports" else len(SIX),
                minutes=n,
                any_motion=int((x > 0).sum()),
                over_three=int((x > 3).sum()),
                over_three_guest=int(((x > 3) & visitors).sum()),
            )
        )
    return rows
