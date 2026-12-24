"""Run each stage on CPU. One receipt per immutable stage, safe to resume."""

from __future__ import annotations

import time

import numpy as np

from ..asking.ledger import arrays, json_bytes, read, save_arrays, write
from . import ledger, models, portable, score
from . import population as p


def training(study, seed):
    before = time.perf_counter()
    x, y, c, a = (study.load(seed, part, key) for part in p.TRAIN for key in ("context", "log"))
    model = models.train(x, y, c, a, seed)
    elapsed = time.perf_counter() - before
    receipt = portable.inspect(c, model)
    receipt["fit_seconds_including_read"] = elapsed
    path = study.root / f"models/{seed}.json.gz"
    write(path, model)
    used = study.root / f"cost/{seed}.json"
    receipt.update(compressed_bytes=path.stat().st_size)
    if used.exists():
        prior = read(used)
        for k in ("values", "trajectories", "max_abs", "compressed_bytes"):
            if receipt[k] != prior[k]:
                raise ValueError("恢复试验时单条推理与旧结果不一致")
    else:
        write(used, receipt)
    print("TRAIN", seed, model["checks"], round(elapsed, 2), "s", flush=True)
    return model


def validation(study, fit):
    rows = {part: [] for part in p.DEV}
    for seed in study.seeds:
        model = training(study, seed) if fit else read(study.checked(f"models/{seed}.json.gz"))
        for part in p.DEV:
            panel = study.load(seed, part, "context")
            plan = models.replay(panel, model)
            log = study.load(seed, part, "log")
            p.check_log(panel, log)
            rows[part].append((seed, panel, plan, log))
    reports = {part: score.evaluate(items) for part, items in rows.items()}
    return reports, score.select(reports)


def fit(study):
    reports, selection = validation(study, True)
    write(study.root / "validation.json", reports)
    write(study.root / "selection.json", selection)
    print("CHOSEN", selection["winner"], flush=True)


def commit(study, *, check=False):
    selections = read(study.checked("selection.json"))
    if selections != score.select(read(study.checked("validation.json"))):
        raise ValueError("验证结果与选优不匹配")
    for seed in study.seeds:
        model = read(study.checked(f"models/{seed}.json.gz"))
        for part in p.TEST:
            panel = study.load(seed, part, "context")
            prediction = models.replay(panel, model)
            score.validate(panel, prediction)
            name = f"plans/{seed}/{part}.npz"
            if check:
                sealed = arrays(study.checked(name), study.receipts[name])
                if set(sealed) != set(prediction.export()):
                    raise ValueError("预测字段改变")
                for k, a in prediction.export().items():
                    np.testing.assert_array_equal(sealed[k], a)
            else:
                save_arrays(study.root / name, prediction.export())
        print("REPLAY" if check else "COMMIT", seed, len(p.TEST), "parts", flush=True)


def collect(study, part, *, paired):
    for seed in study.seeds:
        panel = study.load(seed, part, "context")
        name = f"plans/{seed}/{part}.npz"
        plan = models.Plan(**arrays(study.checked(name), study.receipts[name]))
        score.validate(panel, plan)
        log = study.load(seed, part, "log")
        p.check_log(panel, log)
        item = seed, panel, plan, log
        if paired:
            truth = study.load(seed, part, "truth")
            p.check_oracle(log, truth)
            item = (*item, truth)
        yield item


def observed(study):
    return {part: score.evaluate(list(collect(study, part, paired=False))) for part in p.TEST}


def paired(study):
    from . import oracle

    actual = read(study.checked("observed.json"))
    return {
        part: oracle.inspect(list(collect(study, part, paired=True)), actual[part]) for part in p.TEST
    }


def evaluate(study):
    results = observed(study)
    write(study.root / "observed.json", results)
    key = read(study.checked("selection.json"))["winner"]
    if key != "quiet":
        for part, row in results.items():
            chosen = row["arms"][key]
            summary = chosen.get("estimates", {}).get("effect", {})
            print("OBSERVED", part, chosen["planned"], summary.get("mean"), summary.get("household_95"))


def unseal(study):
    results = paired(study)
    write(study.root / "oracle.json", results)
    key = read(study.checked("selection.json"))["winner"]
    if key != "quiet":
        for part, row in results.items():
            chosen = row["arms"][key]
            print("SIMULATION ONLY", part, chosen["truth"]["mean"], chosen["latent"])


def verify(study):
    study.verify()
    reports, winner = validation(study, False)

    def same(name, value):
        if json_bytes(value) != study.checked(name).read_bytes():
            raise ValueError(f"不能复现 {name}")

    same("validation.json", reports)
    same("selection.json", winner)
    commit(study, check=True)
    same("observed.json", observed(study))
    same("oracle.json", paired(study))
    study.verify()
    print("PASS identical plans and scores from all locked models", winner["winner"], flush=True)


def execute(action, root, pilot):
    if action in ("seal", "all"):
        ledger.seal(root, pilot)
        if action == "seal":
            return
    study = ledger.Study(root, pilot)
    steps = dict(fit=fit, commit=commit, evaluate=evaluate, unseal=unseal)
    for key, step in steps.items():
        if action in (key, "all"):
            study.authorize(key)
            if not (root / f"locked-{key}.json").exists():
                step(study)
            study.finish(key)
            print("LOCKED", key, flush=True)
    if action in ("all", "verify"):
        verify(study)
    elif action not in steps:
        raise ValueError("未知阶段")
