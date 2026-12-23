"""Verify cached validations against exported weights and measure the same portable path."""

import argparse
from functools import partial
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits

from omni.light import score_light
from omni.net_runtime import score_graph
from omni.series import ACTION

from .compare import cached, directory, read_report
from .inference import Predictor
from .seal import DEFAULT, development, digest, read_json, write_json
from .train import VALIDATION, open_model, timings


def audit(root):
    if (root / "opened.json").exists():
        raise PermissionError("已开封")
    dev = read_json(root / "validation.json")
    inputs = {k: development(root, k) for k in VALIDATION}
    results = {}
    with threadpool_limits(limits=1):
        for n in dev["rank"]:
            checks = []
            for s in dev["models"][n]["seeds"]:
                report = read_report(root, n, s)
                folder = directory(root, n, s)
                specification = open_model(folder)
                run = Predictor(specification)
                score = score_graph if run.net is not None else score_light
                record = dict(
                    seed=s, cache=digest(folder / "dev.npz"), model=report["model"], checks=[]
                )
                for split, data in inputs.items():
                    x, a = data["x"], data["action"]
                    for mode in ("raw", "calibrated"):
                        expected = cached(root, n, s, mode, split)
                        current = run(x, a, mode)
                        error = float(np.abs(current - expected).max())
                        ids = np.linspace(0, len(x) - 1, 32, dtype=int)
                        rows = x[ids].tolist()
                        out = np.array(
                            [
                                list(
                                    score(
                                        specification, row, ACTION[i], calibrated=mode == "calibrated"
                                    ).values()
                                )
                                for row, i in zip(rows, a[ids], strict=True)
                            ]
                        )
                        portable_error = float(np.abs(out - expected[ids]).max())
                        if max(error, portable_error) > 4e-6:
                            raise ValueError((n, s, split, mode, error, portable_error))
                        record["checks"].append(
                            dict(
                                split=split,
                                mode=mode,
                                n=len(x),
                                max_error=error,
                                portable_n=len(ids),
                                portable_max_error=portable_error,
                            )
                        )
                record["timing"] = timings(
                    partial(
                        score,
                        specification,
                        rows[0],
                        "quiet",
                        calibrated=dev["models"][n]["mode"] == "calibrated",
                    ),
                    51,
                )
                checks.append(record)
            results[n] = checks
            print(
                n,
                "portable p50 (ms)",
                round(float(np.mean([c["timing"]["p50_ms"] for c in checks])), 3),
                flush=True,
            )
    write_json(root / "audit.json", results)
    return results


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=DEFAULT)
    audit(cli.parse_args().root)
