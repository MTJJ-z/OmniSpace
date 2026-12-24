"""Read-only views of one controlled sensor history at a time. No MQTT access."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data/order.json"
DIGEST = "5e2087d072db002ce7e2b4a066e79617e997ebd0c5d42c6dee5c23498bc5594c"
TAGS = {
    "sensor.omni_bed_meter": "meter",
    "binary_sensor.omni_bed_motion": "motion",
    "climate.omni_bed_unit": "unit",
}


def _alias(row):
    return f"{TAGS[row['key']]}-{row['profile']}-{row['cycle']}"


@lru_cache(maxsize=1)
def _load():
    try:
        raw = DATA.read_bytes()
    except OSError as exc:
        raise ValueError("找不到采样顺序记录") from exc
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("采样顺序记录与版本不符")
    source = json.loads(raw)
    rows = source.pop("cases")
    index = {name: r for r in rows for name in (r["task"], _alias(r))}
    # No outcomes, task assignments or random seed in the initial lab response.
    meta = {k: source[k] for k in ("core", "python", "mode", "role", "trigger", "rounds", "sources")}
    return meta | dict(sha256=DIGEST, trials=len(rows), instruments=TAGS), index


def overview():
    try:
        meta, _ = _load()
    except ValueError:
        return {"available": False}
    return dict(available=True, **deepcopy(meta))


def inspect(name, step):
    _, index = _load()
    if not isinstance(name, str) or name not in index or type(step) is not int or not 0 <= step <= 3:
        raise ValueError("采样试验位置无效")
    r = index[name]
    first = r["first"]
    # 0 and 1 are two information sets at the same pre-command instant.
    # The latter includes the history through that instant, without the outcome.
    result = {k: r[k] for k in ("task", "read", "armed", "confirmed", "expires", "version")}
    result.update(step=step, at=first["at"], readings=first["readings"])
    if step >= 1:
        result.update(key=r["key"], samples=r["samples"], move=r["move"], since=first["since"])
    if step >= 2:
        result.update(
            at=first["verified"],
            cycle=r["cycle"],
            profile=r["profile"],
            first=first,
            commands=[c for c in r["commands"] if c["received"] <= first["verified"]],
        )
    if step == 3:
        result.update(
            at=r["follow"]["verified"],
            refreshed=r["refreshed"],
            follow=r["follow"],
            commands=r["commands"],
        )
    return deepcopy(result)
