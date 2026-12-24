"""Separate, read-only inspection of HA metadata and deliberately altered inputs."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace
from pathlib import Path

from .native import Metadata, describe

DATA = Path(__file__).resolve().parents[1] / "data/types.json"
DIGEST = "20b0cc1ff59b2f18b42aeffb0192d08c48ffd73b8b2b9c181c3d37d531122883"
MASKS = {
    "full": (),
    "class": ("device_class",),
    "period": ("state_class",),
    "unit": ("unit",),
    "domain": ("device_class", "state_class", "unit"),
}


def project(row, mask):
    meta = Metadata(**{k: row[k] for k in ("device_class", "state_class", "unit")})
    subset = replace(meta, **dict.fromkeys(MASKS[mask]))
    hint = describe(row["entity"].split(".")[0], subset, row["attribute"])
    return asdict(hint)


def compare(rows):
    return [row | {"views": {mask: project(row, mask) for mask in MASKS}} for row in rows]


def report():
    try:
        raw = DATA.read_bytes()
    except OSError as exc:
        raise ValueError("找不到原生字段实验记录") from exc
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("字段记录与版本不符")
    doc = json.loads(raw)
    return doc | {"sha256": DIGEST, "inventory": compare(doc["inventory"])}


def inspect(view, step):
    """Keep complete inspection tables separate from the reader's timeline."""
    if type(step) is not int or step < 0:
        raise ValueError("字段实验位置无效")
    doc = report()
    common = {k: doc[k] for k in ("core", "python", "sha256", "origin", "sources")}
    if view == "fields" and step == 0:
        return common | dict(role=doc["role"], inventory=doc["inventory"])
    if view == "checks" and step == 0:
        return common | dict(role=doc["fixture"], checks=doc["checks"])
    if view == "stream" and step < len(doc["stream"]):
        return common | dict(
            role=doc["role"], step=step, total=len(doc["stream"]), stream=doc["stream"][: step + 1]
        )
    raise ValueError("字段实验位置无效")
