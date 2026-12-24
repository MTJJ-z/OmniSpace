"""Time-limited views of one archived trial. No live service or device imports."""

import hashlib
import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "data"
DATA = ROOT / "feedback.json"
PAIRS = ROOT / "feedback-contrast.json"
DIGEST = "02dbfa9270eb73e7c4ad5c87812ec94cd033dbf5a15fd9748492dc29654bf9a6"
CONTRAST = "ca17a9cace4dfe4e811dd4789d02dc1f519ff7bec26607b6d3897c772671a506"


def _checked(file, expected):
    try:
        raw = file.read_bytes()
    except OSError as exc:
        raise ValueError("找不到回报实验记录") from exc
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("回报实验记录与版本不符")
    return json.loads(raw)


@lru_cache(maxsize=1)
def _load():
    report = _checked(DATA, DIGEST)
    rows = report["cases"]
    meta = {k: report[k] for k in ("core", "python", "role", "seconds", "sources", "origin", "scope")}
    # Experiment names are available to the picker. Neither the task-name
    # assignment nor the number of observations is part of the start view.
    choices = sorted((r["name"], r["condition"], r["channel"]) for r in rows)
    index = {k: r for r in rows for k in (r["name"], r["task"]["id"])}
    return dict(meta, sha256=DIGEST, contrast=CONTRAST, choices=choices), index


def overview():
    try:
        meta, _ = _load()
    except ValueError:
        return {"available": False}
    return dict(available=True, **deepcopy(meta))


def _compare(index):
    # Separate runs. The matched long run supplies the expected outcome
    # after its own observation window, never inputs to an earlier step.
    pair = _checked(PAIRS, CONTRAST)
    before, after = pair["original"], pair["revised"]
    rows = []
    for a, b in zip(before["rows"], after["rows"], strict=True):
        trial = index[a["case"]]
        rows.append(
            dict(
                name=trial["name"],
                condition=trial["condition"],
                channel=trial["channel"],
                before=a,
                after=b,
                reference=trial["result"],
            )
        )
    return dict(
        mode="compare",
        baseline=pair["baseline"],
        driver=pair["driver"],
        core=before["core"],
        python=before["python"],
        sha256=CONTRAST,
        rows=rows,
        sources=[before["sources"], after["sources"]],
    )


def inspect(name, step):
    _, index = _load()
    if name == "compare" and type(step) is int and step == 0:
        return _compare(index)
    if (
        not isinstance(name, str)
        or name not in index
        or type(step) is not int
        or not 0 <= step <= len(index[name]["events"]) + 1
    ):
        raise ValueError("回报记录位置无效")
    row = index[name]
    terminal = step == len(row["events"]) + 1
    events = row["events"][:step]
    at = row["ended"] if terminal else events[-1]["at"] if step else row["started"]
    kind = "end" if terminal else events[-1]["kind"] if step else "decision"
    cut = {
        k: row[k] for k in ("task", "trigger", "read_at", "started", "grant", "snapshot", "decision")
    }
    cut.update(step=step, kind=kind, at=at, events=events)
    for group in ("reviews", "controls", "commands", "notices"):
        stamp = "received" if group == "commands" else "at"
        cut[group] = [x for x in row[group] if step > 0 and x[stamp] <= at]
    if cut["commands"]:
        cut["deadline"] = row["deadline"]
    if terminal:
        for k in (
            "name",
            "condition",
            "channel",
            "result",
            "ended",
            "closure",
            "reader",
            "cross_task",
            "health_reads",
        ):
            if k in row:
                cut[k] = row[k]
    return deepcopy(cut)
