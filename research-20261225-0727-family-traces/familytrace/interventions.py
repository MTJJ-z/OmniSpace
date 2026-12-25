"""Pair controlled pulses within the same shell. These are synthetic mechanism checks, not field estimates."""

import numpy as np
import pandas as pd
from homelearn.world.house import sample_profile
from numba import njit

from .building import EXHAUST, HOB, HOOD, PM, SHOWER, TEMP, VAPOUR, _advance, dwelling, saturation
from .cohort import cases
from .comfort import compressor
from .devices import appliances
from .layout import BATH, BED, DOORS, KITCHEN, LIVING, Case, N
from .life import lives


@njit(cache=True)
def _pulse(
    area, flows, conduct, glazing, shell, aspect, links, connected, window, kind, enabled, extract
):
    # A matched 150 min room experiment with only one active source. No occupant feedback.
    minutes = 150
    outside = 34.0 if kind == 0 else 22.0
    start = 30.0 if kind == 0 else 22.0
    weather = np.array([outside, 50.0, 0.0, 12.0, 1.0])
    baseline = np.array([start, saturation(start) * 0.5, 12.0, 420.0, start, 60.0])
    state = np.empty((N, 6))
    state[:] = baseline
    openings = np.zeros(N, np.bool_)
    openings[BED] = window
    power = np.zeros(N)
    signals = np.zeros(6)
    w = np.zeros(16)
    hvac = np.zeros(N)
    delta = np.empty_like(state)
    history = np.empty((minutes + 1, N, 6))
    history[0] = state
    occupied = np.zeros(N)
    electricity = 0.0
    working = False
    flux = flows * connected
    heat = conduct * connected
    for t in range(minutes):
        if enabled and kind == 0 and t < 60:
            watts, hvac[BED], working = compressor(1, 25, state[BED, TEMP], outside, working)
            electricity += watts / 60000
        else:
            hvac[BED] = 0.0
        if kind == 1:
            signals[SHOWER] = 6.5 if enabled and t < 12 else 0.0
            signals[EXHAUST] = 43.0 if extract and t < 25 else 0.0
        if kind == 2:
            signals[HOB] = 1200.0 if enabled and t < 16 else 0.0
            signals[HOOD] = 98.0 if extract and t < 26 else 0.0
            power[KITCHEN] = 0.48 * signals[HOB]
        _advance(
            state,
            delta,
            area,
            glazing,
            shell,
            weather,
            occupied,
            openings,
            power,
            signals,
            w,
            hvac,
            links,
            flux,
            heat,
            aspect,
        )
        history[t + 1] = state
    return history, electricity


def test_bench(b, kind, connected=True, window=False, extract=False):
    def call(enabled):
        return _pulse(
            b.area,
            b.airflow,
            b.conductance,
            b.glazing,
            b.shell,
            b.aspect,
            DOORS,
            connected,
            window,
            kind,
            enabled,
            extract,
        )

    on, electric = call(True)
    off, _ = call(False)
    return on - off, electric


def experiment(case):
    # Reuse area, geometry and thermal parameters for the given home. The three-day
    # schedule here only initializes a Loads object. No activities enter the pulse test.
    life = lives(Case(case.key, case.seed, 3, "bench"))
    if life.profile.home != sample_profile(case.key, case.seed, case.days).home:
        raise RuntimeError("geometry mismatch")
    b = dwelling(appliances(life))
    base, kwh = test_bench(b, 0)
    opened, extra = test_bench(b, 0, window=True)
    no_heat, _ = test_bench(b, 0, connected=False)
    shower, _ = test_bench(b, 1)
    ventilated, _ = test_bench(b, 1, extract=True)
    dry, _ = test_bench(b, 1, connected=False)
    hob, _ = test_bench(b, 2)
    hood, _ = test_bench(b, 2, extract=True)
    clear, _ = test_bench(b, 2, connected=False)
    cooking = hob[:, KITCHEN, PM]
    living = hob[:, LIVING, PM]
    wet = shower[:, BED, VAPOUR]
    temp = base[:, LIVING, TEMP]
    ac = -base[60, BED, TEMP]
    warm = -opened[60, BED, TEMP]
    row = dict(
        home=case.key,
        closed_kwh=kwh,
        open_kwh=extra,
        penalty_kwh=extra - kwh,
        closed_cooling=ac,
        open_cooling=warm,
        closed_per_kwh=ac / kwh,
        open_per_kwh=warm / extra,
        cooling_loss=ac / kwh - warm / extra,
        next_room_cooling=-temp[60],
        no_link_heat=abs(no_heat[:, LIVING, TEMP]).max(),
        living_pm=living.max(),
        isolated_pm=abs(clear[:, LIVING, PM]).max(),
        pm_delay=int(living.argmax() - cooking.argmax()),
        hood_reduction=100 * (1 - hood[:, LIVING, PM].sum() / living.sum()),
        vapour_g_m3=wet.max(),
        isolated_vapour=abs(dry[:, BED, VAPOUR]).max(),
        vapour_after_end=int(wet.argmax() - 12),
        exhaust_reduction=100 * (1 - ventilated[:, BED, VAPOUR].sum() / wet.sum()),
    )
    curve = dict(
        bed_closed=-base[:, BED, TEMP],
        bed_open=-opened[:, BED, TEMP],
        neighbour=-temp,
        disconnected=-no_heat[:, LIVING, TEMP],
        bath_vapour=shower[:, BATH, VAPOUR],
        bed_vapour=wet,
        bed_exhaust=ventilated[:, BED, VAPOUR],
        kitchen_pm=cooking,
        living_pm=living,
        living_hood=hood[:, LIVING, PM],
    )
    return row, curve


def run(group):
    results, curves = zip(*(experiment(c) for c in cases(group)), strict=True)
    out = pd.DataFrame(results)
    if out[["no_link_heat", "isolated_pm", "isolated_vapour"]].abs().to_numpy().max() > 1e-9:
        raise RuntimeError("A disconnected neighbour responded")
    rows = []
    for key in curves[0]:
        arr = np.stack([line[key] for line in curves])
        for t, (lo, mid, hi) in enumerate(np.quantile(arr, [0.1, 0.5, 0.9], axis=0).T):
            rows.append(dict(metric=key, minute=t, p10=lo, p50=mid, p90=hi))
    return out, pd.DataFrame(rows)
