"""Latent human opportunities, independent of telemetry. Nobody operates the remote while asleep."""

import numpy as np
from homelearn.world.calendar import lagged
from homelearn.world.house import stream
from numba import njit
from realism.world import preference

from .layout import BED, CHANGE, DAY, REST, SHOWER, SLEEP, WALK, Life, rises

# One row per opportunity, not per minute. Personal preference is never an input to a packet.
AT, PERSON, COLD, HOT, CHOICE, COOL_SET, HEAT_SET, MEM, DURATION, RETUNE, CONTEXT = range(11)


def opportunities(life: Life):
    n = life.n
    seed = life.case.seed
    rows = []
    for i in range(life.members):
        member_seed = seed if i == 0 else seed + i
        pref = preference(life.profile, member_seed, life.case.days)
        rng = stream(seed, f"comfort-{i}")
        day = np.arange(life.case.days)
        offset = lagged(rng.normal(0, 2.7, len(day)), 0.945, 0)
        if pref.change_day >= 0:
            offset[day >= pref.change_day] += pref.delta
        strain = lagged(rng.normal(0, 1.55, len(day)), 0.73, 0)
        awake = (life.zone[i] == BED) & (life.task[i] != SLEEP) & (life.task[i] != WALK)
        start = rises(awake)
        delay = np.clip(rng.lognormal(1.1, 0.84, len(start)).astype(int), 0, 21)
        at = np.union1d(start + delay, rises(life.task[i] == REST))
        # Already there for a while, e.g. reading before bed or working at home.
        at = np.union1d(at, np.flatnonzero(awake & (rng.random(n) < 0.011)))
        at = at[at < n]
        bias = rng.normal(-0.32, 0.92)
        habitual = rng.random() < 0.25
        for t in at[awake[at]]:
            d = t // DAY
            is_rest = life.task[i, t] == REST
            change = life.task[i, t] == CHANGE
            recent_shower = (life.task[i, max(0, t - 20) : t] == SHOWER).any()
            warm = 0.91 * (i == 0 and life.flags["exercise"][t]) - 0.63 * recent_shower
            drift = offset[d]
            shift = drift * 0.42 - strain[d] - warm
            context = (1.45 if is_rest else bias - 0.71 * change) + pref.demand * 0.83
            if habitual and is_rest:
                context += 1.2
            target = drift + rng.normal(0, pref.jitter) - 0.57 * warm
            memory = rng.random() < pref.recall
            night = is_rest and (t % DAY >= 1110 or t % DAY < 160)
            full = night and rng.random() < pref.night_use
            length = int(rng.integers(340, 530) if full else rng.integers(38, 205))
            adjust = rng.choice([-1, 1]) if rng.random() < 0.15 else 0
            rows.append(
                [
                    t,
                    i,
                    pref.heat_trigger + shift,
                    pref.cool_trigger + shift,
                    rng.random(),
                    pref.cool + target + 0.46 * is_rest,
                    pref.heat + target,
                    memory,
                    length,
                    adjust,
                    context,
                ]
            )
    return np.array(sorted(rows), dtype=float).reshape(-1, 11)


@njit(cache=True)
def decide(row, room, rh, previous, repeat, fan):
    feels = room + 0.038 * (rh - 55)
    cooling = feels > 21.5
    mode = 1 if cooling else 2
    if (cooling and room <= 22) or (not cooling and room >= 21):
        return 0, 0
    gap = (feels - row[HOT] - 0.58 * fan) if cooling else row[COLD] - feels
    chance = 1 / (1 + np.exp(-gap / 1.35)) / (1 + np.exp(-(row[CONTEXT] + 0.92 * repeat)))
    if row[CHOICE] >= chance:
        return 0, 0
    person = int(row[PERSON])
    target = row[COOL_SET] if cooling else row[HEAT_SET]
    if row[MEM] and previous[person, mode]:
        target = previous[person, mode]
    target = int(round(min(30.0, max(16.0, target))))
    previous[person, mode] = target
    return mode, target


@njit(cache=True)
def compressor(mode, target, inside, outside, enabled):
    if not mode:
        return 0.0, 0.0, False
    direction = -1 if mode == 1 else 1
    gap = (target - inside) * direction
    enabled = gap > (-0.32 if enabled else 0.53)
    if not enabled:
        return 24.0, 0.0, False
    electric = min(1410.0, 315.0 + max(0.0, gap) * 211.0)
    lift = max(0.0, (outside - 28) if mode == 1 else (10 - outside))
    cop = max(1.55, 3.4 - 0.071 * lift)
    return electric, electric * cop * direction, True
