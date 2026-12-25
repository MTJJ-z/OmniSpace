"""Turn a personal predictor into an immutable, inspectable single-device proposal."""

from dataclasses import dataclass
from functools import cache

import numpy as np

from homelearn.contracts import Kind, Mode
from homelearn.features.catalog import CORE
from homelearn.features.formula import Recipe
from homelearn.models.registry import run
from homelearn.runtime import ROOT, read
from homelearn.service.types import Draft, Fact, Gate, Signal


@cache
def recipe(task, name):
    if name == "core":
        return Recipe(CORE)
    item = read(ROOT / "configs" / "recipes.json")["tasks"][task][name]
    return Recipe.load(item)


def collect(facts):
    keys = facts[0].cue.fields.keys()
    return {k: np.array([fact.cue.fields[k] for fact in facts], dtype=float) for k in keys}


def references(data, temperatures):
    # The whole profile of the grid is derived from observed history, never the next test day.
    grid = {}
    for k, values in data.items():
        finite = values[np.isfinite(values)]
        grid[k] = np.full(len(temperatures), np.median(finite) if len(finite) else np.nan)
    grid["indoor"] = temperatures
    grid["distance"] = np.abs(temperatures - 23)
    if "outdoor" in grid:
        grid["swing"] = temperatures - grid["outdoor"]
    return grid


def typical(values):
    return int(np.floor(np.median(values) + 0.5))


def grid_boundary(temps, labels, direction, grid):
    eligible = direction * (temps[:, None] - grid[None, :]) >= 0
    miss = (~eligible & labels[:, None]).sum(axis=0)
    extra = (eligible & ~labels[:, None]).sum(axis=0)
    # Starting unnecessarily is assigned twice the cost of leaving one manual action.
    losses = miss + 2 * extra
    return int(grid[np.flatnonzero(losses == losses.min())[-1]])


def prepare(facts: list[Fact], day: int, gate: Gate):
    relevant = [f for f in facts if 0 <= day - f.day < gate.max_age and f.evidence.identified]
    if not relevant:
        return None
    natural = [f for f in relevant if f.evidence.natural]
    if len(natural) < gate.min_days:
        return None
    settings = [f for f in relevant if f.evidence.chosen.on]
    if not settings:
        return None
    recent = settings[-9:]
    mode = max((Mode.COOL, Mode.HEAT), key=lambda m: sum(f.evidence.chosen.mode == m for f in recent))
    same = [f for f in settings if f.evidence.chosen.mode == mode]
    if len(same) < gate.min_specific_days:
        return None
    return natural[-60:], same[-max(gate.min_specific_days, 15) :], mode


@dataclass(frozen=True)
class Builder:
    algorithm: str = "statistics"
    book: str = "checked"

    def __post_init__(self):
        if self.algorithm not in ("statistics", "linear", "tabpfn", "forest"):
            raise ValueError("unsupported policy learning method")

    def propose(self, facts: list[Fact], day: int, gate: Gate, active=None) -> Draft | None:
        from homelearn.service.types import Rule

        if any(f.day > day for f in facts) or len({f.day for f in facts}) != len(facts):
            raise ValueError("only past and distinct effective days may be used")
        training = prepare(facts, day, gate)
        if training is None:
            return None
        log, settings, mode = training
        direction = 1 if mode == Mode.COOL else -1
        degree = np.array([f.evidence.chosen.target for f in settings], float)
        starts = np.array([f.cue.indoor for f in settings])
        temps = np.array([f.cue.indoor for f in log])
        positive = np.array([f.evidence.chosen.mode == mode for f in log])
        fallbacks = []
        origin = tuple(sorted({f.day for f in log + settings}))
        anchor = active if active and active.mode == mode else None
        changes = [f for f in settings if f.evidence.kind == Signal.ADJUST]
        if self.algorithm == "statistics":
            target = typical(degree)
            names = ("indoor",)
        else:
            features = recipe("setpoint", self.book)
            obj = collect(settings)
            # Use the predicted center over several representative occupied temperatures.
            q = references(obj, np.quantile(starts, [0.25, 0.5, 0.75]))
            point = run(self.algorithm, features.matrix(obj), degree, features.matrix(q), Kind.REG)
            target = typical(np.clip(point.values, 16, 30))
            names = features.names
            if point.fallback:
                fallbacks.append("target." + point.fallback)
        if anchor and len(changes) >= 3:
            # Setpoint corrections must not authorize a changed trigger, even when thresholds drift.
            target = typical([f.evidence.chosen.target for f in changes[-7:]])
            if (anchor.trigger - target) * direction < 1:
                return None
            threshold = anchor.trigger
        else:
            grid = np.arange(target + 1, 43) if direction > 0 else np.arange(target - 1, 7, -1)
            if not positive.any():
                return None
            if self.algorithm == "statistics":
                threshold = grid_boundary(temps, positive, direction, grid)
            else:
                features = recipe("start", self.book)
                names = tuple(dict.fromkeys((*names, *features.names)))
                origin_data = collect(log)
                q = references(collect(settings), grid)
                forecast = run(
                    self.algorithm,
                    features.matrix(origin_data),
                    positive.astype(float),
                    features.matrix(q),
                    Kind.CLF,
                )
                if forecast.fallback:
                    fallbacks.append("start." + forecast.fallback)
                # Select an interpretable monotone approximation to an arbitrary probability surface.
                expected = forecast.values
                cost = np.r_[0, np.cumsum(expected[:-1])] + 2 * np.cumsum((1 - expected)[::-1])[::-1]
                threshold = int(grid[cost.argmin()])
            supported = starts[(starts - target) * direction >= 1]
            if len(supported) < 3:
                return None
            edge = int(np.floor((supported * direction).min()))
            far = int(np.floor(np.quantile(supported * direction, 0.55)))
            # Limit extrapolation to temperatures actually supported by the user's history.
            threshold = direction * int(np.clip(direction * threshold, edge, far))
        candidate = Rule(mode, int(threshold), target)
        return Draft(
            candidate, day, len(log), len(settings), self.algorithm, names, origin, tuple(fallbacks)
        )
