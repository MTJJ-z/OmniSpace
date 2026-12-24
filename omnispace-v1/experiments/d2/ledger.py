"""Content-addressed checkpoints for a single synthetic experiment.

Prevent accidental access, mixing and stale results in this CLI. These
receipts do not defend against a local user rewriting the code or inputs.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import scipy
import sklearn

from ..asking.ledger import arrays, fingerprint, read, save_arrays, write
from . import population as p

PROJECT = Path(__file__).resolve().parents[2]
DEPENDENCIES = {
    "omni": ("__init__", "ask_runtime", "d2", "d2_policy", "light", "series", "rare"),
    "experiments": ("__init__", "metrics", "views", "baselines"),
    "experiments/asking": ("__init__", "ledger", "population"),
    "experiments/rare": ("__init__", "models"),
    "experiments/d2": (
        "__init__",
        "__main__",
        "population",
        "models",
        "score",
        "effect",
        "oracle",
        "ledger",
        "portable",
        "run",
    ),
}
SOURCES = tuple(
    sorted(f"{folder}/{name}.py" for folder, items in DEPENDENCIES.items() for name in items)
)
STAGES = ("fit", "commit", "evaluate", "unseal")
DEVELOP = p.TRAIN + p.DEV
TYPES = {"context": p.Panel, "log": p.Observed, "truth": p.Oracle}


def stamp(pilot):
    if not __debug__:
        raise RuntimeError("需要开启 Python 断言")
    return dict(
        version="synthetic-D2/1",
        pilot=pilot,
        seeds=list(p.PILOT if pilot else p.SEEDS),
        runtime=dict(
            python=sys.version.split()[0],
            numpy=np.__version__,
            scipy=scipy.__version__,
            sklearn=sklearn.__version__,
        ),
        code={f: fingerprint(PROJECT / f) for f in SOURCES},
    )


def partition(root, seed, part, key):
    return root / "inputs" / str(seed) / part / (key + ".npz")


def seal(root, pilot):
    """Generate all partitions before fitting. Never serialize unused train oracles."""
    marker = root / "version.json"
    if root.is_symlink() or (not marker.exists() and root.exists() and any(root.iterdir())):
        raise ValueError("请为本次试验选择新的空目录")
    code = stamp(pilot)
    write(marker, code)
    index = root / "index.json"
    if index.exists():
        return Study(root, pilot)
    inputs = {}
    for seed in code["seeds"]:
        design = p.Design(seed, pilot)
        for part in p.PARTS:
            panel, row, truth = p.generate(design, part)
            p.check_panel(panel, design, part)
            p.check_log(panel, row)
            p.check_oracle(row, truth)
            meta = dict(block=list(design.cohort(part)))
            for key, value in (("context", panel), ("log", row), ("truth", truth)):
                if key == "truth" and part not in p.TEST:
                    continue
                meta[key] = save_arrays(partition(root, seed, part, key), value.export())
            inputs[f"{seed}/{part}"] = meta
        print("SEALED", seed, flush=True)
    write(index, dict(version=fingerprint(marker), inputs=inputs))
    return Study(root, pilot)


def artifacts(stage, seeds):
    if stage == "fit":
        return (
            "validation.json",
            "selection.json",
            *(f"models/{s}.json.gz" for s in seeds),
            *(f"cost/{s}.json" for s in seeds),
        )
    if stage == "commit":
        return tuple(f"plans/{s}/{part}.npz" for s in seeds for part in p.TEST)
    if stage == "evaluate":
        return ("observed.json",)
    if stage == "unseal":
        return ("oracle.json",)
    raise ValueError("未知阶段")


class Study:
    def __init__(self, root, pilot):
        self.root = root
        self.pilot = pilot
        self.version = stamp(pilot)
        self.index = read(root / "index.json")
        self.index_key = fingerprint(root / "index.json")
        self.seeds = self.version["seeds"]
        self.current = 0
        self.receipts = {}
        self.frozen()
        for seed in self.seeds:
            for part in p.PARTS:
                row = self.index["inputs"][f"{seed}/{part}"]
                expected = set(TYPES) if part in p.TEST else {"context", "log"}
                if set(row) != expected | {"block"} or row["block"] != list(
                    p.Design(seed, pilot).cohort(part)
                ):
                    raise ValueError("试验样本或家庭切分变化")

    def frozen(self):
        if (
            self.root.is_symlink()
            or stamp(self.pilot) != self.version
            or self.version != read(self.root / "version.json")
            or self.index["version"] != fingerprint(self.root / "version.json")
            or self.index_key != fingerprint(self.root / "index.json")
        ):
            raise ValueError("试验目录、代码、环境或划分清单改变")

    def hash(self, seed, part, key):
        if seed not in self.seeds or part not in p.PARTS or key not in TYPES:
            raise ValueError("非法分区")
        if part in p.TEST:
            required = {"context": 1, "log": 2, "truth": 3}[key]
            if self.current < required:
                raise ValueError("未锁定前一阶段，不能提前读取最终分区")
        elif key == "truth":
            raise ValueError("不生成开发家庭的模拟留底文件")
        return self.index["inputs"][f"{seed}/{part}"][key]

    def load(self, seed, part, key):
        token = self.hash(seed, part, key)
        path = partition(self.root, seed, part, key)
        if path.is_symlink():
            raise ValueError("不能引用外部样本")
        obj = TYPES[key](**arrays(path, token))
        if key == "context":
            p.check_panel(obj, p.Design(seed, self.pilot), part)
        return obj

    def checked(self, name):
        if name not in self.receipts or fingerprint(self.root / name) != self.receipts[name]:
            raise ValueError(f"产物尚未锁定或已变化 {name}")
        return self.root / name

    def _audit(self, through, save):
        self.frozen()
        previous = self.index_key
        receipt = {}
        for stage in STAGES[:through]:
            names = artifacts(stage, self.seeds)
            hashes = {name: fingerprint(self.root / name) for name in names}
            if any((self.root / name).is_symlink() for name in names):
                raise ValueError("不能在试验间引用文件")
            marker = self.root / f"locked-{stage}.json"
            expected = dict(stage=stage, previous=previous, artifacts=hashes)
            if save == stage:
                write(marker, expected)
            if read(marker) != expected:
                raise ValueError("阶段记录与文件不一致")
            previous = fingerprint(marker)
            receipt.update(hashes)
        self.receipts = receipt
        self.current = through

    def authorize(self, stage):
        """Verify all earlier stages in order. Loading final outcomes is still gated."""
        self._audit(STAGES.index(stage), None)

    def finish(self, stage):
        if self.current != STAGES.index(stage):
            raise ValueError("先完成前一阶段")
        # Validate only partitions available to this step, never later labels.
        for seed in self.seeds:
            for part in p.PARTS:
                if part in p.TEST and self.current == 0:
                    continue
                for key in tuple(TYPES)[: self.current] if part in p.TEST else ("context", "log"):
                    path = partition(self.root, seed, part, key)
                    if path.is_symlink() or fingerprint(path) != self.hash(seed, part, key):
                        raise ValueError("输入分区有变化")
        self._audit(self.current + 1, stage)

    def verify(self):
        self._audit(len(STAGES), None)
        for seed in self.seeds:
            for part in p.PARTS:
                for key in tuple(TYPES) if part in p.TEST else ("context", "log"):
                    path = partition(self.root, seed, part, key)
                    if path.is_symlink() or fingerprint(path) != self.hash(seed, part, key):
                        raise ValueError("输入分区有变化")
