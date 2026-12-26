"""Summarize receipt-level ambiguity separately from the simulated identities."""

import numpy as np
import pandas as pd
from homelearn.runtime import read, save, signature

from .contrast import intervals, ratio, weights
from .receiptcheck import CACHE, SPAN, identity
from .report import EVIDENCE, checksum, csv
from .run import files
from .variant import cohort


def tables(records):
    gates = pd.DataFrame([dict(home=x["home"], **r) for x in records for r in x["gates"]])
    ng = gates.home.nunique()
    counts = gates.drop(columns="home").groupby("rule", as_index=False).sum()
    w = weights(ng)
    measures = []
    before = None
    for name in ["target", "no_intervening_stop", "latest_mode_on", "both"]:
        g = gates[gates.rule == name].sort_values("home")
        metrics = {}
        for key, top, bottom in [
            ("precision", "matched", "reports"),
            ("recall_equipped", "matched", "edits"),
            ("unmatched_per_home", "unmatched", None),
        ]:
            den = g[bottom].to_numpy() if bottom else np.ones(ng)
            est = ratio(w @ g[top].to_numpy(float), w @ den) * (100 if bottom else 1)
            metrics[key] = est
            diff = est - (before or metrics)[key]
            lo, hi, n = intervals(diff)
            measures.append(
                dict(
                    rule=name, metric=key, estimate=est[0], delta_to_target=diff[0], lo=lo, hi=hi, draws=n
                )
            )
        if name == "target":
            before = metrics
    x = pd.DataFrame([r for rec in records for r in rec["windows"]])
    windows = x.groupby("days", as_index=False).sum()
    # The first qualifying sequence per household is primary. Overlaps remain in the raw totals.
    first = []
    for length, g in x.groupby("days"):
        observed = 1 - g.no_window.to_numpy()
        supported = observed - g.first_unclear.to_numpy()
        est = 100 * ratio(w @ g.first_mixed.to_numpy(float), w @ supported)
        lo, hi, n = intervals(est)
        first.append(
            dict(
                days=length,
                seen=observed.sum(),
                classifiable=supported.sum(),
                mixed_pct=est[0],
                lo=lo,
                hi=hi,
                draws=n,
            )
        )
    example = next((r["example"] for r in records if r["example"]), [])
    return dict(
        gates=counts,
        rates=pd.DataFrame(measures),
        windows=windows,
        first=pd.DataFrame(first),
        example=pd.DataFrame(
            example, columns=["home", "day", "t", "mode", "value", "ready", "person", "time"]
        ),
    )


def build():
    m = read(CACHE / "complete.json")
    if m["source"] != identity() or set(m["checks"]) != {c.key for c in cohort("study")}:
        raise ValueError("missing household")
    rows = []
    for c in cohort("study"):
        v = read(CACHE / (c.key + ".json"))
        if (
            v["source"] != m["source"]
            or m["checks"][c.key] != signature(v["data"])
            or v["data"]["home"] != c.key
        ):
            raise ValueError("wrong audit record")
        rows.append(v["data"])
    stamp = {}
    for k, d in tables(rows).items():
        path = EVIDENCE / ("receipt_" + k + ".csv")
        csv(path, d)
        stamp[path.name] = checksum(path)
        print(d.round(5).to_string(index=False))
    save(
        EVIDENCE / "receipt.json",
        dict(
            batch=signature(m["checks"]),
            source=identity(),
            homes=len(rows),
            stats=files(("receiptreport",)),
            tables=stamp,
        ),
    )
    verify()


def verify():
    obj = read(EVIDENCE / "receipt.json")
    if (
        obj["source"] != identity()
        or obj["stats"] != files(("receiptreport",))
        or obj["homes"] != len(cohort("study"))
        or any(checksum(EVIDENCE / k) != x for k, x in obj["tables"].items())
    ):
        raise ValueError("receipt audit sources")

    def load(k):
        return pd.read_csv(EVIDENCE / ("receipt_" + k + ".csv"))

    g = load("gates").set_index("rule")
    v = pd.read_csv(EVIDENCE / "variation_visible.csv")
    ref = v[(v.arm == "remote") & (v.limit_s == 120)].iloc[0]
    for k, j in [
        ("homes", "homes"),
        ("edits", "equipped"),
        ("matched", "linked"),
        ("reports", "reported"),
        ("unmatched", "spurious"),
    ]:
        if g.at["target", k] != ref[j]:
            raise ValueError("wrong baseline")
    if not (
        (g.reports == g.matched + g.unmatched)
        & (g.unmatched_with_off <= g.unmatched)
        & (g.edits == ref.equipped)
        & (g.homes == ref.homes)
        & (g.reports <= ref.reported)
    ).all():
        raise ValueError("change counters")
    w = load("windows")
    if (
        tuple(w.days) != SPAN
        or not (
            (w.windows == w.single + w.mixed + w.unclear)
            & (w.homes == w.first_single + w.first_mixed + w.first_unclear + w.no_window)
            & (w.homes == ref.homes)
        ).all()
    ):
        raise ValueError("episode counters")
    x = load("example")
    if w.loc[w.days == 5, "mixed"].item() > 0 and (
        len(x) != 5
        or x.home.nunique() != 1
        or x.person.nunique() < 2
        or not x.person.gt(0).all()
        or not x.day.diff().dropna().eq(1).all()
        or x.value.max() - x.value.min() > 1
        or x["mode"].nunique() != 1
        or not x.ready.eq(x.t + 120).all()
        or not (x.t - x.time).between(0, 120).all()
    ):
        raise ValueError("invalid five-day example")
    print("verified receipt audit", obj["homes"], signature(obj["tables"]))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "verify"))
    (build if parser.parse_args().action == "build" else verify)()
