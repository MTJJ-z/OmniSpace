"""Validate and time individual local decisions on the held-back waiting-value cohort."""

from __future__ import annotations

import json
import time

import numpy as np

from omni.ask_runtime import ARMS, MODELS, SLOTS, STOPPING, consider, estimate
from omni.series import INTENT

from .models import estimate as batch
from .policy import replay


def inspect(models, panel):
    reference = replay(panel, models)
    samples = {k: [] for k in ARMS}
    largest = 0.0
    x = panel.x.tolist()
    n = len(x)
    if panel.gate.any():
        raise ValueError("推理比对使用三次均可用的等待价值训练队列")
    for arm in ARMS:
        if arm in STOPPING:
            m = MODELS.index(STOPPING[arm][0])
            k = list(STOPPING).index(arm)
        for i, openings in enumerate(x):
            first = -1
            for j, values in enumerate(openings):
                assigned = int(panel.randomized[i])
                start = time.perf_counter_ns()
                result = consider(models, arm, j, values, 0, assigned)
                elapsed = time.perf_counter_ns() - start
                if i >= 10:
                    samples[arm].append(elapsed / 1000)
                if arm in STOPPING:
                    for key, value in zip(
                        ("confirmed", "disrupted"), reference.forecast[i, j, m], strict=True
                    ):
                        largest = max(largest, abs(result[key] - value))
                    if j == len(SLOTS) - 1:
                        assert result["threshold"] is None
                    else:
                        largest = max(largest, abs(result["threshold"] - reference.threshold[i, j, k]))
                if result["take"] and first < 0:
                    first = j
            assert first == reference.chosen(arm)[i]
    # The feature layout of the later review excludes the slot indicator.
    for method in MODELS:
        for key in INTENT:
            spec = models["heads"][method][key]
            matrix = panel.x[:, 0, :-1]
            direct = np.array([estimate(spec, row) for row in matrix.tolist()])
            largest = max(largest, np.max(abs(direct - batch(spec, matrix))))
    if largest > 1e-10:
        raise ValueError("单次推理与批量推理不一致")
    timings = {}
    for arm, times in samples.items():
        p50, p95 = np.quantile(times, [0.5, 0.95])
        timings[arm] = dict(n=len(times), median_us=float(p50), p95_us=float(p95))
    return dict(
        decisions=n * len(SLOTS) * len(ARMS),
        max_error=float(largest),
        single=timings,
        json_bytes=len(json.dumps(models, sort_keys=True, separators=(",", ":")).encode()),
    )
