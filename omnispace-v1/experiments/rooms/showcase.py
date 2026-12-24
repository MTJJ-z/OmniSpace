"""Independent replay examples and parity checks for the read-only study console."""

from __future__ import annotations

import argparse
from pathlib import Path
from time import perf_counter_ns

import numpy as np
import torch

from omni import room_channels as c
from omni import room_graph as g
from omni import room_runtime as rt

from ..asking.ledger import fingerprint, read, write
from . import bench, design, fit, holdout, inputs, ledger, net, panels
from . import families as f

CASES = ("main", "shifted", *c.SCENES, "no_meter", "no_history")
LIMIT = 1e-5


def sample_ids(view, other):
    """Pick diagnostics by observed context alone. No scoring label or model call.
    Display indices are stable for repeated exports and do not identify households.
    """
    x = view.values[:, :, -1]
    q = view.state[:, :, -1]
    meter = g.slot(0, "power")
    fog = g.slot(0, "humidity")
    heat = g.slot(0, "heating")
    other_heat = g.slot(1, "heating")
    gap = (q[:, heat] != c.OK) & (q[:, meter] == c.OK)
    shift = np.abs(x[:, meter] - other.values[:, meter, -1])
    checks = (
        gap & (x[:, meter] > 1200) & (shift > 750),
        (q[:, heat] == c.CONFLICT) & (q[:, meter] == c.OK),
        (x[:, heat] == 1) & (x[:, g.slot(0, "bath_occupied")] == 0) & (x[:, g.slot(2, "playing")] == 1),
        (x[:, other_heat] == 1) & (x[:, heat] == 0) & (x[:, meter] > 1000),
        (q[:, heat] == c.OFFLINE) & (x[:, fog] > 78),
        (x[:, g.slot(0, "water")] == 1) & (x[:, g.slot(1, "water")] == 1),
        (q[:, heat] == c.STALE) & (x[:, fog] > 64),
        (q[:, fog] == c.INVALID) & (q[:, heat] == c.OK),
        (x[:, heat] == 1) & (x[:, other_heat] == 1),
        (q[:, heat] == c.MISSING) & (q[:, meter] != c.OK),
        (x[:, g.slot(0, "drying")] == 1) & (shift > 600),
        (x[:, g.slot(0, "light")] == 1)
        & (q[:, heat] == c.OK)
        & (x[:, g.slot(0, "bath_occupied")] == 0),
        (x[:, g.slot(2, "outside")] < 0) & (x[:, heat] == 1),
        (x[:, g.slot(2, "outside")] > 29) & (x[:, g.slot(1, "water")] == 1),
        gap & (x[:, meter] < 25) & (shift > 300),
        (q[:, heat] == c.OK) & (x[:, heat] == 0) & (x[:, g.slot(0, "water")] == 1),
    )
    rng = np.random.default_rng((f.GALLERY, 922))
    ids = []
    for check in checks:
        choices = [int(n) for n in rng.permutation(np.flatnonzero(check)) if n not in ids]
        if not choices:
            raise ValueError(f"缺少第 {len(ids) + 1} 个示例")
        ids.append(choices[0])
    return np.array(ids)


def export_view(view, i):
    rows = []
    for j in range(c.COUNT):
        raw = zip(view.values[i, j], view.age[i, j], view.state[i, j], strict=True)
        rows.append(
            [[float(v), int(a), int(s)] if s == c.OK else [None, None, int(s)] for v, a, s in raw]
        )
    return dict(layout=int(view.layout[i]), rows=rows)


def gallery():
    bank, book = panels.build(f.GALLERY, f.Design(), "valid_new")
    ids = sample_ids(bank["main"], bank["shifted"])
    observed = [
        dict(
            original=c.SCENES[book.edit[i]],
            cases={k: export_view(bank[k], i) for k in CASES},
        )
        for i in ids
    ]
    outcomes = [
        {k: None if not np.isfinite(v) else int(v) for k, v in zip(c.TASKS, book.y[i], strict=True)}
        for i in ids
    ]
    selected = {k: bank[k].take(ids) for k in CASES}
    return observed, outcomes, selected


def combined(selected):
    return inputs.View(
        **{
            k: np.concatenate([v.arrays()[k] for v in selected.values()])
            for k in selected["main"].arrays()
        }
    )


def contexts(examples, pack):
    # The same decision is taken from the uniform JSON interface the server uses.
    result = []
    for typical in (True, False):
        rows = []
        for case in CASES:
            for sample in examples:
                obs = sample["cases"][case]
                context = rt.Context.encode(**obs, typical=typical)
                rows.append(context)
        np.testing.assert_array_equal(pack.layout, [z.layout for z in rows])
        np.testing.assert_array_equal(inputs.mask(pack.x, typical), [z.x for z in rows])
        result.append(rows)
    return result


def error(a, b):
    delta = float(np.max(np.abs(np.array(a) - np.array(b))))
    if not np.isfinite(delta) or delta > LIMIT:
        raise ValueError(f"训练与展示的最大偏差为 {delta}")
    return delta


def audit_trace(ctx, bundle, net_model, pack, cut, typical):
    x = torch.from_numpy(inputs.mask(pack.x, typical))
    layout = torch.from_numpy(pack.layout)
    matrices = []
    source = net_model.unit
    with torch.inference_mode():
        net_model(x, layout, cut, trace=matrices)
        tb = net.tables(source, "all" if net_model.variant == "local" else cut)
        fixed = net.coefficients(net_model.fixed(tb), tb.allowed)[layout].numpy()
    n = 0
    maximum = 0.0
    for i, trace in enumerate(bundle):
        count = len(trace["graph"].members)
        if count != tb.size[ctx[i].layout]:
            raise ValueError("节点还原有误")
        for own, target in zip([trace["fixed"], *trace["layers"]], [fixed, *matrices], strict=True):
            maximum = max(maximum, error(own, target[i, :count, :count]))
            n += count * count
    return maximum, n


def audit_model(name, model, pack, contexts_by_head, cuts):
    reference = fit.Predictor(model)
    errs = []
    weights = []
    count = 0
    durations = []
    for tag in cuts:
        output = {}
        cut = None if tag == "base" else tag
        for branch, ctx in enumerate(contexts_by_head):
            observed = []
            trace_bundle = []
            for x in ctx:
                start = perf_counter_ns()
                prediction, trace = rt.infer(model, x, cut)
                elapsed = (perf_counter_ns() - start) / 1000
                if tag == "base" and len(observed) >= 2:
                    durations.append(elapsed)
                observed.append(prediction)
                if trace is not None:
                    trace_bundle.append(trace)
            for k in observed[0]:
                output[k] = [p[k] for p in observed]
            if trace_bundle:
                delta, n = audit_trace(ctx, trace_bundle, reference.net, pack, cut, not branch)
                count += n
                weights.append(delta)
        ref = reference(pack, cut)
        err = error(np.array([output[k] for k in c.TASKS]).T, ref)
        errs.append(err)
    return dict(
        name=name,
        variants=len(cuts),
        probabilities=int(ref.size) * len(cuts),
        cells=count,
        max_abs=max(errs),
        weight_max_abs=max(weights, default=0.0),
        solo_median_us=float(np.median(durations)),
        solo_p95_us=float(np.quantile(durations, 0.95)),
    )


def audit(examples, selected, models, special):
    pack = fit.Features.pack(combined(selected))
    ctx = contexts(examples, pack)
    summary = {}
    for arm, model in models.items():
        masks = design.ablations() if arm in special else ("base",)
        r = audit_model(arm, model, pack, ctx, masks)
        print(arm, r["variants"], r["probabilities"], r["max_abs"], r["weight_max_abs"], flush=True)
        summary[arm] = r
    return dict(
        examples=len(examples),
        cases=list(CASES),
        values_checked=int(pack.x.size) * 2,
        probabilities=sum(r["probabilities"] for r in summary.values()),
        cells=sum(r["cells"] for r in summary.values()),
        max_abs=max(r["max_abs"] for r in summary.values()),
        weight_max_abs=max(r["weight_max_abs"] for r in summary.values()),
        arms=summary,
    )


def export(root, folder, pilot, timings=None):
    fit.setup()
    lab = ledger.Study(root, pilot)
    holdout.verify(lab)
    report = read(root / "final.json.gz")
    supplement = []
    if timings is not None:
        from .serving import snapshot

        supplement.append(("timings", snapshot(lab, timings)))
    seed = lab.seeds[0]
    models = {a: bench.load(lab, seed, a)["model"] for a in design.ARMS}
    observed, labels, selected = gallery()
    parity = audit(observed, selected, models, [arm for arm in design.ARMS if design.graph_model(arm)])
    digests = {}
    for name, doc in (
        ("observed", observed),
        ("outcomes", labels),
        ("report", report),
        ("parity", parity),
        *supplement,
        *(("model-" + k, v) for k, v in models.items()),
    ):
        digests[name] = write(folder / (name + ".json.gz"), doc)
    meta = dict(
        schema=c.SCHEMA,
        pilot=pilot,
        first_seed=seed,
        gallery_seed=f.GALLERY,
        files=digests,
        rows=len(observed),
        cases=list(CASES),
        selected=report["selection"]["choice"],
        graph=report["selection"]["graph"],
        cuts=list(g.CUTS),
        arms=list(design.ARMS),
        source=fingerprint(root / "complete.json"),
        selection=fingerprint(root / "selection.json"),
        scores=fingerprint(root / "final.json.gz"),
    )
    if digests["report"] != meta["scores"]:
        raise ValueError("导出评分与试验不符")
    checksum = write(folder / "manifest.json", meta)
    print("manifest", checksum, flush=True)
    print(
        "checked", parity["probabilities"], "probabilities", parity["cells"], "coefficients", flush=True
    )
    return checksum


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--timings", type=Path)
    args = p.parse_args()
    if args.output.exists() and any(args.output.iterdir()):
        raise ValueError("导出要求新目录")
    export(args.root, args.output, args.pilot, args.timings)


if __name__ == "__main__":
    main()
