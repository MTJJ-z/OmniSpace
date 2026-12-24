"""Immutable local receipts for a paired study, with separate views and outcomes.

Designed to detect mistaken reuse or modification, not malicious local rewrites.
The CLI never deserialises held-out outcomes until all forecasts are committed.
"""

from __future__ import annotations

import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np
import scipy
import sklearn
import torch

from omni import room_channels as c

from ..asking.ledger import arrays, digest, fingerprint, json_bytes, read, save_arrays, write
from . import families as f
from . import panels
from .fit import Features
from .inputs import View
from .metrics import Book

BASE = Path(__file__).resolve().parents[2]
DEPENDS = {
    "omni": ("__init__", "room_channels", "room_graph", "light", "series", "ask_runtime", "rare"),
    "experiments": ("__init__", "views", "metrics", "baselines"),
    "experiments/asking": ("__init__", "ledger", "population"),
    "experiments/rare": ("__init__", "models"),
    "experiments/rooms": (
        "__init__",
        "__main__",
        "families",
        "fit",
        "inputs",
        "ledger",
        "meter",
        "metrics",
        "net",
        "panels",
        "design",
        "bench",
        "selection",
        "holdout",
        "study",
    ),
}
SOURCES = tuple(sorted(f"{folder}/{name}.py" for folder, names in DEPENDS.items() for name in names))
DEVELOP = f.TRAIN + f.VALID


def stamp(value):
    return digest(json_bytes(value))


def receipt(path, payload):
    return write(path, dict(value=payload, sha256=stamp(payload)))


def verify_receipt(path):
    msg = read(path)
    if set(msg) != {"value", "sha256"} or stamp(msg["value"]) != msg["sha256"]:
        raise ValueError(f"文件校验失败 {path.name}")
    return msg["value"]


def identity(pilot):
    return dict(
        schema=c.SCHEMA,
        version=1,
        pilot=bool(pilot),
        seeds=list(f.PILOT if pilot else f.SEEDS),
        design=asdict(f.Design.pilot() if pilot else f.Design()),
        runtime=dict(
            python=sys.version.split()[0],
            numpy=np.__version__,
            scipy=scipy.__version__,
            sklearn=sklearn.__version__,
            torch=str(torch.__version__),
        ),
        code={name: fingerprint(BASE / name) for name in SOURCES},
    )


def keys(seed, part):
    return [f"{seed}/{part}/{case}.npz" for case in (*panels.scenarios(part), "observed")]


def seal(root, pilot):
    if (root / "sealed.json").exists():
        return Study(root, pilot)
    if (root / "selection.json").exists() or (root / "plan.json").exists():
        raise ValueError("已锁定的研究缺少分区，不能再生成")
    if root.exists() and not (root / "contract.json").exists() and any(root.iterdir()):
        raise ValueError("请使用空的研究目录")
    protocol = identity(pilot)
    receipt(root / "contract.json", protocol)
    design = f.Design(**protocol["design"])
    files = {}
    for seed in protocol["seeds"]:
        for part in f.ALL:
            cases, book = panels.build(seed, design, part)
            arrays_by_name = {**cases, "observed": book}
            for name, obj in arrays_by_name.items():
                key = f"{seed}/{part}/{name}.npz"
                files[key] = save_arrays(root / "data" / key, obj.arrays())
        print(f"sealed {seed}  {len(f.ALL)} partitions", flush=True)
    receipt(root / "sealed.json", dict(contract=stamp(protocol), files=files))
    return Study(root, pilot)


class Study:
    def __init__(self, root, pilot=False):
        if not __debug__:
            raise RuntimeError("请启用断言")
        self.root = Path(root)
        protocol = verify_receipt(self.root / "contract.json")
        if protocol != identity(pilot):
            raise ValueError("研究配置、版本或源码不符")
        self.pilot = bool(pilot)
        self.seeds = tuple(protocol["seeds"])
        self.d = f.Design(**protocol["design"])
        self.d.check()
        manifest = verify_receipt(self.root / "sealed.json")
        self.data = manifest["files"]
        all_keys = {k for seed in self.seeds for part in f.ALL for k in keys(seed, part)}
        if manifest["contract"] != stamp(protocol) or set(self.data) != all_keys:
            raise ValueError("研究分区不完整")
        self.id = stamp(manifest)

    def _authorize(self, seed, part, *, scoring=False):
        if type(seed) is not int or seed not in self.seeds or part not in f.ALL:
            raise ValueError("未知的随机种子或时期")
        if part in DEVELOP:
            return
        lock = self.root / "selection.json"
        if not lock.is_file() or verify_receipt(lock).get("sealed") != self.id:
            raise PermissionError("输入仍封存")
        if scoring:
            opened = self.root / "opened.json"
            plan = self.root / "plan.json"
            if (
                not opened.is_file()
                or not plan.is_file()
                or verify_receipt(opened) != dict(plan=fingerprint(plan), selection=fingerprint(lock))
            ):
                raise PermissionError("结果仍封存")

    def _view(self, seed, part, case):
        self._authorize(seed, part)
        key = f"{seed}/{part}/{case}.npz"
        if key not in self.data or case not in panels.scenarios(part):
            raise ValueError("未知分区或观测条件")
        view = View(**arrays(self.root / "data" / key, self.data[key]))
        return Features.pack(view)

    def _score(self, seed, part):
        self._authorize(seed, part, scoring=True)
        key = f"{seed}/{part}/observed.npz"
        if key not in self.data:
            raise ValueError("未知评估分区")
        book = Book(**arrays(self.root / "data" / key, self.data[key]))
        book.check()
        return book

    def view(self, seed, part, case="main"):
        if part not in DEVELOP:
            raise PermissionError("开发期不能打开最终输入")
        return self._view(seed, part, case)

    def labels(self, seed, part):
        if part not in DEVELOP:
            raise PermissionError("开发期不能打开最终结果")
        return self._score(seed, part)

    def check_sealed(self, parts=f.ALL):
        # Recheck provenance at stage boundaries even in a single long process.
        if Study(self.root, self.pilot).id != self.id:
            raise ValueError("分区标识已变更")
        for key, signature in self.data.items():
            if key.split("/")[1] not in parts:
                continue
            if fingerprint(self.root / "data" / key) != signature:
                raise ValueError("研究分区校验失败")

    def guard_dev(self):
        for key in ("selection", "plan", "opened", "complete"):
            if (self.root / f"{key}.json").exists():
                raise PermissionError("已锁定，不能继续开发或换模型")


def save_prediction(path, group, key, items):
    payload = {name: np.ascontiguousarray(a, dtype="<f8") for name, a in items.items()}
    meta = dict(group=group, key=key, digests={k: digest(v.tobytes()) for k, v in payload.items()})
    return save_arrays(path, dict(payload, _receipt=np.frombuffer(json_bytes(meta), dtype="uint8")))


def prediction(path, group, key, names, n, expected=None):
    items = arrays(path, expected)
    token = items.pop("_receipt").tobytes()
    if set(names) != set(items):
        raise ValueError("预测分支缺失或多余")
    meta = dict(group=group, key=key, digests={k: digest(v.tobytes()) for k, v in items.items()})
    if token != json_bytes(meta):
        raise ValueError("预测不属于该批次或内容已变更")
    for v in items.values():
        if (
            v.shape != (n, len(c.TASKS))
            or v.dtype != "<f8"
            or not np.isfinite(v).all()
            or (v < 0).any()
            or (v > 1).any()
        ):
            raise ValueError("预测分数无效")
    return items
