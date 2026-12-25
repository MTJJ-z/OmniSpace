"""Temporal evaluation windows. All methods see the same labels on the same dates."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from homelearn.contracts import DAY, Task
from homelearn.features.catalog import CORE, DISTRACTORS, RICH, VOCABULARY
from homelearn.labels import SUPERVISED
from homelearn.models.registry import MODELS
from homelearn.runtime import ROOT, read, seed_for

PRIORITY = (*CORE, "price", "guests", "exercise", "weekday", "workday")
SETS = {
    "minimal": ("indoor",),
    "core": CORE,
    "rich": RICH,
    **{f"k{i}": PRIORITY[:i] for i in (1, 2, 3, 5, 8, 10)},
    **{f"extra{i}": CORE + DISTRACTORS[:i] for i in (5, 10, 20)},
}


@dataclass(frozen=True)
class Design:
    name: str
    limit: int
    tasks: list[str]
    sizes: list[int]
    horizon: int
    predictors: list[str]
    inputs: list[str]
    anchor: int = 0

    def __post_init__(self):
        if not self.name.replace("-", "").isalnum() or self.limit <= 0 or self.horizon < 1:
            raise ValueError("invalid name or dimensions")
        for group, allowed in [(self.predictors, MODELS), (self.inputs, SETS), (self.tasks, SUPERVISED)]:
            if not group or not set(group) <= set(allowed) or len(set(group)) != len(group):
                raise ValueError(f"invalid experimental choices {group}")
        if not self.sizes or min(self.sizes) < 1 or len(set(self.sizes)) != len(self.sizes):
            raise ValueError("invalid sizes")
        if self.anchor and self.anchor < max(self.sizes):
            raise ValueError("common test origin too early")

    def indices(self, cohort):
        rng = np.random.default_rng(seed_for("study-panel", cohort.seed))
        return rng.permutation(cohort.homes)[: self.limit].tolist()

    @classmethod
    def load(cls, name: str):
        path = Path(name)
        if not path.is_file():
            path = ROOT / "configs" / "studies" / (name + ".json")
        return cls(**read(path))


@dataclass(frozen=True)
class Window:
    train: np.ndarray
    future: np.ndarray
    task: Task

    @property
    def n(self):
        return len(self.train)


class History:
    def __init__(self, table):
        self.data = {name: table[name].to_numpy() for name in table.column_names}
        day = self.data["day"]
        if not np.array_equal(day, np.arange(len(day))):
            raise ValueError("panel must have exactly one row per calendar day")

    @classmethod
    def load(cls, path):
        return cls(pq.read_table(path, use_threads=False))

    def windows(self, design: Design):
        for name in design.tasks:
            task = Task(name)
            ok = np.flatnonzero(np.isfinite(self.data[name]))
            if len(set(self.data["tick"][ok] // DAY)) != len(ok):
                raise ValueError("duplicate effective day")
            for n in design.sizes:
                stop = design.anchor or n
                if len(ok) < stop + design.horizon:
                    continue
                window = Window(ok[stop - n : stop], ok[stop : stop + design.horizon], task)
                ready = "start_ready" if task in (Task.START, Task.MODE, Task.TEMP) else "end_ready"
                times = self.data[ready][window.train]
                if (times <= self.data["tick"][window.train]).any() or times.max() >= self.data["tick"][
                    window.future[0]
                ]:
                    raise ValueError("unsettled label included in training")
                yield window

    def matrix(self, names):
        if not names or any(name not in VOCABULARY for name in names):
            raise ValueError("only approved inputs can be used")
        return np.column_stack([self.data[k] for k in names]).astype(float)
