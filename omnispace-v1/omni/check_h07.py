"""Build and read H-07 in disposable SQLite files. Output contains no writable database path."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from .h07 import CASES, HEATER, REPLY, START, build
from .replay import Replay


def audit(path, case):
    scope = build(path, case)

    def now():
        return START + REPLY + 60

    def reader(use):
        return Replay(path, scope.id, use, now)

    with reader("replay") as r, reader("state") as s, reader("goal") as g, reader("policy") as p:

        def result(id, horizon):
            return s.sample(id, now(), obj=HEATER, feature="heating", horizon=horizon)

        d1, d2 = r.episodes(now())
        masked = s.sample("D2", now(), obj=HEATER, feature="heating", typical=True)
        return {
            "case": case,
            "simulation": True,
            "deliveries_to_people": 0,
            "d1": {k: d1[k] for k in ("choice", "branch", "reward", "mark", "version")},
            "d2": {k: d2[k] for k in ("choice", "branch", "reward", "attempt", "mark", "version")},
            "before_reply": r.decision("D2", START + 720)["reward"],
            "natural_window": result("D1", 720)["label"],
            "five_minutes": result("D2", 300)["label"],
            "seven_minutes": result("D2", 420)["label"],
            "goal": g.sample("D2", now())["goal"],
            "policy": p.sample("D2", now())["reward"],
            "typical_inputs": sorted(set(r["entity"] for r in masked["inputs"])),
            "evidence": [d1, d2] if case == "helpful" else [],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=(*CASES, "all"), default="all")
    opts = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        cases = CASES if opts.case == "all" else (opts.case,)
        rows = [audit(Path(folder) / (case + ".db"), case) for case in cases]
        print(json.dumps(rows, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
