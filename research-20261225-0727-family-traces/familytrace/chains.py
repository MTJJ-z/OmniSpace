"""Audit interrupted cooking and re-entry using separate, anonymous receipt and simulated clocks."""

import numpy as np

from .building import Building
from .layout import BED, DAY, MOVING, SLEEP, edges, rises
from .panel import Panel
from .sensors import Observations

BELL = "entry.bell.ring"
CONTACT = "entry.contact.open"
STOVE = "kitchen.hob.watts"


def at_packets(obs: Observations, key):
    code = obs.channels().get(key)
    if code is None:
        return np.empty(0, dtype=obs.packets.dtype)
    return obs.packets[obs.packets["channel"] == code]


def sequence(times, door, stove_time, power, unit):
    """High before ring, then low, open door and resume. The low state must begin before the door."""
    matches = np.zeros(len(times), bool)
    for i, t in enumerate(times):
        before = stove_time.searchsorted(t, side="right") - 1
        if before < 0 or power[before] < 650 or t - stove_time[before] > 25 * unit:
            continue
        # Require a new report of reduced power. Unreported and never-installed are not true negatives.
        low = before + 1
        if low == len(power) or stove_time[low] > t + 5 * unit or not (90 < power[low] < 500):
            continue
        pos = door.searchsorted(stove_time[low])
        if pos == len(door) or door[pos] > t + 7 * unit:
            continue
        after = stove_time.searchsorted(door[pos], side="right")
        end = stove_time.searchsorted(t + 13 * unit, side="right")
        matches[i] = np.any(power[after:end] > 650)
    return matches


def paired_matches(real, reports, max_delay):
    j = 0
    paired = []
    for t in real:
        while j < len(reports) and reports[j] < t:
            j += 1
        if j < len(reports) and reports[j] <= t + max_delay:
            paired.append(t)
            j += 1
    return len(paired)


def interrupt(p: Panel, obs: Observations):
    n = len(p.hob)
    if p.step != 1:
        raise ValueError("fine intervals required")
    clock = np.arange(n)
    rings = rises(p.bell)
    rings = rings[(rings > 25) & (rings + 13 < n)]
    matched = sequence(rings, clock[p.door], clock, p.hob, 1)
    shifted = rings[rings + 7 * DAY + 13 < n]
    control = sequence(shifted + 7 * DAY, clock[p.door], clock, p.hob, 1)
    stable = 0
    for t in rings[matched]:
        opening = t + 1 + np.argmax(p.door[t + 1 : t + 8])
        stable += int(p.total_present[t - 1] == p.total_present[opening])
    cover = {BELL, CONTACT, STOVE}.issubset(obs.channels())
    # No identity, arrival labels or population counts in this view.
    bell = at_packets(obs, BELL)
    door = at_packets(obs, CONTACT)
    stove = at_packets(obs, STOVE)
    seen = bell["received_s"][bell["value"] > 0]
    dt = door["received_s"][door["value"] > 0]
    received = sequence(seen, dt, stove["received_s"], stove["value"], 60)
    truth = rings[matched]
    seen_chain = seen[received]
    return dict(
        rings=len(rings),
        chain=int(matched.sum()),
        chain_stable=stable,
        controls=len(shifted),
        chain_shifts=int(control.sum()),
        chain_paired=int(matched[: len(shifted)].sum()),
        coarse_bell=int(np.count_nonzero(rings % 10 == 0)),
        trio=int(cover),
        visible_chain=int(cover) * len(truth),
        reported_chain=len(seen_chain),
        matched_chain=paired_matches(truth * 60, seen_chain, 120),
        example_ring=int(truth[0]) if len(truth) else -1,
    )


def activity_metrics(p: Panel, b: Building, obs: Observations):
    d = b.loads
    life = d.life
    other_motion = np.zeros(life.n, bool)
    for i in range(1, len(life.zone)):
        here = life.zone[i] == BED
        other_motion |= here & (life.task[i] != SLEEP) & (MOVING[life.task[i]] | ~np.r_[True, here[:-1]])
    overlap = (life.task[0] == SLEEP) & (life.zone[0] == BED) & other_motion
    same_task = life.task[:, DAY::DAY] == life.task[:, DAY - 1 : -1 : DAY]
    a, z = edges(p.shower > 0)
    hot_tail = 0
    for t in z[z + 15 <= len(p.shower)]:
        hot_tail += int((p.heater[t : t + 15] > 0).all() and not np.any(p.shower[t : t + 15]))
    any_motion = at_packets(obs, "bedroom.presence.motion")
    state = any_motion["received_s"][any_motion["value"] > 0] // 60
    active = np.flatnonzero(overlap)
    i = np.searchsorted(state, active)
    # Positives within the next 2 min. This is visibility, not a PIR sensitivity estimate.
    visible = (
        int(((i < len(state)) & (state[i.clip(max=len(state) - 1)] - active <= 2)).sum())
        if len(state)
        else 0
    )
    held = life.flags["wait"]
    count = d.occupied.sum(axis=1)
    static = np.r_[False, count[1:] == count[:-1]]
    minutes = p.step
    raw = p.door & static
    adjacent = (p.temperature < 25) & (p.outside > 27) & (p.in_room > 0)
    row = dict(
        pickups=int(life.flags["pickup"].sum()),
        constant_door=int(raw.sum()),
        constant_pickup=int((raw & life.flags["pickup"]).sum()),
        showers=len(a),
        waits=int((held > 0).sum()),
        wait_total=int(held.sum()),
        moving_shared=int(overlap.sum()),
        pir_shared=int((overlap & p.pir).sum()),
        moving_w_sensor=len(active) if len(any_motion) else 0,
        reported_shared=visible,
        shower_tail15=hot_tail,
        installed=len(obs.probes),
        packets=len(obs.packets),
        off_when_outdoor_hot=int((adjacent & ~p.fan).sum()),
        cool_despite_hot=int(adjacent.sum()),
        empty_lamp_minutes=int((p.lamp & ~p.bath_occupied).sum()) * minutes,
        same_task_midnights=int(same_task[: life.members].sum()),
    )
    return row | interrupt(p, obs)
