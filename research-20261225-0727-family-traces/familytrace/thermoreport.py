"""Audit pre-start conditions under the same ambient tests at the gateway and inside the simulator."""

import argparse

import numpy as np
import pandas as pd
from homelearn.runtime import read, save, signature

from .environment import CACHE, CHANNELS, MODES, version
from .report import EVIDENCE, checksum, csv
from .run import files
from .variant import cohort


def collect():
    done = read(CACHE / "complete.json")
    if done["source"] != version() or set(done["checks"]) != {c.key for c in cohort("study")}:
        raise ValueError("incomplete replay")
    result = []
    for home, h in done["checks"].items():
        row = read(CACHE / (home + ".json"))
        if row["source"] != done["source"] or row["data"]["home"] != home or signature(row["data"]) != h:
            raise ValueError("changed replay")
        if row["data"]["equipped"]:
            result.append(row["data"])
    return result, signature(done["checks"])


def eligible(x, rule):
    return rule == "clock" or (
        CHANNELS[0] in x["channels"] and (rule == "indoor" or CHANNELS[1] in x["channels"])
    )


def known(w, rule):
    if rule == "clock":
        return True
    return None not in w["inside"] and (rule == "indoor" or None not in w["outside"])


def true_range(w, rule):
    if rule == "clock":
        return True
    return w["true_inside"] <= 2 and (rule == "indoor" or w["true_outside"] <= 4)


def summarize(records):
    examples = []
    rows = []
    for rule in MODES:
        homes = [h for h in records if eligible(h, rule)]
        base = [w for h in homes for w in h["windows"]]
        complete = [w for w in base if known(w, rule)]
        comparable = [w for w in complete if w["label"] != "unclear"]
        selected = [w for w in complete if w["matches"][rule]]
        first = []
        shown = set()
        for h in homes:
            matched = next((w for w in h["windows"] if w["matches"][rule]), None)
            if matched is None:
                continue
            first.append(matched)
            verified = matched["label"] != "unclear" and true_range(matched, rule)
            if matched["label"] == "mixed" and verified not in shown:
                shown.add(verified)
                i = matched["index"]
                for j, record in enumerate(h["records"][i : i + 5]):
                    sec = record["t"] % 86400
                    examples.append(
                        dict(
                            rule=rule,
                            home=h["home"],
                            confirmed=verified,
                            true_indoor_range=matched["true_inside"],
                            true_outdoor_range=matched["true_outside"],
                            day=record["day"] + 1,
                            clock=f"{sec // 3600:02d}:{sec // 60 % 60:02d}:{sec % 60:02d}",
                            mode=record["mode"],
                            setting=record["value"],
                            person=record["person"],
                            indoor=matched["inside"][j],
                            outdoor=matched["outside"][j],
                        )
                    )
        rows.append(
            dict(
                rule=rule,
                installed=len(homes),
                candidates=len(base),
                recent=len(complete),
                selected=len(selected),
                first=len(first),
                first_confirmed=sum(w["label"] != "unclear" and true_range(w, rule) for w in first),
                first_confirmed_mixed=sum(w["label"] == "mixed" and true_range(w, rule) for w in first),
                **{k: sum(w["label"] == k for w in first) for k in ("single", "mixed", "unclear")},
                checkable=len(comparable),
                confirmed=sum(w["matches"][rule] and true_range(w, rule) for w in comparable),
                over_included=sum(w["matches"][rule] and not true_range(w, rule) for w in comparable),
                missed=sum(not w["matches"][rule] and true_range(w, rule) for w in comparable),
                excluded=sum(not w["matches"][rule] and not true_range(w, rule) for w in comparable),
            )
        )
    return pd.DataFrame(rows), pd.DataFrame(examples)


def build():
    homes, stamp = collect()
    stats, example = summarize(homes)
    tables = {}
    for k, data in (("context", stats), ("examples", example)):
        path = EVIDENCE / ("temperature_" + k + ".csv")
        csv(path, data)
        print(data.to_string(index=False))
        tables[path.name] = checksum(path)
    save(
        EVIDENCE / "temperature.json",
        dict(source=version(), batch=stamp, report=files(("thermoreport",)), tables=tables),
    )
    verify()


def verify():
    stamp = read(EVIDENCE / "temperature.json")
    if (
        stamp["source"] != version()
        or stamp["report"] != files(("thermoreport",))
        or any(checksum(EVIDENCE / k) != v for k, v in stamp["tables"].items())
    ):
        raise ValueError("changed sources")
    rows = pd.read_csv(EVIDENCE / "temperature_context.csv").set_index("rule")
    parent = pd.read_csv(EVIDENCE / "receipt_windows.csv").set_index("days").loc[5]
    for key, ref in [
        ("selected", "windows"),
        ("installed", "homes"),
        ("single", "first_single"),
        ("mixed", "first_mixed"),
        ("unclear", "first_unclear"),
    ]:
        if rows.at["clock", key] != parent[ref]:
            raise ValueError("replay mismatch")
    if not (rows["first"] == rows.single + rows.mixed + rows.unclear).all():
        raise ValueError("inconsistent partitions")
    for k in ("selected", "installed", "first", "candidates", "recent", "checkable"):
        if not rows.loc[list(MODES), k].is_monotonic_decreasing:
            raise ValueError("nested filters")
    if not (
        (rows.checkable == rows.confirmed + rows.over_included + rows.missed + rows.excluded)
        & (rows.selected >= rows.confirmed + rows.over_included)
        & (rows.recent >= rows.checkable)
        & (rows.candidates >= rows.recent)
        & (rows.recent >= rows.selected)
    ).all():
        raise ValueError("temperature counts")
    if not (
        (rows.first_confirmed <= rows.single + rows.mixed)
        & (rows.first_confirmed_mixed <= rows.mixed)
        & (rows.first_confirmed_mixed <= rows.first_confirmed)
    ).all():
        raise ValueError("invalid first confirmed windows")
    for (key, confirmed), df in pd.read_csv(EVIDENCE / "temperature_examples.csv").groupby(
        ["rule", "confirmed"]
    ):
        if confirmed != true_range(
            dict(true_inside=df.true_indoor_range.iloc[0], true_outside=df.true_outdoor_range.iloc[0]),
            key,
        ):
            raise ValueError("mislabeled temperature example")
        if (
            len(df) != 5
            or df.home.nunique() != 1
            or df.person.nunique() < 2
            or not df.day.diff().dropna().eq(1).all()
            or df.setting.max() - df.setting.min() > 1
            or df["mode"].nunique() != 1
        ):
            raise ValueError("example boundary")
        for j, limit in enumerate((2, 4)):
            values = df[("indoor", "outdoor")[j]]
            if MODES.index(key) > j and (values.isna().any() or np.ptp(values.to_numpy()) > limit):
                raise ValueError("outside the stated range")
    print("verified temperatures", signature(stamp["tables"]))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("build", "verify"))
    (build if cli.parse_args().action == "build" else verify)()
