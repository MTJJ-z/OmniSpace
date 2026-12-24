"""Read-only cuts. The observation stream carries no fixture action or task result."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from functools import lru_cache
from itertools import groupby
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data/ambient.json"
DIGEST = "a4c7f8a069160f848a8695a2dc21a409e8bd64fc6973fd460da1fe3a3651c0c3"


@lru_cache(maxsize=1)
def _load():
    try:
        raw = DATA.read_bytes()
    except OSError as e:
        raise ValueError("找不到浴室信号记录") from e
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("浴室信号记录未通过校验")
    return json.loads(raw)


def overview():
    try:
        data = _load()
    except ValueError:
        return dict(available=False)
    sections = {}
    index = 0
    for group, rows in groupby(data["cuts"], key=lambda r: r["group"]):
        size = len(list(rows))
        sections[group] = dict(start=index, size=size)
        index += size
    return dict(
        available=True,
        core=data["core"],
        python=data["python"],
        role=data["role"],
        seconds=data["hold_seconds"],
        sha256=DIGEST,
        steps=index,
        sections=sections,
    )


def inspect(view, step):
    data = _load()
    if type(step) is not int or not 0 <= step < len(data["cuts"]):
        raise ValueError("截点不存在")
    if view == "withdrawal" and step == 0:
        # A separate grant. There are no retained states from this probe.
        return dict(usage="withdrawal", counts=deepcopy(data["deletion"]))
    if view not in ("bench", "room"):
        raise ValueError("不支持的实验视角")
    row = data["cuts"][step]
    epoch = data["epochs"][row["version"] - 1]
    upto = data["cuts"][: step + 1]
    keep = ("id", "mark", "version", "at", "count", "facts", "branch")
    if view == "bench":
        keep += ("group", "action", "audit", "proof")
    return deepcopy(
        dict(
            view=view,
            index=step,
            since=data["epochs"][0]["since"],
            binding={key: epoch[key] for key in ("since", "bound", "version", "requested")},
            rows=[{k: c[k] for k in keep} for c in upto],
            events=data["events"][: row["count"]],
            gaps=row["gaps"],
        )
    )
