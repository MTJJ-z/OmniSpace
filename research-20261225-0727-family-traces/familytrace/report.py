"""Build compact public *audit* tables from sealed simulations. Never pass them to a learner."""

import argparse
from importlib.metadata import version

import numpy as np
import pandas as pd
from homelearn.runtime import read, save, signature, writing

from . import HOUSEHOLD, ROOT, RUNS
from .contrast import compare, delivery
from .interventions import run as pulses
from .ledger import ledger
from .nights import reconcile
from .run import LOCK, files, identity

EVIDENCE = ROOT / "evidence"
GROUPS = ("paired", "replication")
ANALYSIS = ("ledger", "contrast", "interventions", "nights", "report")


def csv(path, frame):
    with writing(path) as tmp:
        frame.to_csv(tmp, index=False, encoding="utf-8", lineterminator="\n", float_format="%.10g")


def checksum(path):
    # Checked-in CSVs are allowed to use the system's line endings.
    return signature(path.read_text("utf-8"))


def analysis_identity():
    upstream = ["realism/evaluate.py", "realism/hourly.py", "evidence/benchmarks.csv"]
    return files(ANALYSIS) | {name: checksum(HOUSEHOLD / name) for name in upstream}


def benchmarks(stats):
    old = pd.read_csv(HOUSEHOLD / "evidence" / "benchmarks.csv").set_index("metric")
    check = stats.set_index("metric").join(old[["revised"]], how="inner")
    if len(check) != 10:
        raise ValueError("reference set")
    if not np.allclose(check.old_definition, check.revised, atol=1e-4):
        raise ValueError(check[["prior", "old_definition", "revised"]])
    return len(check)


def controls():
    stats = []
    for group in GROUPS:
        df, curves = pulses(group)
        csv(RUNS / "diagnostics" / (group + "_pulses.csv"), df)
        csv(RUNS / "diagnostics" / (group + "_curves.csv"), curves)
        for key, values in df.drop(columns="home").items():
            if not np.isfinite(values).all():
                raise ValueError("pulse")
            stats.append(
                dict(
                    panel=group,
                    metric=key,
                    homes=len(values),
                    above_zero=int(values.gt(0).sum()),
                    minimum=values.min(),
                    p10=values.quantile(0.1),
                    median=values.median(),
                    p90=values.quantile(0.9),
                    maximum=values.max(),
                )
            )
    return pd.DataFrame(stats)


def main():
    groups = [ledger(group) for group in GROUPS]
    homes, hours, channels = [pd.concat([g[i] for g in groups], ignore_index=True) for i in range(3)]
    csv(RUNS / "diagnostics" / "households.csv", homes)
    stats, count, hour = compare(homes, hours)
    audit, historical = reconcile(homes)
    csv(RUNS / "diagnostics" / "nights.csv", audit)
    stats["old_definition"] = stats.metric.map(historical).fillna(stats.prior)
    n = benchmarks(stats)
    print("prior metrics matched", n, flush=True)
    frames = dict(
        comparison=stats,
        counts=count,
        hourly=hour,
        links=delivery(channels, "link"),
        channels=delivery(channels, "name"),
        pulses=controls(),
        changed_sleep=audit[audit.sign_changed | audit.tail_changed],
    )
    manifest = dict(
        frozen=signature(read(LOCK)),
        analysis=analysis_identity(),
        prior_matched=n,
        omitted_trip_nights=int(audit.omitted.sum()),
        affected_homes=int(audit.omitted.gt(0).sum()),
        packages={k: version(k) for k in ["numba", "llvmlite"]},
        groups={k: v[-1] for k, v in zip(GROUPS, groups, strict=True)},
        tables={},
    )
    for key, frame in frames.items():
        dest = EVIDENCE / (key + ".csv")
        csv(dest, frame)
        manifest["tables"][dest.name] = checksum(dest)
    save(EVIDENCE / "manifest.json", manifest)
    verify()


def verify():
    m = read(EVIDENCE / "manifest.json")
    if (
        identity() != read(LOCK)
        or signature(identity()) != m["frozen"]
        or m["analysis"] != analysis_identity()
    ):
        raise ValueError("sources changed")
    for name, expected in m["tables"].items():
        if checksum(EVIDENCE / name) != expected:
            raise ValueError("table changed: " + name)
    results = pd.read_csv(EVIDENCE / "comparison.csv").set_index("metric")
    if benchmarks(results.reset_index()) != m["prior_matched"]:
        raise ValueError("baseline")
    totals = pd.read_csv(EVIDENCE / "counts.csv")
    if totals.duplicated(["metric", "panel"]).any():
        raise ValueError("duplicate estimate")
    for row in totals.itertuples():
        value = results.at[row.metric, row.panel]
        if row.denominator == 0:
            if np.isfinite(value):
                raise ValueError("zero denominator")
        else:
            scale = 100 if results.at[row.metric, "unit"] == "%" else 1
            if not np.isclose(value, row.numerator / row.denominator * scale, atol=1e-7):
                raise ValueError(row.metric)
    for table in ["links", "channels"]:
        data = pd.read_csv(EVIDENCE / (table + ".csv"))
        for group in GROUPS:
            if int(data.loc[data.panel == group, "received"].sum()) != m["groups"][group]["packets"]:
                raise ValueError("delivery")
    print("verified", len(results), "metrics", len(m["tables"]), "tables", signature(m["tables"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--verify", action="store_true", help="check the compact tables without reading raw packet files"
    )
    if parser.parse_args().verify:
        verify()
    else:
        main()
