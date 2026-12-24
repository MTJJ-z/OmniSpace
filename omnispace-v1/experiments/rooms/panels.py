"""Matched input panels and their segregated scoring tables."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from omni import room_channels as c

from . import families as f
from . import meter
from .inputs import View, resolve
from .metrics import Book

EXPOSURE = 0.32
DIAGNOSTICS = (*c.SCENES, "stale_map", "no_meter", "no_age", "no_history", "no_quality")
MAIN = ("main", "shifted")
HOLD = ("cycling",)


def scenarios(part):
    if part == "fit":
        return ("main", "varied")
    if part == "calibrate":
        return ("main",)
    if part in f.VALID:
        return (*MAIN, *DIAGNOSTICS)
    if part in f.TEST:
        return (*MAIN, *DIAGNOSTICS, *HOLD)
    raise ValueError("未知时期")


def exposure(seed, d):
    """Replace the meter fixture for a whole training household at once.
    No extra rows, targets or realised branch. Household identity is not a feature.
    """
    choose = np.random.default_rng((seed, 88)).uniform(size=len(d.cohort("fit"))) < EXPOSURE
    return np.repeat(choose, len(d.days("fit")))


def blank(view, selector):
    state = view.state.copy()
    state[selector] = c.MISSING
    known = state == c.OK
    return View(
        np.where(known, view.values, np.float32(0)),
        np.where(known, view.age, np.uint8(0)),
        state,
        view.layout,
    )


def without(view, kind):
    if kind == "no_age":
        return replace(view, age=np.zeros_like(view.age))
    if kind == "no_history":
        return blank(view, np.s_[:, :, :-1])
    if kind == "no_quality":
        state = np.where(view.state == c.OK, c.OK, c.MISSING).astype(np.uint8)
        return replace(view, state=state)
    if kind == "no_meter":
        power = c.BATH.index("power")
        return blank(view, np.s_[:, (power, power + c.WIDTH), :])
    raise ValueError("未知字段对照")


def cycling(rows, seed, part):
    """Unseen power stress. A variable heating element can run at low duty,
    and drying can demand more power than the heating element.
    """
    if part not in f.TEST:
        raise ValueError("仅保留作最终压力测试")
    rng = f.stream(seed, part, 52)
    out = rows.values.copy()
    for j in (0, c.WIDTH):
        power = out[:, j + c.BATH.index("power")]
        heat = out[:, j + c.TARGET]
        dry = out[:, j + c.BATH.index("drying")]
        duty = rng.choice([0.12, 0.31, 0.56, 0.82], size=power.shape, p=[0.30, 0.32, 0.23, 0.15])
        power += heat * (duty - 1.0) * f.HEATING_W + dry * (1380 - f.DRY_W)
    return resolve(replace(rows, values=out))


def build(seed, design, part):
    """Used only by the sealing step. Do not pass raw packets to a learner."""
    raw, truth, shared = meter.panel(seed, design, part)
    main = resolve(raw)
    power = c.BATH.index("power")
    meter_only = (main.state[:, c.TARGET, -1] != c.OK) & (main.state[:, power, -1] == c.OK)
    book = Book(
        truth.labels(),
        truth.home,
        truth.day,
        truth.season,
        truth.rare,
        truth.neighbour,
        shared,
        raw.edit,
        meter_only,
    )
    book.check()
    cases = {"main": main}
    if part != "calibrate":
        disturbed, labels, _ = meter.panel(seed, design, part, "shifted")
        for key, v in truth.arrays().items():
            if not np.array_equal(v, labels.arrays()[key]):
                raise ValueError("回路干预改变了评分标签")
        if part == "fit":
            swap = exposure(seed, design)
            x = raw.values.copy()
            x[swap] = disturbed.values[swap]
            cases["varied"] = resolve(replace(raw, values=x))
        else:
            cases["shifted"] = resolve(disturbed)
            for scene, name in enumerate(c.SCENES):
                cases[name] = resolve(raw.condition(scene))
            cases["stale_map"] = resolve(raw.condition(c.MOVE), diagnostic_old_map=True)
            for key in DIAGNOSTICS:
                if key.startswith("no_"):
                    cases[key] = without(main, key)
            if part in f.TEST:
                reference, _, _ = meter.panel(seed, design, part, "fixed")
                cases["cycling"] = cycling(reference, seed, part)
    if set(cases) != set(scenarios(part)):
        raise AssertionError("对照条件不完整")
    return cases, book
