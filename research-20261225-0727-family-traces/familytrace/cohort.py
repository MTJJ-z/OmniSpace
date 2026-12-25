"""Input boundary. Old household numbers are available only for the paired panel."""

from functools import cache

from homelearn.runtime import seed_for
from realism.datasets import YEAR, evaluation

from . import PROTOCOL
from .layout import Case


@cache
def cases(group):
    if group == "paired":
        rows = [Case(YEAR.key(i), YEAR.seed_at(i), YEAR.days, group) for i in evaluation()]
    elif group in ("development", "replication"):
        cfg = PROTOCOL[group]
        prefix = "D" if group == "development" else "R"
        rows = [
            Case(f"{prefix}{i + 1:04d}", seed_for(PROTOCOL["id"], cfg["seed"], i), cfg["days"], group)
            for i in range(cfg["households"])
        ]
    else:
        raise ValueError(group)
    if len(rows) != PROTOCOL[group]["households"] or len({c.seed for c in rows}) != len(rows):
        raise ValueError("panel definition changed")
    return tuple(rows)
