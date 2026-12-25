"""Publish per-home Parquet files and an atomic READY marker. Never score this split."""

import argparse
from concurrent.futures import ProcessPoolExecutor

import pyarrow.parquet as pq
from homelearn.contracts import DAY, STEP_MIN
from homelearn.features.catalog import VOCABULARY
from homelearn.ingest import acquire
from homelearn.labels import LAST_SLOT, OBSERVE, SETTLE, START_SLOT
from homelearn.runtime import environment, read, save
from homelearn.storage import intact, inventory, parquet

from .datasets import PROTOCOL, RUNS, TEST, YEAR, fingerprints
from .sampling import POST, PRE, decisions, disconnect, disconnect_mask, validate
from .world import generate

BASE = RUNS / "bridge"
READY = BASE / "READY.json"
GLOB = "test/examples/H*.parquet"


def path_at(i):
    return BASE / "test" / "examples" / (TEST.key(i) + ".parquet")


def materialize(i):
    seed = TEST.seed_at(i)
    world = generate(TEST, i)
    data = acquire(world.signals, world.commands, seed)
    table = decisions(disconnect(data, disconnect_mask(world.signals.n, seed)))
    parquet(path_at(i), table)
    return table.num_rows


def verify_tables():
    paths = [path_at(i) for i in range(TEST.homes)]
    if set(BASE.glob(GLOB)) != set(paths):
        raise ValueError("test files missing or stray")
    original = YEAR.path / "examples" / "H0001.parquet"
    schema = pq.read_schema(original) if original.exists() else pq.read_schema(paths[0])
    for path in paths:
        table = pq.read_table(path, use_threads=False)
        validate(table)
        if table.schema != schema or len(table) != TEST.days:
            raise ValueError(path)
    return schema, paths


def verify():
    manifest = read(READY)
    if manifest["fingerprints"] != fingerprints() or not intact(BASE, manifest["files"]):
        raise ValueError("test or generator changed")
    _, paths = verify_tables()
    if manifest["files"] != inventory(BASE, paths):
        raise ValueError("incorrect inventory")


def publish(workers):
    if READY.exists():
        verify()
        print("Verified existing release", READY)
        return
    start = fingerprints()
    with ProcessPoolExecutor(workers) as pool:
        for i, rows in enumerate(pool.map(materialize, range(TEST.homes)), 1):
            if rows != TEST.days:
                raise ValueError(i)
            if i % 64 == 0:
                print(i, "homes", flush=True)
    schema, paths = verify_tables()
    if fingerprints() != start:
        raise RuntimeError("generator changed during export")
    save(
        READY,
        {
            "version": PROTOCOL["version"],
            "upstream": PROTOCOL["upstream"],
            "fingerprints": start,
            "population": "合成夏热冬冷三站气候，独立家庭，未经调参或评分。没有用户授权或自动化。",
            "split": "test",
            "glob": GLOB,
            "homes": TEST.homes,
            "days_per_home": TEST.days,
            "first_home": TEST.key(0),
            "last_home": TEST.key(TEST.homes - 1),
            "rows": TEST.homes * TEST.days,
            "schema": {f.name: str(f.type) for f in schema},
            "before": list(PRE),
            "after": list(POST),
            "features": VOCABULARY,
            "clock": {
                "day_first": 0,
                "step_minutes": STEP_MIN,
                "ticks_per_day": DAY,
                "entry_slots_inclusive": [START_SLOT, LAST_SLOT],
                "missing_tick": -1,
                "start_window_ticks": OBSERVE,
                "settle_ticks": SETTLE,
            },
            "labels": "start=1 表示首次有效入卧后 30 分钟内 P1 自然开机，0 为确认未开，空值未知。"
            "mode 制冷 0 制热 1，setpoint 摄氏度。仅在 0 <= start_ready < 查询 tick 时使用历史标签。"
            "duration、reach 单位分钟，另等 end_ready。eligibility 只筛机会，label_status 属于事后。",
            "read": "from pathlib import Path\nimport pandas as pd\n"
            "paths = sorted(Path('runs/bridge').glob('test/examples/H*.parquet'))\n"
            "home = pd.read_parquet(paths[0]).sort_values('day')",
            "environment": environment(),
            "files": inventory(BASE, paths),
        },
    )
    print("Released", READY)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.verify:
        verify()
        print("Verified", READY)
    else:
        publish(args.workers)
