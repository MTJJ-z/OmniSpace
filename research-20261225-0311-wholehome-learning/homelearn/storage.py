"""Public telemetry layout and partition-level integrity. No simulator inputs here."""

from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from homelearn.runtime import ROOT, Cohort, digest, read, writing


def settings(name: str) -> Cohort:
    path = Path(name)
    if not path.is_file():
        path = ROOT / "configs" / (name + ".json")
    return Cohort(**read(path))


def parquet(path: Path, table: pa.Table):
    with writing(path) as tmp:
        pq.write_table(table, tmp, compression="zstd", compression_level=2, write_statistics=True)


def inventory(base: Path, items):
    return {
        path.relative_to(base).as_posix(): {"sha256": digest(path), "bytes": path.stat().st_size}
        for path in items
    }


def intact(base: Path, files: dict, full: bool = True):
    if not files:
        return False
    for rel, expected in files.items():
        path = base / rel
        if not path.is_file() or path.stat().st_size != expected["bytes"]:
            return False
        if full and digest(path) != expected["sha256"]:
            return False
    return True


@dataclass(frozen=True)
class Public:
    path: Path

    @classmethod
    def for_home(cls, cohort: Cohort, index: int):
        return cls(cohort.path / "public" / cohort.key(index))

    def describe(self):
        return read(self.path / "home.json")

    def samples(self, columns=None):
        return pq.read_table(self.path / "signals.parquet", columns=columns, use_threads=False)

    def activity(self, device=None):
        filters = [("object", "=", device)] if device else None
        return pq.read_table(self.path / "events.parquet", filters=filters, use_threads=False)
