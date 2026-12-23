"""Read-only view over a separate study. Never hands scores to any action path."""

from __future__ import annotations

import gzip
import json
import math
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from . import predict, rare, watching, week
from .series import select_view

DATA = Path(__file__).resolve().parents[1] / "data/rare"


@lru_cache(maxsize=1)
def _load():
    catalog = json.loads((DATA / "catalogue.json").read_bytes())

    def read(key):
        return json.loads(gzip.decompress(predict.checked(DATA / (key + ".json.gz"), catalog[key])))

    results = read("summary")
    weights = read("models")
    if (
        results["selected"] != catalog["choice"]["selected"]
        or catalog["locked"]["selected"] != results["selected"]
        or set(catalog["order"]) != set(weights)
        or any(w["kind"] != k for k, w in weights.items())
    ):
        raise ValueError("两小时专题版本不符")
    return catalog | {"results": results}, weights


def review(model, probabilities):
    """Use the frozen calibration prices, without peeking into the rest of the week."""
    result = []
    spent = False
    for i, score in enumerate(probabilities):
        if not math.isfinite(score) or not 0 <= score <= 1 or i >= 7:
            raise ValueError("无效的观测窗口")
        price = model["prices"][6 - i]
        chosen = not spent and score + 1e-12 >= price
        result.append(dict(p=score, price=price, review=chosen))
        spent |= chosen
    return result


def session(s, models):
    day = s["day"]
    first = day - day % 7
    days = list(range(first, day + 1))

    def visible(i, offset):
        x = select_view(week.inputs(s, i, offset), drop=watching.MASKS[s["mask"]])
        predict.observe_shape(x)
        return x

    openings = [visible(i, 0) for i in days]
    current = visible(day, s["now"]) if s["now"] else openings[-1]
    rows = {}
    for key, model in models.items():
        p = rare.predict(model, current)
        entries = review(model, [rare.predict(model, x) for x in openings])
        if not 0 <= p <= 1:
            raise ValueError("当前时点不可估计")
        rows[key] = dict(now=p, openings=entries)
    return dict(
        cursor=watching.cursor(s),
        nights=[week.NIGHTS[i].title for i in days],
        mask=s["mask"],
        action="quiet",
        rows=rows,
    )


def view(state):
    try:
        archive, models = _load()
    except predict.FAULTS:
        return {"available": False}
    s = state.get("replay") or watching.new_state()
    try:
        current = None if s["fail"] else session(s, models)
    except predict.FAULTS:
        current = None
    return deepcopy(archive) | {"available": True, "current": current}
