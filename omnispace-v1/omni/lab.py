"""Read-only HA evidence. A selected cursor exposes only committed observations and past commands."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from . import ambient, bed_archive, cyd_archive, feedback_archive, order_archive

SCENARIOS = ("dry", "delay", "silent", "offline", "missing")
DATA = Path(__file__).resolve().parents[1] / "data/lab.json"


@lru_cache(maxsize=1)
def _fixture():
    try:
        return json.loads(DATA.read_bytes())
    except (OSError, ValueError) as exc:
        raise ValueError("找不到隔离实验记录") from exc


def _points(record):
    # Commands were captured by the test broker. They do not enter the state model.
    times = [(cut["frozen"], "cut", i) for i, cut in enumerate(record["cuts"])]
    times.extend((cmd["time"], "command", i) for i, cmd in enumerate(record["commands"]))
    return sorted(times)


def overview():
    source = _fixture()
    data = source["capture"]
    cases = data["scenarios"]
    return dict(
        core=source["core"],
        bed=bed_archive.overview(),
        cyd=cyd_archive.overview(),
        signals=ambient.overview(),
        order=order_archive.overview(),
        feedback=feedback_archive.overview(),
        sources=source["sources"],
        table=source["table"],
        air=source["air"],
        collector={k: v for k, v in data.items() if k != "scenarios"},
        steps={name: len(_points(cases[name])) for name in SCENARIOS},
        totals={
            "events": sum(len(r["events"]) for r in cases.values()),
            "cuts": sum(len(r["cuts"]) for r in cases.values()),
            "discarded": sum(r["duplicates_discarded"] for r in cases.values()),
        },
    )


def inspect(name, step):
    if name not in SCENARIOS or type(step) is not int:
        raise ValueError("未知的隔离场景")
    data = _fixture()["capture"]
    record = data["scenarios"][name]
    points = _points(record)
    if not 0 <= step < len(points):
        raise ValueError("回放位置无效")
    cuts, events, commands = record["cuts"], record["events"], record["commands"]
    start = points[0][0]
    rows = []
    visible = []
    latest = None
    j = 0
    for timestamp, kind, index in points[: step + 1]:
        if kind == "cut":
            latest = cuts[index]
            changed = events[j : latest["count"]]
            j = latest["count"]
            command = None
        else:
            changed = []
            command = commands[index]
            visible.append(command)
        if latest is None:
            raise ValueError("隔离记录缺少基线")
        # Feedback is attributable only after the command in this controlled fixture.
        # A prior switch state never confirms what a later command did.
        reply = None
        if visible:
            expected = visible[-1]["value"].lower()
            reply = next(
                (
                    e
                    for e in reversed(events[:j])
                    if e["entity"] == "switch.air_mist"
                    and e["observed"] is not None
                    and e["observed"] > visible[-1]["time"]
                    and e["state"] == expected
                ),
                None,
            )
        rows.append(
            {
                "at": timestamp,
                "elapsed": timestamp - start,
                "mark": latest["mark"],
                "id": latest["id"],
                "events": changed,
                "command": command,
                "readings": latest["readings"],
                "reply": reply,
            }
        )
    return dict(scenario=name, step=step, start=start, rows=rows, count=j, commands=visible)
