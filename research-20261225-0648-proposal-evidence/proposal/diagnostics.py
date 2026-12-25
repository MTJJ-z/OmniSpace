"""Controlled failures and score diagnostics, separate from tuning."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd
from homelearn.contracts import Action, Mode
from homelearn.runtime import configure, read, save
from homelearn.service.types import MASKED, Cue, Fact, Observation, Signal

from . import EVIDENCE, RUNS
from .freeze import check
from .learner import ShortRule, Tracker
from .metrics import calibration
from .panel import QUIET, Evening, read_home
from .policy import METHODS, WINDOW, assess, choose, probability, steps, valid
from .scoring import future


def event(i, target, indoor=29, outside=32):
    cue = Cue(i, i * 144 + 110, {"indoor": indoor, "outdoor": outside})
    obs = Observation(Signal.MANUAL, Action(Mode.COOL, target)) if target else QUIET
    return Evening(i, cue, obs, bool(target), Mode.COOL if target else None)


def interventions(model):
    rows = []
    for case, actions in {
        "stable": [25] * 90,
        "alternating": [25, None] * 45,
        "front": [25] * 5 + [None] * 85,
        "drift": [25] * 30 + [21] * 60,
        "masked": [25] * 30 + [21] * 60,
    }.items():
        track = Tracker(ShortRule())
        for i, setting in enumerate(actions):
            e = event(i, setting)
            masked = case == "masked" and i >= 30
            point = track.close(i, e.cue, MASKED if masked else e.result)
            draft = track.trial
            rows.append(
                dict(
                    case=case,
                    day=i + 1,
                    observable="masked" if masked else setting or "quiet",
                    trial=track.trials,
                    target=draft.plan.rule.target if draft else None,
                    scored_target=point.plan.rule.target if point else None,
                    n=point.n if point else None,
                    wins=point.wins if point else None,
                    mass=point.mass if point else None,
                    beta=point.beta if point else None,
                    p=probability(point, model["models"]["logit"]) if point else None,
                    eligible=bool(point and assess("logit", point, model)),
                )
            )
    return rows


def scan(rng, repetitions=5000):
    # All 64 binary features are independent of outcomes. Each selects 20 of 40 trials.
    estimates = {k: [] for k in (1, 8, 64)}
    for _ in range(repetitions):
        y = rng.random(80) < 0.6
        order = rng.random((2, 64, 40)).argsort(axis=2)[:, :, :20]
        fit = y[:40][order[0]].mean(axis=1)
        new = y[40:][order[1]].mean(axis=1)
        for k, records in estimates.items():
            idx = fit[:k].argmax()
            records.append((fit[idx], new[idx]))
    for k, records in estimates.items():
        train, test = np.array(records).T
        yield dict(
            k=k,
            experiments=len(records),
            apparent=train.mean(),
            future=test.mean(),
            pass_train=(train >= 0.8).mean(),
            pass_new=(test >= 0.8).mean(),
        )


def null_run(seed, model):
    rng = np.random.default_rng(seed)
    u = rng.random(180)
    rows = []
    for kind in ("independent", "persistent"):
        series = []
        for i, draw in enumerate(u):
            chance = 0.6 if not i or kind == "independent" else (0.9 if series[-1].started else 0.15)
            series.append(event(i, 25 if draw < chance else None))
        choices = choose(series[:WINDOW], str(seed), model)
        for method in METHODS:
            ask = choices.get(method)
            y = future(series, ask.day, ask.plan) if ask else {}
            rows.append(
                dict(
                    case=kind,
                    method=method,
                    requests=int(bool(ask)),
                    day=ask.day + 1 if ask else None,
                    starts=sum(e.started for e in series),
                    hits=y.get("hit", 0),
                    n=y.get("n", 0),
                )
            )
    return rows


def null_study(model, out, workers):
    seeds = np.random.SeedSequence(251225).generate_state(1000)
    with ProcessPoolExecutor(workers, initializer=configure) as pool:
        groups = pool.map(partial(null_run, model=model), seeds, chunksize=10)
        data = pd.DataFrame([row for g in groups for row in g])
    agg = data.groupby(["case", "method"]).agg(
        requests=("requests", "sum"),
        day=("day", "median"),
        homes=("case", "size"),
        starts=("starts", "mean"),
        hits=("hits", "sum"),
        n=("n", "sum"),
    )
    agg["start_rate"] = agg.starts / 180
    agg["rate"] = agg.hits / agg.n
    agg.to_csv(out / "null.csv", float_format="%.8f")
    print(agg.to_string())


def same_five(rows):
    if len(rows) != 5 or not rows[0].result.chosen.on or any(e.result != rows[0].result for e in rows):
        return False
    indoor = [e.cue.indoor for e in rows]
    outside = [e.cue.fields.get("outdoor", np.nan) for e in rows]
    return np.ptp(indoor) <= 2 and (not np.isfinite(outside).all() or np.ptp(outside) <= 3)


def inspect(path, model):
    series = read_home(path)[:180]
    window = series[:WINDOW]
    first = next((e.day for e in window if e.result.chosen.on), WINDOW)
    five = next((i + 1 for i in range(4, len(window)) if same_five(window[i - 4 : i + 1])), None)
    manual = [e for e in window if e.result.chosen.on]
    day15 = manual[14].day + 1 if len(manual) >= 15 else None
    bad = None
    if day15:
        history = [
            Fact(e.cue, e.result) for e in window[max(0, day15 - 35) : day15] if e.result.natural
        ]
        plan = ShortRule().propose(history)
        if plan:
            bad = sum(plan.fires(f.cue) and not plan.hit(f.evidence) for f in history)
    scores = []
    eligible = None
    for p in steps(window, False):
        if not valid(p):
            continue
        prob = probability(p, model["models"]["logit"])
        if eligible is None and assess("logit", p, model):
            eligible = p.day + 1
        labels = future(series, p.day, p.plan)
        if labels["n"]:
            scores.append((p.beta, p.discounted, prob, p.wins / p.n, labels["hit"], labels["n"]))
    return (
        dict(
            home=path.stem,
            first_manual=first + 1 if first < WINDOW else None,
            first_five_end=five,
            five_from_start=bool(five and five == first + 5),
            day15=day15,
            alternatives=bad,
            ask=eligible,
        ),
        scores,
    )


def diagnostic(folder, out, model, workers):
    files = sorted(folder.glob("H*.parquet"))
    with ProcessPoolExecutor(workers, initializer=configure) as pool:
        records = pool.map(partial(inspect, model=model), files, chunksize=8)
        cases, scores = zip(*records, strict=True)
    case = pd.DataFrame(cases)
    case.to_csv(out / "patterns.csv", index=False)
    rows = []
    for name, group, until in (
        ("first_five", case[case.five_from_start], "first_five_end"),
        ("any_five", case[case.first_five_end.notna()], "first_five_end"),
        ("counter_at15", case[case.alternatives >= 4], "day15"),
        ("clean_at15", case[case.alternatives == 0], "day15"),
    ):
        rows.append(
            dict(
                group=name,
                total=len(case),
                homes=len(group),
                reached=(group.ask <= group[until]).sum(),
                same_day=(group.ask == group[until]).sum(),
                never=group.ask.isna().sum(),
            )
        )
    pd.DataFrame(rows).to_csv(out / "patterns-summary.csv", index=False)
    values = np.array([s for group in scores for s in group])
    if not len(values):
        return
    hit, count = values[:, -2:].T
    rows = []
    for i, method in enumerate(("beta", "discount", "logit", "raw")):
        p = values[:, i]
        bins = calibration(p, hit, count)
        brier = (hit @ (1 - p) ** 2 + (count - hit) @ p**2) / count.sum()
        ece = sum(b["n"] * abs(b["observed"] - b["predicted"]) for b in bins) / count.sum()
        rows.append(
            dict(
                method=method,
                points=len(p),
                n=count.sum(),
                observed=hit.sum() / count.sum(),
                mean_p=p @ count / count.sum(),
                brier=brier,
                ece=ece,
            )
        )
    pd.DataFrame(rows).to_csv(out / "common.csv", index=False, float_format="%.8f")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--examples", type=Path)
    parser.add_argument("--name", default="stress")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    if not args.name.replace("-", "").replace("_", "").isalnum():
        parser.error("invalid name")
    configure()
    lock = check()
    model = read(EVIDENCE / "model.json")
    out = RUNS / args.name
    out.mkdir(parents=True, exist_ok=True)
    if args.examples:
        diagnostic(args.examples, out, model, args.workers)
    else:
        pd.DataFrame(interventions(model)).to_csv(out / "cases.csv", index=False, float_format="%.8f")
        pd.DataFrame(scan(np.random.default_rng(251225))).to_csv(
            out / "search.csv", index=False, float_format="%.8f"
        )
        null_study(model, out, args.workers)
    save(out / "diagnostic-lock.json", {"lock": lock})
