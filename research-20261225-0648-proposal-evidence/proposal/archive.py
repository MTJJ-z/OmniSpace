"""Package small, source-controlled summaries. Raw household logs stay under runs/."""

import argparse
import platform
from importlib.metadata import version

import pandas as pd
from homelearn.runtime import read, save

from . import EVIDENCE, ROOT, RUNS
from .freeze import check, normalized
from .traces import render
from .uncertainty import capped, closed
from .verify import GROUPS, ready, require

DATA = EVIDENCE / "tables"
MANIFEST = EVIDENCE / "measurements.json"


def write(frame, name):
    frame.to_csv(DATA / (name + ".csv"), index=False, float_format="%.8f", lineterminator="\n")


def gather(name, simulator=False):
    frames = []
    for group in GROUPS[:2] if simulator else GROUPS:
        path = RUNS / (f"closed-{group}-500" if simulator else group)
        frame = pd.read_csv(path / (name + ".csv"), keep_default_na=False)
        frame.insert(0, "cohort", group)
        frames.append(frame)
    write(pd.concat(frames), name)


def outputs():
    return {
        p.relative_to(ROOT).as_posix(): normalized(p)
        for p in [*sorted(DATA.glob("*.csv")), EVIDENCE / "traces.js"]
    }


def record():
    lock = check()
    require(read(RUNS / "fit/model.json") == read(EVIDENCE / "model.json"), "training differs")
    inputs = {"year": read(RUNS / "audit/year.json")}
    for group in GROUPS:
        folder = RUNS / group
        source = read(folder / "identity.json")
        audit = read(RUNS / "audit" / (group + ".json"))
        require(
            source["lock"] == audit["lock"] == read(folder / "diagnostic-lock.json")["lock"] == lock,
            group,
        )
        require(source["data"] == audit["checksum"] and source["offsets"] == [0, 180], group)
        inputs[group] = dict(source, checks=audit["checks"])
        if group != "bridge":
            closed_source = read((RUNS / f"closed-{group}-500") / "identity.json")
            require(closed_source["lock"] == lock and closed_source["size"] == 500, group)
            inputs[group]["closed"] = closed_source
    require(read(RUNS / "stress/diagnostic-lock.json")["lock"] == lock, "stress lock")
    bridge = ready()
    require(bridge == read(RUNS / "bridge/ready-verified.json"), "bridge changed")
    DATA.mkdir(exist_ok=True)
    for name in ("summary", "pairs", "calibration", "segments", "common", "patterns-summary"):
        gather(name)
    gather("closed", simulator=True)
    for item in ("audit/frequency", "stress/search", "stress/null", "fit/sweep"):
        write(pd.read_csv(RUNS / (item + ".csv")), item.split("/")[-1])
    data = pd.read_csv(RUNS / "stress/cases.csv")
    write(
        data[(data.day <= 7) | ((data.day >= 29) & (data.day <= 37)) | data.day.isin([55, 56])], "cases"
    )
    write(
        pd.DataFrame(
            [dict(cohort=g, origin=i, **r) for g in GROUPS[:2] for i in (1, 181) for r in capped(g, i)]
        ),
        "cap-pairs",
    )
    write(pd.DataFrame([dict(cohort=g, **r) for g in GROUPS[:2] for r in closed(g)]), "closed-pairs")
    (EVIDENCE / "traces.js").write_text(render(), encoding="utf8", newline="\n")
    save(
        MANIFEST,
        dict(
            lock=lock,
            inputs=inputs,
            bridge=bridge,
            files=outputs(),
            environment=dict(
                python=platform.python_version(),
                os=platform.platform(),
                packages={
                    k: version(k)
                    for k in ("pandas", "pyarrow", "numpy", "scipy", "scikit-learn", "pytest")
                },
            ),
        ),
    )


def verify():
    meta = read(MANIFEST)
    require(
        meta["lock"] == check() and meta["files"] == outputs(),
        "frozen study or published results changed",
    )
    frame = pd.read_csv(DATA / "summary.csv")
    require(len(frame) == 84, "unexpected test matrix")
    for r in frame.itertuples():
        require(r.bad6 <= r.six <= r.scored <= r.offers <= r.homes, "invalid denominator")
        require(r.hit + r.quiet <= r.n <= 6 * r.scored, "joint hit")
        require(r.hits60 <= r.triggers60 and abs(r.hits60 / r.demand - r.coverage) < 1e-7, "coverage")
        require(r.n == 0 or abs(r.hit / r.n - r.rate) < 1e-7, "precision")
        if r.budget == "cap":
            require(r.offers <= int(0.4 * r.homes), "too many interruptions")
    print(len(meta["files"]), "artifacts verified", meta["lock"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="Regenerate from full local experiments")
    if parser.parse_args().record:
        record()
    verify()
