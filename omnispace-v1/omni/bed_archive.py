"""Prefix view of an isolated Core trial. No client, service or credentials."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data/bed-core.json"
DIGEST = "d5676ab62f4340612bc959fcf40184080f426f27e1452b807b0f6e150e94e49c"


@lru_cache(maxsize=1)
def _load():
    try:
        raw = DATA.read_bytes()
        r = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise ValueError("无法读取卧室实验文件") from exc
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("卧室实验记录与版本不符")
    cases = {c["name"]: c for c in r.pop("cases")}
    return r, cases, DIGEST


def _points(row):
    points = [("decision", row["started"])]
    for item in row["controls"]:
        if item["status"] == "confirmed":
            points.append(("confirm", item["at"]))
    for item in row["events"]:
        points.append((item["kind"], item["at"]))
    points.append(("end", row["ended"]))
    return points


def overview():
    try:
        source, cases, digest = _load()
    except ValueError:
        return {"available": False}
    return deepcopy(source) | {
        "available": True,
        "steps": {key: len(_points(row)) for key, row in cases.items()},
        "sha256": digest,
    }


def inspect(name, step):
    _, cases, _ = _load()
    if not isinstance(name, str) or name not in cases or type(step) is not int:
        raise ValueError("隔离卧室场景无效")
    row = cases[name]
    points = _points(row)
    if not 0 <= step < len(points):
        raise ValueError("隔离卧室回放位置无效")
    # The first step is intentionally a view of planning, even when two
    # operations happen within one OS timer tick.
    at = points[step][1]
    terminal = step == len(points) - 1
    result = {
        k: row[k]
        for k in ("name", "trigger", "task", "started", "read_at", "snapshot", "grant", "decision")
    }

    def before(key, field):
        if step == 0:
            return []
        return [item for item in row[key] if terminal or item.get(field, float("inf")) <= at]

    result.update(
        step=step,
        at=at,
        points=points[: step + 1],
        controls=before("controls", "at"),
        reviews=before("reviews", "at"),
        commands=before("commands", "received"),
        events=before("events", "at"),
        notices=before("notices", "at"),
    )
    if result["commands"]:
        result["deadline"] = row["deadline"]
    if row.get("bench_late") and all(r["seen"] <= at for r in row["bench_late"].values()):
        result["bench_late"] = row["bench_late"]
    if terminal:
        for key in ("ended", "result", "probe", "mutated_fields", "reader_denials", "closure"):
            if key in row:
                result[key] = row[key]
    return deepcopy(result)
