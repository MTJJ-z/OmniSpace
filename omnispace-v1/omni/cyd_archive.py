"""A prefix of a synthetic gateway trial, with HA observations and lab data kept apart."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data/cyd-core.json"
DIGEST = "32ce5b304e55b2e727fb6424db855f938348818b0151779fc0e2969fe27677a4"


@lru_cache(maxsize=1)
def _load():
    try:
        raw = DATA.read_bytes()
    except OSError as exc:
        raise ValueError("找不到网关实测记录") from exc
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("网关实测记录与版本不符")
    meta = json.loads(raw)
    events = meta.pop("events")
    meta.pop("loopback")  # Confirmation on restart is later evidence.
    cuts = [i for i, x in enumerate(events) if x["kind"] == "read"]
    return meta, events, cuts


def overview():
    try:
        meta, _, cuts = _load()
    except ValueError:
        return {"available": False}
    return dict(available=True, steps=len(cuts), sha256=DIGEST, **deepcopy(meta))


def inspect(view, step):
    _, events, cuts = _load()
    if view not in ("ha", "bench") or type(step) is not int or not 0 <= step < len(cuts):
        raise ValueError("未知的网关记录位置")
    prefix = events[: cuts[step] + 1]
    # The application can read HA service outcomes and the selected entity
    # states. A reply held inside the fixture exists only on the bench.
    readings = [
        {k: e[k] for k in ("label", "states", "area", "registry", "t")}
        for e in prefix
        if e["kind"] == "read"
    ]
    services = [
        {k: e[k] for k in ("t", "op", "outcome", "elapsed")} for e in prefix if e["kind"] == "service"
    ]
    result = dict(view=view, step=step, readings=readings, services=services)
    if view == "bench":
        result["trace"] = prefix
    return deepcopy(result)


MOVES = DATA.with_name("cyd-moves.json")
MOVES_SHA = "19c4a474c95c60a3bf620b3c8de14770f9bc98b7a97e59f23ad4cd058acf8b51"


def moves():
    """Independent repeated trials. Never added to a single-run HA or bench prefix."""
    try:
        raw = MOVES.read_bytes()
    except OSError as exc:
        raise ValueError("找不到换房复验记录") from exc
    if hashlib.sha256(raw).hexdigest() != MOVES_SHA:
        raise ValueError("换房复验记录与版本不符")
    return json.loads(raw) | {"sha256": MOVES_SHA}
