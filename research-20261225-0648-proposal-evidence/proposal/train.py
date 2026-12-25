"""Estimate coefficients and select thresholds using disjoint development households only."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd
from homelearn.runtime import configure, digest, save, signature
from scipy.special import expit
from sklearn.linear_model import LogisticRegression

from . import RUNS, UPSTREAM
from .panel import read_home
from .policy import FOLLOW, RISK, TUNED, WINDOW, steps, valid
from .scoring import future


def development(path, *, fit):
    panel = read_home(path)[: WINDOW + FOLLOW]
    samples = []
    for contextual in (False, True):
        for p in steps(panel[:WINDOW], contextual):
            if not fit and not valid(p):
                continue
            scores = future(panel, p.day, p.plan)
            samples.append(
                dict(
                    home=path.stem,
                    day=p.day + 1,
                    space="context" if contextual else "logit",
                    hit=scores["hit"],
                    count=scores["n"],
                    **p.features(),
                )
            )
    return samples


def learn(frame, names):
    frame = frame[frame["count"] > 0]
    x = frame[names].to_numpy()
    wins = frame.hit.to_numpy()
    losses = frame["count"].to_numpy() - wins
    # A binomial contribution for each scorable subsequent trigger, with overlapping windows.
    model = LogisticRegression(C=0.25, max_iter=1000, tol=1e-9)
    model.fit(np.vstack([x, x]), np.repeat([1, 0], len(x)), sample_weight=np.r_[wins, losses])
    return {
        "intercept": float(model.intercept_[0]),
        "weights": dict(zip(names, model.coef_[0], strict=True)),
    }


def select(frame, method, model, n_homes):
    if method in ("beta", "discount"):
        score = frame["beta" if method == "beta" else "blocked"]
    else:
        w = model["weights"]
        score = expit(model["intercept"] + frame[list(w)].to_numpy() @ np.array(list(w.values())))
    rows = []
    for k in range(50, 99):
        cutoff = k / 100
        chosen = frame.loc[score >= cutoff].drop_duplicates("home", keep="first")
        total = int(chosen["count"].sum())
        if not total:
            continue
        risk = 1 - float(chosen.hit.sum()) / total
        enough = int((chosen["count"] > 0).sum()) >= 0.2 * n_homes
        rows.append(
            dict(
                method=method,
                cutoff=cutoff,
                homes=len(chosen),
                d30=int((chosen.day <= 30).sum()),
                day=float(chosen.day.median()),
                trials=total,
                risk=risk,
                enough=enough,
                feasible=enough and risk <= RISK,
            )
        )
    candidates = [r for r in rows if r["feasible"]]
    if candidates:
        best = max(candidates, key=lambda r: (r["homes"], r["d30"], -r["risk"]))
    else:
        # Keep the negative evidence visible rather than reporting an empty 'safe' policy.
        best = min((r for r in rows if r["enough"]), key=lambda r: (r["risk"], -r["homes"]))
    best["selected"] = True
    return best, rows


def train(workers, out: Path):
    files = sorted((UPSTREAM / "runs/year/examples").glob("H*.parquet"))
    if [f.stem for f in files] != [f"H{i:04d}" for i in range(1, 1001)]:
        raise ValueError("expected the 1000 annual homes")
    out.mkdir(parents=True, exist_ok=True)
    models, results = {}, []
    with ProcessPoolExecutor(workers, initializer=configure) as pool:
        for fit, paths in ((True, files[:500]), (False, files[500:])):
            chunks = pool.map(partial(development, fit=fit), paths, chunksize=10)
            data = pd.DataFrame.from_records([item for chunk in chunks for item in chunk])
            print("fit" if fit else "select", len(paths), len(data), flush=True)
            if fit:
                names = list(data.columns[5:])
                for space in ("logit", "context"):
                    models[space] = learn(data[data.space == space], names)
            else:
                choices = {}
                for method in TUNED:
                    space = "context" if method == "context" else "logit"
                    best, rows = select(data[data.space == space], method, models[space], len(paths))
                    results.extend(rows)
                    choices[method] = best
                    print(best, flush=True)
    save(
        out / "model.json",
        dict(
            models=models,
            cutoffs={k: v["cutoff"] for k, v in choices.items()},
            selection=choices,
            data=signature([(p.name, digest(p)) for p in files]),
        ),
    )
    pd.DataFrame(results).to_csv(out / "sweep.csv", index=False, float_format="%.8f")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    configure()
    train(args.workers, RUNS / "fit")
