"""Two-hour forecast stress test. Offline, synthetic, no messaging or controls."""

from __future__ import annotations

import argparse
from pathlib import Path

from threadpoolctl import threadpool_limits

from . import domains, locked, run


def execute(action, root, pilot=False):
    if not __debug__:
        raise RuntimeError("请以启用断言的 Python 执行")
    with threadpool_limits(1):
        if action == "prepare":
            domains.prepare(root, pilot)
            return
        if action in ("dev", "all"):
            run.dev(root, pilot)
        if action in ("lock", "all"):
            locked.lock(root, pilot)
        if action in ("evaluate", "all"):
            selected = locked.open_once(root, pilot)
            result = run.assess(root, domains.designs(pilot), selected)
            locked.freeze_file(root / "results.json", result)
            locked.freeze_file(root / "completed.json", locked.completion(root, pilot))
        if action in ("verify", "evaluate", "all"):
            locked.verify(root, pilot)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "dev", "lock", "evaluate", "verify", "all"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    execute(args.action, args.root, args.pilot)
