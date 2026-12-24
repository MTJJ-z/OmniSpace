"""Replay a prefix using the same single-opportunity JSON reader as the web app."""

from __future__ import annotations

import json
import time

import numpy as np

from omni.d2 import FEATURES, REASONS, REQUIRED, SLOTS
from omni.d2_policy import ARMS, MODELS, decide, forecast

from .models import raw_scores, replay


def inspect(panel, bundle, limit=96):
    model = json.loads(json.dumps(bundle, allow_nan=False))
    reference = replay(panel, model)
    open_rows = panel.x[panel.gate == 0].tolist()
    expected = raw_scores(model, np.asarray(open_rows, dtype=float).reshape(-1, len(FEATURES)))
    largest = 0.0
    for i, values in enumerate(open_rows):
        got = forecast(model, values)
        for k, result in expected.items():
            largest = max(largest, abs(got[k] - float(result[i])))
    if largest > 1e-10:
        raise ValueError("单步预测与批量预测不一致")
    timing = {}
    for k in ARMS:
        times = []
        for i in range(min(limit, len(panel.home))):
            pick = -1
            for j in range(SLOTS):
                values = panel.x[i, j].tolist()
                slot = int(panel.uniform[i])
                facts = REQUIRED.copy()
                if panel.gate[i, j] != 0:
                    facts[REASONS[panel.gate[i, j]]] = None
                start = time.perf_counter_ns()
                step = decide(model, k, values, facts, j, slot, used=pick >= 0)
                elapsed = time.perf_counter_ns() - start
                if i > 1 and pick < 0 and not panel.gate[i, j]:
                    times.append(elapsed / 1000.0)
                if step["pick"]:
                    if pick >= 0 or panel.gate[i, j]:
                        raise ValueError("机会重复或现场不允许")
                    pick = j
                if k in MODELS and step["reason"] == "no_model":
                    raise ValueError("模型不能解析")
            if pick != reference.pick(k)[i]:
                raise ValueError("单步选择与批量不同")
        if not times:
            raise ValueError("校准样本没有可用机会")
        timing[k] = dict(
            n=len(times), median_us=float(np.median(times)), p95_us=float(np.percentile(times, 95))
        )
    return dict(
        values=len(open_rows) * len(expected),
        trajectories=len(ARMS) * min(limit, len(panel.home)),
        max_abs=largest,
        timing=timing,
    )
