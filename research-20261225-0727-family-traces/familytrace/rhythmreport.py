"""Compare a household's two halves against other same-size homes with the same member index."""

import argparse

import numpy as np
import pandas as pd
from homelearn.runtime import digest, read, save, signature

from .integrated import BASE, PLAN, cases, targets
from .report import EVIDENCE, checksum, csv
from .rhythms import CACHE, source
from .run import files


def replay():
    tag = source()
    ok = read(CACHE / "complete.json")
    main = read(BASE / "private" / "audit" / "complete.json")
    if tag != ok["source"] or tag["parent"] != main["tag"] or set(main["homes"]) != set(ok["checks"]):
        raise ValueError("incomplete replay")
    data = []
    for c in cases("audit"):
        file = targets(c)[0]
        if digest(file) != main["homes"][c.key]:
            raise ValueError("original record changed")
        rows = read(file)["data"]["rows"]
        item = read(CACHE / (c.key + ".json"))
        r = item["data"]
        if r["home"] != c.key or item["source"] != tag or signature(r) != ok["checks"][c.key]:
            raise ValueError("changed replay")
        for arm in PLAN["arms"]:
            expected = rows[arm]["annual"]
            if any(expected[k] != v for k, v in r["rows"][arm]["check"].items()):
                raise ValueError("calendar totals")
        data.append(r)
    return data, dict(parent=signature(main["homes"]), calendars=signature(ok["checks"]))


def comparisons(df, top, den):
    keys = ["home", "members", "member"]
    if df.duplicated([*keys, "half"]).any():
        raise ValueError("duplicate rate")
    rate = df.assign(value=(df[top] / df[den]).where(df[den] > 0))
    x = rate.pivot(index=keys, columns="half", values="value").dropna().reset_index()
    if set(x.columns) != set(keys + [0, 1]):
        raise ValueError("two halves required")
    x["error"] = abs(x[0] - x[1])
    # Give each person (or household) equal weight, averaging over available controls first.
    for group, cols in [("other_home", ["members", "member"]), ("housemate", ["home"])]:
        if group == "housemate" and (x.member < 0).all():
            continue
        for _, part in x.groupby(cols, sort=True):
            if len(part) < 2:
                continue
            early = part[0].to_numpy()
            late = part[1].to_numpy()
            excess = np.abs(early[:, None] - late[None, :])
            np.fill_diagonal(excess, 0)
            alternative = excess.sum(axis=1) / (len(part) - 1)
            for home, member, own, ctrl in zip(
                part.home, part.member, part.error, alternative, strict=True
            ):
                yield dict(control=group, home=home, member=member, own=own, other=ctrl)


def persistence(records):
    communities = []
    persons = []
    for data in records:
        keys = dict(home=data["home"], members=data["members"])
        persons.extend(dict(**keys, **p) for p in data["person"])
        for name, world in data["rows"].items():
            communities.extend(dict(arm=name, member=-1, **keys, **x) for x in world["half"])
    moments = []

    def score(df, arm, metric, num, den, mult, unit):
        result = pd.DataFrame(comparisons(df, num, den))
        for control, g in result.groupby("control"):
            moments.append(
                dict(
                    arm=arm,
                    metric=metric,
                    unit=unit,
                    control=control,
                    homes=g.home.nunique(),
                    pairs=len(g),
                    own=mult * g.own.mean(),
                    alternative=mult * g.other.mean(),
                    closer_pct=100 * g.own.lt(g.other).mean(),
                    identical_pct=100 * g.own.eq(0).mean(),
                )
            )

    for name, g in pd.DataFrame(communities).groupby("arm"):
        score(g, name, "tv_during_supper", "tv", "supper", 100, "pp")
        score(g, name, "rice_per_week", "rice", "days", 7, "uses/week")
        score(g, name, "washing_per_week", "washer", "days", 7, "uses/week")
    people = pd.DataFrame(persons)
    score(people, "common", "evening_shower_share", "evening", "showers", 100, "pp")
    score(people, "common", "supper_cook_share", "cook", "dinners", 100, "pp")
    return pd.DataFrame(moments)


def schedule(records):
    rows = []
    for name in PLAN["arms"]:
        data = [r["rows"][name] for r in records]
        gaps = np.array([i for y in data for i in y["gaps"]])
        sums = {
            key: sum(y[key] for y in data) for key in ("tv_sup", "supper", "supper_days", "viewing_days")
        }
        rows.append(
            dict(
                arm=name,
                pairs=len(gaps),
                min_gap=gaps.min(),
                q10_gap=np.quantile(gaps, 0.1),
                median_gap=np.median(gaps),
                q90_gap=np.quantile(gaps, 0.9),
                under_6h=int((gaps < 360).sum()),
                **sums,
                overlap_pct=100 * sums["tv_sup"] / sums["supper"],
            )
        )
    return pd.DataFrame(rows)


def run():
    data, batch = replay()
    dwell = (
        pd.DataFrame([x for case in data for x in case["motion"]]).groupby("lower", as_index=False).sum()
    )
    dwell["no_burst_pct"] = 100 * dwell.no_burst / dwell.visits
    dwell["no_later_pct"] = 100 * dwell.no_later / dwell.visits
    tables = dict(stability=persistence(data), intervals=schedule(data), dwelling=dwell)
    receipt = {}
    for k, df in tables.items():
        path = EVIDENCE / ("rhythm_" + k + ".csv")
        csv(path, df)
        receipt[path.name] = checksum(path)
        print(df.round(3).to_string(index=False))
    save(
        EVIDENCE / "rhythm.json",
        dict(batch=batch, source=source(), report=files(("rhythmreport",)), tables=receipt),
    )
    verify()


def verify():
    m = read(EVIDENCE / "rhythm.json")
    if (
        m["source"] != source()
        or m["report"] != files(("rhythmreport",))
        or m["batch"]["parent"] != read(EVIDENCE / "integrated.json")["summary"]["batch"]
        or any(checksum(EVIDENCE / k) != v for k, v in m["tables"].items())
    ):
        raise ValueError("source changed")
    d = pd.read_csv(EVIDENCE / "rhythm_dwelling.csv")
    if not ((d.no_burst <= d.no_later) & (d.no_later <= d.visits)).all():
        raise ValueError("motion coverage")
    x = pd.read_csv(EVIDENCE / "rhythm_intervals.csv").set_index("arm")
    if x.supper.nunique() != 1 or (x.supper_days < x.viewing_days).any():
        raise ValueError("meal coverage")
    limits = pd.read_csv(EVIDENCE / "integrated_annual.csv").set_index("arm")
    if not (x.pairs.loc[limits.index] <= limits.washes).all():
        raise ValueError("washer counts")
    print("verified second replay", signature(m["tables"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "verify"))
    (run if parser.parse_args().action == "run" else verify)()
