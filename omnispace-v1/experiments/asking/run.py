"""No final answer is read until all schedules and fallback choices are fixed."""

from __future__ import annotations

from time import perf_counter

import numpy as np

from . import guard, ledger, measure, models, policy, portable, summary
from .ledger import arrays, files, fingerprint, read, save_arrays, write
from .population import DEV, DEV_AUDIT, TEST, TEST_AUDIT


def checks(study, seed, m, parts):
    return {part: guard.audit(*study.pair(seed, part), m) for part in parts}


def save_metrics(dest, part, panel, y, plan, m):
    report, cube = measure.evaluate(panel, y, plan, m)
    write(dest / (part + ".json.gz"), report)
    save_arrays(dest / (part + ".npz"), {"paired": cube})


def pool(study, *, selection=None):
    root = study.root
    final = selection is not None
    out = {}
    for part in TEST if final else DEV:
        data = []
        for seed in study.seeds:
            dest = root / ("scores" if final else "dev") / str(seed)
            record = read(dest / (part + ".json.gz"))
            cube = arrays(dest / (part + ".npz"))["paired"]
            audit = read(root / ("plans" if final else "dev") / str(seed) / "checks.json")
            data.append((record, cube, audit))
        out[part] = summary.summarize(part, data, selection)
    return out


def dev(study):
    root = study.root
    receipt = root / "development.json"
    if receipt.exists():
        verify_dev(study)
        return
    for seed in study.seeds:
        dest = root / "dev" / str(seed)
        start = perf_counter()
        train = models.Logged.join(*study.pair(seed, "fit"))
        cal = models.Logged.join(*study.pair(seed, "cal"))
        waiting = study.load(seed, "wait")
        setup = perf_counter()
        model = models.fit(train, cal, waiting, seed)
        trained = perf_counter()
        write(dest / "model.json.gz", model)
        cost = portable.inspect(model, waiting)
        if not (dest / "cost.json").exists():
            write(
                dest / "cost.json",
                dict(
                    measurement=cost, fit_seconds=trained - setup, memory_replay_seconds=setup - start
                ),
            )
        write(dest / "checks.json", checks(study, seed, model, DEV_AUDIT))
        for part in DEV:
            panel = study.load(seed, part)
            plan = policy.replay(panel, model)
            y = study.load(seed, part, labels=True)
            save_metrics(dest, part, panel, y, plan, model)
        print(
            "dev",
            seed,
            "fit",
            round(trained - setup, 3),
            "s, all views",
            round(perf_counter() - start, 3),
            "s",
            flush=True,
        )
    write(root / "dev" / "summary.json", pool(study))
    write(receipt, dict(inputs=study.input_sha, artifacts=files(root / "dev")))


def verify_dev(study):
    study.check_dev()
    root = study.root
    spec = read(root / "development.json")
    if spec != dict(inputs=study.input_sha, artifacts=files(root / "dev")):
        raise ValueError("开发证据已改变")
    if pool(study) != read(root / "dev" / "summary.json"):
        raise ValueError("验证统计不一致")
    return spec


def decision(study):
    data = read(study.root / "dev" / "summary.json")
    return summary.select({k: data[k] for k in ("dev_time", "dev_new")})


def lock(study):
    evidence = verify_dev(study)
    selected = decision(study)
    sha = write(study.root / "selection.json", evidence | {"selection": selected})
    print("locked", selected["winner"], "SHA256", sha, flush=True)


def authorize(study):
    verify_dev(study)
    selected = decision(study)
    study.plan_access(selected)
    return selected


def plan(study):
    root = study.root
    selected = authorize(study)
    receipt = root / "commitments.json"
    if receipt.exists():
        study.score_access()
        return selected
    write(root / "opened.json", dict(selection=fingerprint(root / "selection.json")))
    for seed in study.seeds:
        dest = root / "plans" / str(seed)
        model = read(root / "dev" / str(seed) / "model.json.gz")
        write(dest / "checks.json", checks(study, seed, model, TEST_AUDIT))
        for part in TEST:
            panel = study.load(seed, part)
            choice = policy.replay(panel, model)
            save_arrays(dest / (part + ".npz"), choice.arrays())
        print("committed choices", seed, flush=True)
    sha = write(
        receipt, dict(selection=fingerprint(root / "selection.json"), plans=files(root / "plans"))
    )
    print("all choices fixed; SHA256", sha, flush=True)
    study.score_access()
    return selected


def evaluate(study):
    root = study.root
    if (root / "completed.json").exists():
        return verify(study)
    selected = plan(study)
    for seed in study.seeds:
        dest = root / "scores" / str(seed)
        model = read(root / "dev" / str(seed) / "model.json.gz")
        for part in TEST:
            panel = study.load(seed, part)
            prepared = policy.Decisions(**arrays(root / "plans" / str(seed) / (part + ".npz")))
            # Simulate a fresh process running the locked model before joining.
            for k, v in policy.replay(panel, model).arrays().items():
                np.testing.assert_array_equal(v, getattr(prepared, k))
            y = study.load(seed, part, labels=True)
            save_metrics(dest, part, panel, y, prepared, model)
        print("evaluated", seed, flush=True)
    write(root / "scores" / "summary.json", pool(study, selection=selected))
    write(
        root / "completed.json",
        dict(commitments=fingerprint(root / "commitments.json"), scores=files(root / "scores")),
    )
    return verify(study)


def verify(study):
    # Re-pool the stored endpoint counts without reading held-out inputs or replies.
    root = study.root
    selected = authorize(study)
    study.score_access()
    if read(root / "completed.json") != dict(
        commitments=fingerprint(root / "commitments.json"), scores=files(root / "scores")
    ):
        raise ValueError("评估产物已变化")
    out = pool(study, selection=selected)
    if out != read(root / "scores" / "summary.json"):
        raise ValueError("家庭和时序汇总无法重现")
    winner = selected["winner"]
    for part, data in out.items():
        a = data["arms"][winner]["counts"]
        print(part, winner, a["confirmed"], "/", a["attempts"], "usable after 72 h", flush=True)
    print("verified", fingerprint(root / "completed.json"), flush=True)
    return out


def execute(action, root, small=False):
    if action in ("seal", "dev", "all"):
        study = ledger.seal(root, small)
    else:
        study = ledger.Study(root, small)
    if action in ("dev", "all"):
        dev(study)
    if action in ("lock", "all"):
        lock(study)
    if action == "plan":
        plan(study)
    if action in ("evaluate", "all"):
        evaluate(study)
    if action == "verify":
        verify(study)
