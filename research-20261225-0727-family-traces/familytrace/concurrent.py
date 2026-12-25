"""Predefined overlaps and reproducible episode selection for the offline replay."""

import numpy as np

from .building import MODE, TANK_W
from .chains import CONTACT
from .layout import BED, DAY, EAT, SHOWER, edges, past


def concurrent(b):
    d = b.loads
    life = d.life
    n = life.n
    evening = np.arange(n) % DAY >= 990
    people = life.members
    meal = (life.task[:people] == EAT).all(axis=0) & evening & (people >= 2)
    hot = b.op(MODE) == 2
    empty = d.occupied[:, BED] == 0
    shower = d["bath.shower.flow"] > 0
    after = ~shower & past(shower, 31)
    heating = b.op(TANK_W) > 0
    light = d["kitchen.light.on"]
    result = {}
    for key, mask in {
        "shared_supper": meal,
        "empty_bed_heat": meal & hot & empty,
        "water_after_bath": meal & after & heating,
        "both": meal & hot & empty & after & heating,
        "both_and_light": meal & hot & empty & after & heating & light,
        "all_heat": hot,
        "heating_empty_room": hot & empty,
        "heating_empty_home": hot & (d.occupied.sum(axis=1) == 0),
        "air_on_empty_room": (b.op(MODE) > 0) & empty,
        "boiler_after_bath": after & heating,
    }.items():
        first = np.flatnonzero(mask)
        result[key] = dict(
            minutes=len(first),
            days=int(mask.reshape(-1, DAY).any(axis=1).sum()),
            first=int(first[0]) if len(first) else -1,
        )
    return result


def samples(b, rings, matched, paired, installed, available):
    """Only example anchors. The order of the cohort and then the clock decides ties."""
    d = b.loads
    life = d.life
    count = d.occupied.sum(axis=1)
    candidate = {}

    def remember(kind, t):
        if 45 <= t < life.n - 46:
            candidate.setdefault(kind, int(t))

    if life.members >= 2:
        for t, j in zip(rings[matched], paired, strict=True):
            when = np.flatnonzero(life.flags["pickup"][t + 1 : t + 8])
            if not len(when):
                continue
            at = t + 1 + when[0]
            if count[at] != count[at - 1]:
                continue
            if installed and j >= 0:
                remember("resumed", t)
                earlier = np.flatnonzero(life.flags["arrival"][max(0, t - 24) : t])
                if len(earlier):
                    a = max(0, t - 24) + earlier[-1]
                    if count[a] > count[a - 1] and d[CONTACT][a]:
                        remember("two_doors", t)
            elif installed:
                remember("unmatched", t)
            elif {"entry.bell.ring", "entry.contact.open"}.issubset(available):
                remember("absent", t)
        a, z = edges(d["bath.shower.flow"] > 0)
        equipped = {"bath.shower.flow", "bath.air.rh", "bath.water_heater.watts"}.issubset(available)
        if equipped:
            for left, t, right in zip(z[:-1], a[1:], z[1:], strict=True):
                if (
                    3 <= t - left <= 16
                    and (b.op(TANK_W)[right : right + 10] > 0).all()
                    and right - t < 20
                ):
                    if np.argmax(life.task[:, left - 1] == SHOWER) != np.argmax(
                        life.task[:, t] == SHOWER
                    ):
                        remember("baton", t)
    if "living.tv.watts" in available:
        tv = d["living.tv.watts"] > 0
        for t in range(DAY, len(tv), DAY):
            if tv[t - 10 : t + 6].all():
                remember("midnight", t)
                break
    return candidate
