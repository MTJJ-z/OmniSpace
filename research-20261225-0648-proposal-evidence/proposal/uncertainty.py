"""Supplementary household resampling. Reapply the joint request cap inside each draw."""

import numpy as np
import pandas as pd

from . import RUNS
from .policy import CAP


def paired_columns(a, b, candidate, ref):
    for name in a:
        d = a[name] - b[name]
        lo, hi = np.quantile(d[1:], [0.025, 0.975])
        yield dict(method=candidate, ref=ref, metric=name, delta=d[0], lo=lo, hi=hi)


def capped(group, origin):
    frame = pd.read_csv(RUNS / group / "offers.csv")
    subset = frame[(frame.origin == origin) & (frame.method.isin(["logit", "legacy15"]))]
    methods = {}
    size = subset.home.nunique()
    total = int(size * CAP)
    # Dates and household IDs determine ordering. Duplicate households are retained in draws.
    draws = np.random.default_rng(251225).integers(size, size=(2000, size))
    draws = np.vstack([np.arange(size), draws])
    for method, rows in subset.groupby("method"):
        data = rows.sort_values("home")
        date = data.day.fillna(121).to_numpy()
        sort_key = (date * size + np.arange(size))[draws]
        order = np.argpartition(sort_key, total - 1, axis=1)[:, :total]
        selected = np.take_along_axis(draws, order, axis=1)
        req = (date[selected] <= 120).sum(axis=1)

        def count(k, data=data, selected=selected):
            return data[k].fillna(0).to_numpy()[selected].sum(axis=1)

        if (req < total).any():
            raise ValueError("not enough repeated observations for matched burden")
        methods[method] = dict(
            median=np.median(date[selected], axis=1),
            rate=count("hit") / count("n"),
            coverage=count("follow_hits") / data.demand.to_numpy()[draws].sum(axis=1),
            quiet=count("quiet") / count("n"),
        )
    yield from paired_columns(methods["logit"], methods["legacy15"], "logit", "legacy15")


def closed(group):
    frame = pd.read_csv(RUNS / f"closed-{group}-500" / "homes.csv")
    size = frame.home.nunique()
    draws = np.random.default_rng(251225).integers(size, size=(2000, size))
    draws = np.vstack([np.arange(size), draws])
    methods = {}
    for method, rows in frame.groupby("method"):
        data = rows.sort_values("home")

        def count(k, data=data):
            return data[k].to_numpy()[draws].sum(axis=1)

        methods[method] = dict(
            rate=count("hit") / count("actions"),
            coverage=count("hit") / count("demand"),
            quiet=count("quiet") / count("actions"),
            offers=count("offers") / size,
            adoption=count("yes") / count("offers"),
            disable=count("disable") / size,
            approval_brier=count("brier") / count("offers"),
        )
    for method, ref in (("logit", "legacy15"), ("pause", "logit"), ("utility", "logit")):
        yield from paired_columns(methods[method], methods[ref], method, ref)
