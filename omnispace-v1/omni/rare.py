"""Two-hour shadow estimates. Only a series of observations and a branch enter the model."""

from __future__ import annotations

from .light import adjust, flatten_one, logistic, single, tree_value
from .series import ACTION, FIELDS, NAMES, OFFSETS, REVISION, STEPS

PROTOCOL = "on2h-stop-v1"
NOW = (
    "heating",
    "power",
    "bath_occupied",
    "water",
    "door",
    "end_age",
    "drying",
    "weekend",
    "outside",
    "temperature",
    "humidity",
)
SLOW = ("heating", "return30", "bath_occupied", "outside")
WIDTH = len(NAMES) * len(FIELDS)
START = len(OFFSETS) * WIDTH


def active_bucket(current):
    state = current[NAMES.index("heating")]
    return (1 if state[0] > 0 else 0) if state[1] else 2


def compact(values):
    """A small physical context, using only the summary's already visible fields."""
    vector = []
    for key in NOW:
        index = (len(OFFSETS) - 1) * WIDTH + len(FIELDS) * NAMES.index(key)
        vector.extend((float(values[index]), float(values[index + 1])))
    for key in SLOW:
        j = START + NAMES.index(key)
        vector.extend((float(values[j]), float(values[j + len(NAMES)])))
    for i in range(len(OFFSETS) - 1):
        j = i * WIDTH + len(FIELDS) * NAMES.index("heating")
        vector.extend((float(values[j]), float(values[j + 1])))
    vector.extend(float(f) for f in values[-len(ACTION) :])
    return vector


def head(row, values):
    if "rate" in row:
        return row["rate"]
    if "linear" in row:
        increment = sum(a * b for a, b in zip(row["linear"], values, strict=True))
    else:
        increment = sum(tree_value(tree, values) for tree in row["trees"])
    return logistic(row["bias"] + increment)


def combine(probs):
    if len(probs) == 1:
        return probs[0]
    reopen, stay_on, on_after_reopening = probs
    return (1 - reopen) * stay_on + reopen * on_after_reopening


def predict(model, x, action="quiet", *, raw=False):
    if model["version"] != [REVISION, PROTOCOL] or len(x) != STEPS or action not in ACTION:
        raise ValueError("两小时估计版本、长度或分支不符")
    kind = model["kind"]
    if kind == "bins":
        p = model["bins"][active_bucket(x[-1])][ACTION.index(action)]
    elif kind == "persist":
        state = active_bucket(x[-1])
        p = model["rate"] if state == 2 else float(state)
    elif kind == "mean":
        p = model["rate"]
    else:
        observed = [[[single(v) for v in f] for f in moment] for moment in x]
        values = flatten_one(observed, "summary", action, "future")
        if model["compact"]:
            values = compact(values)
        values = list(map(single, values))
        p = combine([head(h, values) for h in model["heads"]])
    return p if raw else adjust(p, model["scale"])
