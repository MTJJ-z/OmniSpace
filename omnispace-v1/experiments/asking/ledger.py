"""Single-directory, single-study provenance with separate contexts and outcomes.

Receipts catch accidental changes. They are reproducibility checks on local files,
not access control against a user rewriting the directory or program.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import scipy
import sklearn

from .population import (
    DEV,
    DEV_AUDIT,
    PARTS,
    PILOT,
    SEEDS,
    TEST,
    TEST_AUDIT,
    TRAIN,
    Answers,
    Design,
    Panel,
    generate,
)

PROJECT = Path(__file__).resolve().parents[2]
MODULES = {
    "omni": ("__init__", "memory", "preference", "ask_runtime", "series", "light", "rare"),
    "experiments": ("__init__", "baselines", "views", "metrics"),
    "experiments/rare": ("__init__", "models"),
    "experiments/asking": (
        "__init__",
        "__main__",
        "branches",
        "guard",
        "ledger",
        "measure",
        "models",
        "policy",
        "population",
        "portable",
        "run",
        "summary",
    ),
}
SOURCES = tuple(sorted(f"{package}/{name}.py" for package, names in MODULES.items() for name in names))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(path):
    return digest(path.read_bytes())


def json_bytes(value):
    return (
        json.dumps(value, allow_nan=False, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode()


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def put(path, data):
    """Write once. A session may retry identical work, never replace other results."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=".pending-") as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            os.link(tmp.name, path)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != data:
                raise ValueError(f"已有其他内容，拒绝覆盖 {path}") from None
        else:
            path.chmod(0o400)
    return digest(data)


def write(path, value):
    data = json_bytes(value)
    if path.suffix == ".gz":
        data = gzip.compress(data, compresslevel=6, mtime=0)
    return put(path, data)


def save_arrays(path, items):
    data = io.BytesIO()
    np.savez_compressed(data, **items)
    return put(path, data.getvalue())


def arrays(path, expected=None):
    data = path.read_bytes()
    if expected is not None and digest(data) != expected:
        raise ValueError(f"分区内容已更改 {path}")
    with np.load(io.BytesIO(data), allow_pickle=False) as raw:
        out = dict(raw)
    for v in out.values():
        v.flags.writeable = False
    return out


def prefix(seed, part):
    return f"{seed}/{part}"


def files(folder):
    return {
        path.relative_to(folder).as_posix(): fingerprint(path)
        for path in sorted(folder.rglob("*"))
        if path.is_file() and not path.name.startswith(".pending-")
    }


def provenance(small):
    return dict(
        version=1,
        seeds=list(PILOT if small else SEEDS),
        pilot=small,
        runtime=dict(
            python=sys.version.split()[0],
            numpy=np.__version__,
            scipy=scipy.__version__,
            sklearn=sklearn.__version__,
        ),
        code={name: fingerprint(PROJECT / name) for name in SOURCES},
    )


def seal(root, small):
    if not __debug__:
        raise RuntimeError("实验需要开启 Python 断言")
    version = provenance(small)
    marker = root / "version.json"
    if not marker.exists() and root.exists() and any(root.iterdir()):
        raise ValueError("请使用全新的输出目录")
    write(marker, version)
    manifest = root / "inputs.json"
    if manifest.exists():
        return Study(root, small)
    data = {}
    for seed in version["seeds"]:
        design = Design(seed, small)
        for part in PARTS:
            spec = design.split(part)
            name = prefix(seed, part)
            panel, answers = generate(spec)
            info = {"spec": asdict(spec)}
            for label, values in (("context", panel), ("outcomes", answers)):
                path = root / "inputs" / name / (label + ".npz")
                info[label] = save_arrays(path, values.arrays())
            data[name] = info
        print("sealed synthetic cohort", seed, flush=True)
    write(manifest, dict(version=fingerprint(marker), data=data))
    return Study(root, small)


class Study:
    def __init__(self, root, small):
        if not __debug__:
            raise RuntimeError("实验需要开启 Python 断言")
        self.root = root
        marker = root / "version.json"
        info = read(marker)
        if info != provenance(small):
            raise ValueError("代码、运行环境或研究规模已变化")
        self.version = info
        self.seeds = info["seeds"]
        index = read(root / "inputs.json")
        self.input_sha = fingerprint(root / "inputs.json")
        self.meta = index["data"]
        if index["version"] != fingerprint(marker):
            raise ValueError("研究版本和数据清单不一致")
        for seed in self.seeds:
            for part in PARTS:
                if self.meta[prefix(seed, part)]["spec"] != asdict(Design(seed, small).split(part)):
                    raise ValueError("家庭或时间切分改变")
        self._stage = "dev"

    def load(self, seed, part, *, labels=False):
        if part in TEST and (self._stage == "dev" or (labels and self._stage != "score")):
            raise ValueError("禁止提前读取最终上下文或结果")
        if part in TEST_AUDIT and self._stage == "dev":
            raise ValueError("最终阶段的过往随机记录尚未开放")
        if labels and part == "wait":
            raise ValueError("估计等待价值不需要读取潜在回答")
        name = prefix(seed, part)
        slot = "outcomes" if labels else "context"
        path = self.root / "inputs" / name / (slot + ".npz")
        items = arrays(path, self.meta[name][slot])
        return (Answers if labels else Panel)(**items)

    def pair(self, seed, part):
        return self.load(seed, part), self.load(seed, part, labels=True)

    def check_dev(self):
        if (
            self.version != provenance(self.version["pilot"])
            or read(self.root / "version.json") != self.version
        ):
            raise ValueError("运行期间代码或环境变化")
        if fingerprint(self.root / "inputs.json") != self.input_sha:
            raise ValueError("数据清单已改变")
        for seed in self.seeds:
            for part in TRAIN + DEV_AUDIT + DEV:
                name = prefix(seed, part)
                for slot in ("context", "outcomes"):
                    if slot == "outcomes" and part == "wait":
                        continue
                    path = self.root / "inputs" / name / (slot + ".npz")
                    if fingerprint(path) != self.meta[name][slot]:
                        raise ValueError("开发数据与封存版本不一致")

    def plan_access(self, decision):
        self.check_dev()
        expected = {
            "inputs": self.input_sha,
            "artifacts": files(self.root / "dev"),
            "selection": decision,
        }
        if not expected["artifacts"] or read(self.root / "selection.json") != expected:
            raise ValueError("选型与开发证据不一致")
        self._stage = "plan"

    def score_access(self):
        if self._stage != "plan":
            raise ValueError("先核对选型，再核对所有预先承诺的决策")
        self.check_dev()
        if read(self.root / "opened.json") != {"selection": fingerprint(self.root / "selection.json")}:
            raise ValueError("首次打开的选型版本不一致")
        record = self.root / "commitments.json"
        plans = files(self.root / "plans")
        required = {prefix(seed, k) + ".npz" for seed in self.seeds for k in TEST}
        required.update(f"{seed}/checks.json" for seed in self.seeds)
        if set(plans) != required or read(record) != dict(
            selection=fingerprint(self.root / "selection.json"), plans=plans
        ):
            raise ValueError("最终时段选择尚未全部固定或已被改动")
        self._stage = "score"
