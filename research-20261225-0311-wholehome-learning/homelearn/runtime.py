"""Run identity, deterministic streams and crash-safe artifacts."""

import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from functools import cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"


def configure(threads: int = 1):
    for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[key] = str(threads)
    os.environ.update(
        TABPFN_DISABLE_TELEMETRY="1",
        HF_HUB_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        DO_NOT_TRACK="1",
        PYTHONDONTWRITEBYTECODE="1",
    )


def encode(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, ensure_ascii=False, allow_nan=False)


def seed_for(*parts) -> int:
    # Stable across machines, subprocesses and order of requested datasets.
    return int.from_bytes(hashlib.blake2b(encode(parts).encode(), digest_size=8).digest(), "little")


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def signature(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


@contextmanager
def writing(path: Path) -> Iterator[Path]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=path.name + ".", suffix=".part", delete=False
    ) as f:
        tmp = Path(f.name)
    try:
        yield tmp
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def save(path: Path, data):
    with writing(path) as tmp:
        tmp.write_text(encode(data) + "\n", encoding="utf8")


def read(path: Path):
    return json.loads(path.read_text(encoding="utf8"))


def source_signature(*areas: str) -> str:
    sources = []
    for area in areas:
        path = ROOT / "homelearn" / area
        files = [path] if path.is_file() else sorted(path.rglob("*.py"))
        if not files:
            raise ValueError(f"empty source area: {area}")
        for f in files:
            sources.append((f.relative_to(ROOT).as_posix(), digest(f)))
    return signature(sources)


@cache
def environment():
    try:
        head = (
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, stderr=subprocess.DEVNULL)
            .decode()
            .strip()
        )
    except (OSError, subprocess.CalledProcessError):
        head = None
    packages = {}
    for key in ("numpy", "pandas", "pyarrow", "scipy", "duckdb", "scikit-learn", "torch", "tabpfn"):
        try:
            packages[key] = version(key)
        except PackageNotFoundError:
            packages[key] = None
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "packages": packages,
        "git": head,
    }


@dataclass(frozen=True)
class Cohort:
    name: str
    homes: int
    days: int
    seed: int
    generator: str = "standard"
    partition: str = "development"

    def __post_init__(self):
        if not self.name.isascii() or not self.name.replace("-", "").isalnum():
            raise ValueError("use an alphanumeric cohort name")
        if self.generator not in ("standard", "alternate") or self.partition not in (
            "development",
            "blind",
        ):
            raise ValueError("invalid generator or partition")
        if not (1 <= self.homes <= 100000 and 1 <= self.days <= 3650):
            raise ValueError("cohort size outside simulator limits")

    @property
    def path(self):
        return RUNS / self.name

    def key(self, index: int):
        if not 0 <= index < self.homes:
            raise IndexError(index)
        return f"H{index + 1:04d}"

    def seed_at(self, index: int):
        return seed_for(self.seed, self.generator, self.partition, self.key(index))

    def info(self):
        return asdict(self)
