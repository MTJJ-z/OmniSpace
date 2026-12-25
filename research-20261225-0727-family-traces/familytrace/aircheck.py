"""Can the reference cooking pulse produce the direction of a measured three-room response?"""

import argparse

import numpy as np
import pandas as pd
from homelearn.runtime import read, save, signature
from numba import njit

from . import RUNS
from .building import HOB, PM, _advance, dwelling, saturation
from .cohort import cases
from .devices import appliances
from .interventions import test_bench
from .layout import BED, DOORS, KITCHEN, LIVING, Case, N
from .life import lives
from .report import EVIDENCE, checksum, csv
from .run import LOCK, files, identity

DURATION = 16
TAIL = 5
FOLLOW = 60
LENGTH = DURATION + FOLLOW
LOCS = (KITCHEN, LIVING, BED)
DEFER = (0.0, 0.2, 0.4)
MIXING = (1.0, 2.0, 4.0)


def emissions(share):
    """Same total emissions. Test a residual source after the hob is off."""
    if not 0 <= share <= 1:
        raise ValueError(share)
    x = np.zeros(LENGTH)
    x[:DURATION] = 1 - share
    x[DURATION : DURATION + TAIL] = share * DURATION / TAIL
    return x


def exchange(b, multiplier):
    q = b.airflow.copy()
    for i, (a, z) in enumerate(DOORS):
        if LIVING in (a, z) and (KITCHEN in (a, z) or BED in (a, z)):
            q[i] *= multiplier
    # Reject any unstable minute instead of clipping particle concentrations.
    moves = np.bincount(DOORS.flatten(), weights=np.repeat(q, 2), minlength=N)
    if np.any(moves / (b.area * 2.7) + 6 / 60 + 0.004 >= 1):
        raise ValueError("explicit time step too large")
    return q


@njit(cache=True)
def _run(area, flows, conduct, glazing, shell, aspect, doors, opened, source):
    weather = np.array([22.0, 50.0, 0.0, 12.0, 1.0])
    state = np.empty((N, 6))
    state[:] = np.array([22.0, saturation(22.0) * 0.5, 12.0, 420.0, 22.0, 60.0])
    window = np.zeros(N, np.bool_)
    window[KITCHEN] = opened
    power = np.zeros(N)
    driver = np.zeros(6)
    watts = np.zeros(16)
    vacant = np.zeros(N)
    hvac = np.zeros(N)
    delta = np.empty_like(state)
    history = np.empty((len(source), N))
    for t in range(-30, len(source)):
        # Only PM is scored. Hold electrical heat fixed for 16 min. Change the emitted
        # material profile without modifying the frozen solver or its exchange equations.
        driver[HOB] = 1200 * source[t] if t >= 0 else 0.0
        power[KITCHEN] = 576.0 if 0 <= t < DURATION else 0.0
        _advance(
            state,
            delta,
            area,
            glazing,
            shell,
            weather,
            vacant,
            window,
            power,
            driver,
            watts,
            hvac,
            doors,
            flows,
            conduct,
            aspect,
        )
        if t >= 0:
            history[t] = state[:, PM]
    return history


def simulate(b, opened, scale, share):
    flows = exchange(b, scale if opened else 1.0)

    def run(source):
        return _run(b.area, flows, b.conductance, b.glazing, b.shell, b.aspect, DOORS, opened, source)

    blank = run(np.zeros(LENGTH))
    full = run(emissions(share))
    excess = full - blank
    if not np.isfinite(excess).all() or excess.min() < -1e-8 or full.min() < 0:
        raise ValueError("invalid concentration")
    return full[:, LOCS], excess[:, LOCS]


def one(c):
    d = dwelling(appliances(lives(Case(c.key, c.seed, 3, "bench"))))
    ref, _ = test_bench(d, 2)
    for share in DEFER:
        closed, signal = simulate(d, False, 1.0, share)
        if share == 0 and not np.allclose(signal, ref[1 : LENGTH + 1, :, PM][:, LOCS], atol=1e-8):
            raise ValueError("not the baseline")
        for scale in MIXING:
            opened, other = simulate(d, True, scale, share)
            direct = closed[DURATION:].mean(axis=0)
            after = opened[DURATION:].mean(axis=0)
            change = after - direct
            causal = other[DURATION:].mean(axis=0) - signal[DURATION:].mean(axis=0)
            t = np.argmax(closed, axis=0) + 1 - DURATION
            u = np.argmax(opened, axis=0) + 1 - DURATION
            yield dict(
                home=c.key,
                tail=share,
                flow=scale,
                kitchen_change=change[0],
                living_change=change[1],
                bed_change=change[2],
                bed_excess_change=causal[2],
                down_both=int((change[:2] < 0).all()),
                reversal=int((change[:2] < 0).all() and change[2] > 0),
                excess_reversal=int((causal[:2] < 0).all() and causal[2] > 0),
                kitchen_peak=t[0],
                living_peak=t[1],
                open_kitchen_peak=u[0],
                open_living_peak=u[1],
                delayed_all=int(((t[:2] >= 1) & (t[:2] <= 7) & (u[:2] >= 1) & (u[:2] <= 7)).all()),
            )


def source():
    if identity() != read(LOCK):
        raise ValueError("changed baseline")
    return dict(baseline=signature(identity()), script=files(("interventions", "aircheck")))


def run():
    cfg = source()
    df = pd.DataFrame([row for c in cases("replication") for row in one(c)])
    csv(RUNS / "diagnostics/aircheck.csv", df)
    results = []
    for (share, scale), g in df.groupby(["tail", "flow"]):
        r = dict(tail=share, flow=scale, homes=len(g))
        for key in (
            "kitchen_change",
            "living_change",
            "bed_change",
            "bed_excess_change",
            "kitchen_peak",
            "living_peak",
            "open_kitchen_peak",
            "open_living_peak",
        ):
            r[key] = g[key].median()
            if key.endswith("_change"):
                r[key + "_lo"], r[key + "_hi"] = g[key].quantile([0.1, 0.9])
        for key in ("down_both", "reversal", "excess_reversal", "delayed_all"):
            r[key] = g[key].sum()
        results.append(r)
    out = pd.DataFrame(results)
    path = EVIDENCE / "aircheck.csv"
    if cfg != source():
        raise ValueError("script changed")
    csv(path, out)
    save(EVIDENCE / "aircheck.json", dict(source=cfg, table=checksum(path)))
    print(out[[k for k in out.columns if not k.endswith(("_lo", "_hi"))]].round(2).to_string(index=False))
    verify()


def verify():
    m = read(EVIDENCE / "aircheck.json")
    path = EVIDENCE / "aircheck.csv"
    if m["source"] != source() or m["table"] != checksum(path):
        raise ValueError("receipt")
    d = pd.read_csv(path)
    if (
        not d.homes.eq(len(cases("replication"))).all()
        or {(x.tail, x.flow) for x in d.itertuples()} != {(f, q) for f in DEFER for q in MIXING}
        or len(d) != len(DEFER) * len(MIXING)
        or (d.reversal > d.down_both).any()
    ):
        raise ValueError("coverage")
    print("verified", len(d), "paired PM experiments", m["table"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "verify"))
    (run if parser.parse_args().action == "run" else verify)()
