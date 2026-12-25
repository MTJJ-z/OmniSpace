"""Bounded and resumable CPU jobs. Each child owns its output partition."""

import os
import sqlite3
import time
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import psutil
import pyarrow as pa

from homelearn.runtime import configure


def setup_worker():
    configure()
    pa.set_cpu_count(1)
    pa.set_io_thread_count(1)
    if os.name == "nt":
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)


@contextmanager
def single_writer(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(directory / "job.sqlite", timeout=0.2)
    try:
        db.execute("BEGIN IMMEDIATE")
        yield
    finally:
        db.close()


def process(fn, jobs, workers: int = 1, interval=25):
    jobs = list(jobs)
    if not 1 <= workers <= 12:
        raise ValueError("choose 1 to 12 workers")
    started = time.monotonic()
    checkpoint = started
    with ProcessPoolExecutor(max_workers=workers, initializer=setup_worker) as pool:
        for i, record in enumerate(pool.map(fn, jobs, chunksize=1), start=1):
            yield record
            now = time.monotonic()
            if i in (1, len(jobs)) or now - checkpoint >= interval:
                print(f"{i}/{len(jobs)}  {now - started:.1f}s elapsed", flush=True)
                checkpoint = now
