"""Public parquet schema. Debug truth and loss counters are intentionally not serialized here."""

from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from homelearn.runtime import digest, read, save, writing

from .sensors import DTYPE, Observations

HEADER = ("received_s", "channel", "device_s", "value")
SCHEMA = pa.schema(
    [pa.field(key, pa.from_numpy_dtype(DTYPE.fields[key][0]), nullable=False) for key in HEADER]
)
RESERVED = (
    "member",
    "actor",
    "occupancy",
    "p1",
    "sleep",
    "count.",
    "guests",
    "exchange",
    "intent",
    "presence.count",
    "truth",
    "schedule",
    "task",
    "arrival",
    "exercise",
    "trip",
)


def check_names(names):
    if len(names) != len(set(names)) or not names:
        raise ValueError("inventory")
    for name in names:
        if any(part in name.lower() for part in RESERVED) or name.count(".") != 2:
            raise ValueError(f"private field: {name}")


def publish(folder: Path, obs: Observations):
    device_list = [{"name": p.name, "unit": p.unit} for p in obs.probes]
    check_names([c["name"] for c in device_list])
    if obs.packets.dtype != DTYPE:
        raise ValueError("unapproved packet columns")
    table = pa.Table.from_arrays([obs.packets[key] for key in HEADER], schema=SCHEMA)
    dest = folder / "packets.parquet"
    with writing(dest) as tmp:
        pq.write_table(
            table,
            tmp,
            compression="zstd",
            use_dictionary=["channel", "value"],
            write_statistics=True,
            row_group_size=100000,
        )
    save(folder / "channels.json", device_list)
    return {name: digest(folder / name) for name in ["channels.json", "packets.parquet"]}


def verify_public(folder: Path, seconds: int, expected: dict[str, str]):
    if set(p.name for p in folder.iterdir()) != {"channels.json", "packets.parquet"}:
        raise ValueError("unexpected file in packet directory")
    inventory = read(folder / "channels.json")
    if set(expected) != {"channels.json", "packets.parquet"} or any(
        digest(folder / p) != h for p, h in expected.items()
    ):
        raise ValueError("public digest")
    if any(set(c) != {"name", "unit"} for c in inventory):
        raise ValueError("inventory metadata")
    check_names([c["name"] for c in inventory])
    file = pq.ParquetFile(folder / "packets.parquet")
    if file.schema_arrow != SCHEMA or not file.metadata.num_rows:
        raise ValueError("wrong packet type")
    prev = 0
    for batch in file.iter_batches(use_threads=False):
        t = batch.column("received_s").to_numpy()
        channels = batch.column("channel").to_numpy()
        if not (prev <= t[0] <= t[-1] < seconds and (np.diff(t) >= 0).all()):
            raise ValueError("receipt clock")
        if (
            channels.min() < 0
            or channels.max() >= len(inventory)
            or not np.isfinite(batch.column("value").to_numpy()).all()
        ):
            raise ValueError("values")
        prev = t[-1]
    return file.metadata.num_rows
