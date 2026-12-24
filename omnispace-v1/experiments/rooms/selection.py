"""Choose once on validation. The shadow compact graph is a separate comparison."""

from __future__ import annotations

from statistics import mean, median

from omni import room_graph as g

from ..asking.ledger import files, fingerprint
from . import bench, design, panels
from . import families as f
from .ledger import DEVELOP, receipt, verify_receipt


def ranking(reports):
    summary = {}
    for arm in design.ARMS:
        rows = [doc["results"][part][arm] for doc in reports for part in f.VALID]
        main, shift = (mean(r[k]["all"]["macro"] for r in rows) for k in panels.MAIN)
        summary[arm] = dict(main=main, shifted=shift, score=design.risk(main, shift))

    def pick(candidates):
        return min(candidates, key=lambda a: (summary[a]["score"], a))

    # The graph audit is meaningful even if a non-graph model wins.
    choice = pick(design.ARMS)
    learned = pick(a for a in design.ARMS if design.graph_model(a) and not a.endswith("_static"))
    return dict(choice=choice, graph=learned, ranking=summary, rule=design.RULE)


def change(items, key):
    return mean(r[key]["macro"] - base[key]["macro"] for r, base in items)


def compact(reports):
    """Exclude missing subgroups from grand claims. No low-support group,
    unmeasured latency saving or single favourable season can authorise pruning.
    """
    rules = design.CUT_RULES
    audits = {}
    for name in g.COMPACT:
        pairs = [(r[name], r["base"]) for doc in reports for r in doc["results"].values()]
        support = min(b[tag]["rows"] for _, b in pairs for tag in design.SLICES)
        result = dict(support=support)
        rejected = []
        if support < rules["min_rows"] or any(
            b[tag]["macro"] is None for _, b in pairs for tag in design.SLICES
        ):
            rejected.append("support")
        else:
            per_slice = {tag: change(pairs, tag) for tag in design.SLICES}
            by_population = [
                change(
                    [(doc["results"][part][name], doc["results"][part]["base"]) for doc in reports], tag
                )
                for part in f.VALID
                for tag in design.SLICES
            ]
            worst_seed = max(a["all"]["macro"] - b["all"]["macro"] for a, b in pairs)
            by_task = [
                mean(a["all"]["brier"][j] - b["all"]["brier"][j] for a, b in pairs)
                for j in range(len(pairs[0][0]["all"]["brier"]))
            ]
            misses = []
            for grp in ("all", "guest", "meter_only"):
                for task in pairs[0][0][grp]["tasks"]:
                    stats = [(a[grp]["tasks"][task], b[grp]["tasks"][task]) for a, b in pairs]
                    positive = sum(b["tp"] + b["fn"] for _, b in stats)
                    if positive < rules["min_positive"]:
                        rejected.append("positives")
                        continue
                    misses.append(sum(a["fn"] - b["fn"] for a, b in stats) / positive)
            result.update(
                deltas=per_slice,
                task_deltas=by_task,
                worst_population=max(by_population),
                worst_seed=worst_seed,
                worst_fnr=max(misses) if misses else None,
            )
            for reason, value in [
                ("pooled", per_slice["all"]),
                ("subgroup", max(by_population)),
                ("per_task", max(by_task)),
                ("per_seed", worst_seed),
            ]:
                if value > rules[reason]:
                    rejected.append(reason)
            if misses and max(misses) > rules["max_miss"]:
                rejected.append("max_miss")
        for metric, field in (("min_nodes_saved", "nodes"), ("min_edges_saved", "edges")):
            gain = min(1 - doc["graph"][name][field] / doc["graph"]["base"][field] for doc in reports)
            result[field + "_saved"] = gain
            if gain < rules[metric]:
                rejected.append(metric)
        gain = median(
            1 - doc["latency"][name]["median_us"] / doc["latency"]["base"]["median_us"]
            for doc in reports
        )
        result["latency_saved"] = gain
        if gain < rules["min_speed"]:
            rejected.append("min_speed")
        audits[name] = result | dict(rejected=sorted(set(rejected)))
    eligible = [n for n in audits if not audits[n]["rejected"]]
    # Select only a tested group. Never merge independently innocuous cuts.
    selected = min(eligible, key=lambda n: (-audits[n]["nodes_saved"], n)) if eligible else None
    return dict(disabled=selected, audits=audits, thresholds=rules)


def dev(study):
    study.guard_dev()
    reports = []
    for seed in study.seeds:
        bench.train(study, seed)
        reports.append(bench.validate(study, seed))
    decision = ranking(reports)
    print("validation", decision["choice"], "learned graph", decision["graph"], flush=True)
    screens = [bench.screen(study, seed, decision["graph"]) for seed in study.seeds]
    preview = decision | dict(shadow=compact(screens))
    receipt(study.root / "development" / "candidate.json", preview)
    return preview


def validate_files(study):
    study.check_sealed(DEVELOP)
    reports = []
    screens = []
    expected = {"candidate.json"}
    for seed in study.seeds:
        root = study.root / "development" / str(seed)
        for short, group in (("validation", reports), ("screen", screens)):
            expected.add(f"{seed}/{short}.json.gz")
            result = verify_receipt(root / f"{short}.json.gz")
            if result["sealed"] != study.id or result["seed"] != seed:
                raise ValueError("已换用其他研究的分数")
            group.append(result)
        for name in design.ARMS:
            expected.add(f"{seed}/{name}.json.gz")
            bench.load(study, seed, name)
        for part in f.VALID:
            expected.update(f"{seed}/{part}/{tag}.npz" for tag in (*design.ARMS, "cuts"))
    source = files(study.root / "development")
    if set(source) != expected:
        raise ValueError("开发证据不齐或混入其他内容")
    for seed, val, screen in zip(study.seeds, reports, screens, strict=True):
        bench.cross_check(study, seed, val, screen)
    if source != files(study.root / "development"):
        raise ValueError("锁定复核期间结果发生变化")
    decision = ranking(reports)
    if any(doc["arm"] != decision["graph"] for doc in screens):
        raise ValueError("遮挡模型与验证集选择不符")
    proposed = decision | dict(shadow=compact(screens))
    if proposed != verify_receipt(study.root / "development" / "candidate.json"):
        raise ValueError("选型结果与记录不符")
    return proposed | dict(sealed=study.id, development=source)


def lock(study):
    study.guard_dev()
    decision = validate_files(study)
    receipt(study.root / "selection.json", decision)
    print(
        "locked",
        decision["choice"],
        decision["graph"],
        decision["shadow"]["disabled"],
        fingerprint(study.root / "selection.json"),
        flush=True,
    )


def locked(study):
    path = study.root / "selection.json"
    if not path.is_file():
        raise PermissionError("须先完成验证和锁定")
    saved = verify_receipt(path)
    if saved["sealed"] != study.id or saved["development"] != files(study.root / "development"):
        raise ValueError("锁定后的分区或模型已更改")
    return saved
