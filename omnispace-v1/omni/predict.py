"""Frozen, local forecast adapters. No recorder, actuator or service dependency."""

from __future__ import annotations

import gzip
import json
import math
import zlib
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from .light import adjust, load_model, logistic, score_light
from .net_runtime import _act, _encode, _linear
from .preference import predict_preference
from .series import ACTION, FIELDS, INTENT, NAMES, RELATIONS, STEPS, TASKS, select_view

WEIGHTS = Path(__file__).resolve().parents[1] / "data/models"
# Failure of an optional model should not prevent reviewing the observations.
FAULTS = (ArithmeticError, ValueError, TypeError, KeyError, IndexError, OSError, EOFError, zlib.error)


def checked(path, expected):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError("预测文件校验未通过")
    return raw


@lru_cache(maxsize=1)
def _index():
    return json.loads((WEIGHTS / "catalogue.json").read_bytes())


@lru_cache(maxsize=16)
def _weight(key):
    if not isinstance(key, str) or not key.isidentifier() or key not in _index()["models"]:
        raise ValueError("未安装该模型")
    spec = _index()["models"][key]
    path = WEIGHTS / (key + ".json.gz")
    checked(path, spec["sha256"])
    return load_model(path)


@lru_cache(maxsize=1)
def _heads():
    return json.loads(checked(WEIGHTS / "heads.json", _index()["heads"]))


@lru_cache(maxsize=1)
def _evidence():
    compressed = checked(WEIGHTS / "evidence.json.gz", _index()["evidence"])
    evidence = json.loads(gzip.decompress(compressed))
    if evidence["selection"] != _index()["selection"]:
        raise ValueError("报告版本错误")
    return evidence


def study():
    return deepcopy(_evidence())


def identifiers():
    try:
        return list(_index()["models"])
    except FAULTS:
        return []


def defaults():
    try:
        return _index()["default"], _index()["diagnostic"]
    except FAULTS:
        return "none", "none"


def observe_shape(series):
    if len(series) != STEPS:
        raise ValueError("不完整的输入")
    for frame in series:
        if len(frame) != len(NAMES):
            raise ValueError("通道不一致")
        for entry in frame:
            if (
                len(entry) != len(FIELDS)
                or not all(math.isfinite(z) for z in entry)
                or abs(entry[0]) > 4
                or entry[1] not in (0, 1)
                or not 0 <= entry[2] <= 1
                or entry[3] not in (0, 1)
                or not entry[1]
                and entry[0] != 0
            ):
                raise ValueError("观测不合法")


@dataclass
class ForecastState:
    """Latent representations and projected traces belong to a single branch."""

    inputs: list
    latent: dict = field(default_factory=dict)
    hypotheses: list = field(default_factory=list)

    def fork(self):
        return deepcopy(self)


def prepare(series, key, mask=(), edges=()):
    observe_shape(series)
    world = ForecastState(deepcopy(series))
    spec = _weight(key)
    if spec["format"] == "graph-v1":
        blocked = frozenset(edges)
        monitor = [[] for _ in RELATIONS]
        world.latent["typical"] = _encode(
            spec, select_view(series, typical=True, drop=mask), blocked, None
        )
        world.latent["context"] = _encode(spec, select_view(series, drop=mask), blocked, monitor)
        world.latent["edge_factors"] = {i: sum(v) / len(v) for i, v in enumerate(monitor) if v}
    else:
        if edges:
            raise ValueError("此模型不包含图关系")
        world.latent["edge_factors"] = {}
    return world


def _evaluate(world, key, action, *, mask=()):
    spec = _weight(key)
    adjustment = _index()["models"][key]["mode"] == "calibrated"
    if spec["format"] == "graph-v1":
        # Branch only the head. The history is encoded exactly once at this cut.
        p = spec["parameters"]
        h = world.latent["context"]
        a = [float(action == v) for v in ACTION]
        typical = _linear(p, "typical", world.latent["typical"])
        f = _linear(p, "future.2", _act(_linear(p, "future.0", h + a)))
        intent = _linear(p, "intent.3", _act(_linear(p, "intent.0", h)))
        probabilities = [logistic(v) for v in typical + f + intent]
        if adjustment:
            probabilities = [
                adjust(v, line) for v, line in zip(probabilities, spec["calibration"], strict=True)
            ]
        values = dict(zip(TASKS, probabilities, strict=True))
    else:
        values = score_light(spec, world.inputs, action, drop=mask, calibrated=adjustment)
    if tuple(values) != TASKS or any(not 0 <= v <= 1 for v in values.values()):
        raise ValueError("模型输出异常")
    world.hypotheses.append({"action": action, "values": values})
    return values


def diagnostic(x, name):
    head = _heads()[name]
    graph = None
    if head["model"]:
        expected = _index()["models"][head["encoder"]]["sha256"]
        if expected != head["model"]:
            raise ValueError("冻结版本不符")
        graph = _weight(head["encoder"])
    return predict_preference(head, x, graph)


def infer(
    series, model=None, *, head=None, allowed=("quiet",), mask=(), edges=(), known=True, fail=False
):
    """Each forecast starts at the same cut. An unobserved alternative is never a label."""
    key = model or defaults()[0]
    chosen = head or defaults()[1]
    if any(a not in ACTION for a in allowed) or "quiet" not in allowed:
        raise ValueError("未知推演")
    if any(k not in NAMES for k in mask) or any(k not in range(len(RELATIONS)) for k in edges):
        raise ValueError("遮挡对象不存在")
    try:
        if fail:
            raise OSError("模拟模型故障")
        world = prepare(series, key, mask, edges)
        heat = series[-1][NAMES.index("heating")]
        verified_on = bool(heat[1] and heat[0] > 0)
        values = {}
        for action in dict.fromkeys(allowed):
            branch = world.fork()
            results = _evaluate(branch, key, action, mask=mask)
            if action == "quiet":
                typical = results["typical"]
                modulation = branch.latent["edge_factors"]
            future = {k: v for k, v in results.items() if k != "typical" and k not in INTENT}
            if action != "quiet" or not known or not verified_on:
                # The training target only exists in verified silent windows.
                future["self30m"] = None
                future["self_minutes"] = None
            values[action] = future
        record = dict(
            available=True,
            model=key,
            seed=_index()["seed"],
            typical=typical,
            future=values,
            gates=modulation,
        )
    except FAULTS:
        return {
            "available": False,
            "model": key,
            "reason": "模型或观测不可用，保留事实和人工设置。",
            "future": {},
            "typical": None,
            "intent": None,
            "gates": {},
        }
    try:
        record["intent"] = (
            diagnostic(select_view(series, drop=mask), chosen) if known and chosen != "none" else None
        )
    except FAULTS:
        record["intent"] = None
    return record
