"""Complete and commit every final prediction before deserialising a single outcome."""

from __future__ import annotations

from collections import defaultdict
from statistics import mean, median

import numpy as np

from omni import room_channels as c
from omni import room_graph as g

from ..asking.ledger import files, fingerprint, read, write
from . import bench, design, metrics, panels, selection
from . import families as f
from .ledger import prediction, receipt, stamp, verify_receipt


def expected(study):
    return {
        f"{seed}/{part}/{arm}.npz"
        for seed in study.seeds
        for part in f.TEST
        for arm in (*design.ARMS, "cuts")
    }


def plan(study):
    decision = selection.locked(study)
    root = study.root
    if (root / "opened.json").exists():
        raise PermissionError("结果已打开，不能补做预测")
    if (root / "plan.json").exists():
        ready(study, decision)
        return
    folder = root / "forecasts"
    authority = fingerprint(root / "selection.json")
    for seed in study.seeds:
        for part in f.TEST:
            bank = {k: study._view(seed, part, k) for k in panels.scenarios(part)}
            base = folder / str(seed) / part
            for arm in design.ARMS:
                bench.predict_cases(
                    study, seed, part, arm, design.final_cases(arm, decision), bank, base, authority
                )
            cut = bench.cuts(study, seed, part, decision["graph"], bank["main"], base, authority)
            direct = bench.predict_cases(
                study,
                seed,
                part,
                decision["graph"],
                design.final_cases(decision["graph"], decision),
                bank,
                base,
                authority,
            )
            np.testing.assert_array_equal(cut["base"], direct["main"])
            print("planned", seed, part, flush=True)
    selection.locked(study)
    index = files(folder)
    if set(index) != expected(study):
        raise ValueError("最终预测总数不符")
    record = dict(selection=authority, files=index)
    audit_predictions(study, decision, record)
    receipt(root / "plan.json", record)
    print("committed", len(index), "batches", flush=True)


def ready(study, decision):
    source = study.root / "plan.json"
    if not source.is_file():
        raise PermissionError("须先保存完整预测")
    link = fingerprint(study.root / "selection.json")
    record = verify_receipt(source)
    study.check_sealed()
    if (
        decision["sealed"] != study.id
        or record["selection"] != link
        or set(record["files"]) != expected(study)
    ):
        raise ValueError("开封条件与模型不匹配")
    if files(study.root / "forecasts") != record["files"]:
        raise ValueError("预测内容变更或缺失")
    audit_predictions(study, decision, record)
    return record


def audit_predictions(study, decision, record):
    """Catch wrong-arm files copied before the plan directory was hashed.
    Even the first test partition stays sealed until the last arm is checked.
    """
    for seed in study.seeds:
        for part in f.TEST:
            for arm in design.ARMS:
                batch = forecast(study, decision, record, seed, part, arm)
                if arm == decision["graph"]:
                    cuts = forecast(study, decision, record, seed, part, "cuts")
                    np.testing.assert_array_equal(cuts["base"], batch["main"])
                for case in ("shifted", "cycling", "no_meter"):
                    if case in batch:
                        np.testing.assert_array_equal(batch["main"][:, 0], batch[case][:, 0])


def forecast(study, decision, record, seed, part, arm):
    path = f"{seed}/{part}/{arm}.npz"
    masks = arm == "cuts"
    name = decision["graph"] if masks else arm
    key = f"{seed}/{part}/{name}" + ("/cuts" if masks else "")
    group = stamp(dict(authority=record["selection"], model=bench.cost_key(study, seed, name)))
    names = design.ablations() if masks else design.final_cases(arm, decision)
    return prediction(
        study.root / "forecasts" / path,
        group,
        key,
        names,
        bench.sample_count(study, part),
        record["files"][path],
    )


def summary(books, scores, group=None, detail=False):
    pairs = []
    for b, p in zip(books, scores, strict=True):
        if group is None:
            pairs.append((b.y, p))
        else:
            idx = b.subsets()[group]
            pairs.append((b.y[idx], p[idx]))
    y = np.concatenate([a for a, _ in pairs])
    p = np.concatenate([b for _, b in pairs])
    totals = metrics.detailed(y, p, True) if detail else metrics.loss(y, p)
    macro = [metrics.loss(y0, p0)["macro"] for y0, p0 in pairs]
    # Descriptive counts and reliability bins use all observations. Ranking and
    # paired deltas give each independent corpus the same weight.
    totals["seed_scores"] = macro
    totals["pooled"] = totals["macro"]
    totals["macro"] = mean(macro) if all(v is not None for v in macro) else None
    if detail and len(y):
        for j, name in enumerate(c.TASKS):
            slices = [metrics.review(y0[:, j], p0[:, j]) for y0, p0 in pairs if len(y0)]
            totals["tasks"][name]["review"] = {k: sum(r[k] for r in slices) for k in slices[0]}
    return totals


def pairs(decision):
    edges = [
        ("trees", "mean"),
        ("trees", "persist"),
        ("trees_varied", "trees"),
        ("object_local", "dense"),
        ("object_static", "entity_static"),
        ("object_weight", "entity_weight"),
        ("object_gate", "entity_gate"),
        ("object_gate_varied", "entity_gate_varied"),
        ("object_gate", "object_weight"),
        ("entity_gate", "entity_weight"),
        ("object_gate", "object_static"),
        ("entity_gate", "entity_static"),
        ("object_weight", "object_static"),
        ("object_static", "object_local"),
        ("object_gate_varied", "object_gate"),
        ("entity_gate_varied", "entity_gate"),
        (decision["choice"], "trees"),
        (decision["graph"], decision["choice"]),
    ]
    return tuple(dict.fromkeys((a, b) for a, b in edges if a != b))


def compare(books, left, right):
    return metrics.interval(
        [metrics.paired(book, a, b) for book, a, b in zip(books, left, right, strict=True)]
    )


def score_part(study, decision, record, part):
    books = [study._score(seed, part) for seed in study.seeds]
    reports = {}
    keep = defaultdict(dict)
    for arm in design.ARMS:
        cases = [forecast(study, decision, record, seed, part, arm) for seed in study.seeds]
        assessment = {}
        for case in cases[0]:
            forecasts = [entry[case] for entry in cases]
            keep[arm][case] = forecasts
            if case in (*panels.MAIN, *panels.HOLD):
                rows = {"all": summary(books, forecasts, detail=True)}
                for tag in design.SLICES:
                    if tag != "all":
                        rows[tag] = summary(
                            books, forecasts, tag, detail=tag in ("guest", "meter_only", "shared")
                        )
            else:
                rows = {"all": summary(books, forecasts)}
            assessment[case] = rows
        reports[arm] = assessment
    contrasts = {}
    for a, b in pairs(decision):
        contrasts[a + "-" + b] = {
            k: compare(books, keep[a][k], keep[b][k]) for k in (*panels.MAIN, *panels.HOLD)
        }
    interventions = {}
    for arm in dict.fromkeys((decision["choice"], decision["graph"], "trees")):
        comparisons = [
            ("replacement", "steady"),
            ("move", "steady"),
            ("stale_map", "move"),
            ("unverified", "steady"),
            ("blackout", "steady"),
            ("cycling", "main"),
            ("shifted", "main"),
        ]
        interventions[arm] = {
            a + "-" + b: compare(books, keep[arm][a], keep[arm][b]) for a, b in comparisons
        }
    sets = [forecast(study, decision, record, s, part, "cuts") for s in study.seeds]
    reference = keep[decision["graph"]]["main"]
    masks = {}
    for cut in design.ablations():
        scores = [arms[cut] for arms in sets]
        masks[cut] = {
            tag: summary(books, scores, None if tag == "all" else tag) for tag in design.SLICES
        }
        if cut in ("all", "meter", "flow", "cross_bath", *g.COMPACT):
            masks[cut]["paired"] = compare(books, scores, reference)
    for v, z in zip(reference, sets, strict=True):
        np.testing.assert_array_equal(v, z["base"])
    return dict(
        homes=sum(len(np.unique(b.home)) for b in books),
        nights=sum(len(b) for b in books),
        results=reports,
        contrasts=contrasts,
        interventions=interventions,
        ablations=masks,
    )


def costs(study, decision):
    result = {}
    for arm in design.ARMS:
        rows = [bench.load(study, seed, arm)["cost"] for seed in study.seeds]
        info = {
            k: median(r[k] for r in rows)
            for k in (
                "total_s",
                "train_s",
                "parameters",
                "tree_nodes",
                "updates",
                "examples",
                "bytes",
                "nodes",
                "edges",
                "padded_nodes",
                "min_nodes",
                "max_nodes",
            )
            if k in rows[0]
        }
        info["latency"] = {
            k: median(r["latency"][k] for r in rows) for k in ("median_us", "p95_us", "samples")
        }
        result[arm] = info
    screens = [
        verify_receipt(study.root / "development" / str(seed) / "screen.json.gz")
        for seed in study.seeds
    ]
    cuts = {
        k: dict(
            nodes=mean(r["graph"][k]["nodes"] for r in screens),
            edges=mean(r["graph"][k]["edges"] for r in screens),
            median_us=median(r["latency"][k]["median_us"] for r in screens),
        )
        for k in ("base", *g.COMPACT)
    }
    return dict(arms=result, cut_latency=cuts, graph=decision["graph"])


def evaluate(study):
    decision = selection.locked(study)
    report = ready(study, decision)
    if (study.root / "complete.json").exists():
        return verify(study)
    receipt(
        study.root / "opened.json",
        dict(plan=fingerprint(study.root / "plan.json"), selection=report["selection"]),
    )
    full = {}
    for part in f.TEST:
        full[part] = score_part(study, decision, report, part)
        print("evaluated", part, full[part]["nights"], flush=True)
    final = dict(
        schema=c.SCHEMA,
        synthetic=True,
        pilot=study.pilot,
        seeds=study.seeds,
        opened=fingerprint(study.root / "opened.json"),
        selection={k: v for k, v in decision.items() if k != "development"},
        cost=costs(study, decision),
        groups=full,
        commands=0,
        notifications=0,
    )
    write(study.root / "final.json.gz", final)
    short = {
        part: {
            arm: {
                case: s["all"]["macro"]
                for case, s in values.items()
                if case in (*panels.MAIN, *panels.HOLD)
            }
            for arm, values in doc["results"].items()
        }
        for part, doc in full.items()
    }
    write(
        study.root / "summary.json",
        dict(
            selected=decision["choice"],
            graph=decision["graph"],
            disabled=decision["shadow"]["disabled"],
            pilot=study.pilot,
            synthetic=True,
            results=short,
        ),
    )
    receipt(study.root / "complete.json", completion(study))
    return verify(study)


def completion(study):
    return {
        key: fingerprint(study.root / key)
        for key in (
            "contract.json",
            "sealed.json",
            "selection.json",
            "plan.json",
            "opened.json",
            "final.json.gz",
            "summary.json",
        )
    }


def verify(study):
    decision = selection.locked(study)
    ready(study, decision)
    if completion(study) != verify_receipt(study.root / "complete.json"):
        raise ValueError("评分归档校验失败")
    summary = read(study.root / "summary.json")
    print(
        "verified",
        decision["choice"],
        decision["graph"],
        decision["shadow"]["disabled"],
        fingerprint(study.root / "final.json.gz"),
        flush=True,
    )
    return summary
