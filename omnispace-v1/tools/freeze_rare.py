"""Package the locked aggregate and first-cohort parameters, without trial rows."""

import argparse
import gzip
import json
from pathlib import Path
from statistics import mean

from experiments import seal
from experiments.rare import domains, locked, models, run


def pack(root, target):
    locked.verify(root, False)
    choice = seal.read_json(root / "selection.json")["choice"]
    groups = domains.designs()
    costs = [seal.read_json(domains.folder(root, g) / "cost.json") for g in groups]
    ranked = [r["name"] for r in choice["ranked"]]
    if set(ranked) != set(models.CANDIDATES):
        raise ValueError("选型清单不符")
    perf = {
        name: {
            key: mean(c[name][key] for c in costs) for key in ("seconds", "bytes", "p50_ms", "p95_ms")
        }
        for name in ranked
    }
    report = seal.read_json(root / "results.json")
    catalog = dict(
        locked=seal.read_json(root / "completed.json"),
        order=ranked,
        choice=choice,
        costs=perf,
        seeds=[g.seed for g in groups],
        first=groups[0].seed,
        draws=locked.compare.DRAWS,
        households=dict(
            test_time=sum(g.warm for g in groups), test_unseen=sum(g.unseen for g in groups)
        ),
    )
    weights = run.read_candidates(domains.folder(root, groups[0]))
    target.mkdir(exist_ok=True, parents=True)
    for key, data in (("summary", report), ("models", weights)):
        path = target / (key + ".json.gz")
        raw = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        path.write_bytes(gzip.compress(raw, mtime=0))
        catalog[key] = seal.digest(path)
    seal.write_json(target / "catalogue.json", catalog)
    print("selection", catalog["locked"]["selection"], "weights", len(weights))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("runs/rare"))
    parser.add_argument("--out", type=Path, default=seal.ROOT / "data/rare")
    args = parser.parse_args()
    pack(args.root, args.out)
