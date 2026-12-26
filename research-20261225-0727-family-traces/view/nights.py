"""Build an offline, audit-only view of the compact evening evidence, even on a clean checkout."""

import csv
import json
from pathlib import Path

from familytrace import ROOT, RUNS, calendarcheck, read, thermoreport
from familytrace.report import EVIDENCE


def table(name):
    with (EVIDENCE / (name + ".csv")).open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def data():
    calendarcheck.verify()
    thermoreport.verify()
    samples = {}
    for row in table("temperature_examples"):
        if row["rule"] != "indoor_outdoor":
            continue
        if row["mode"] != "1":
            raise ValueError("the example is no longer cooling")
        sample = samples.setdefault(
            row["home"],
            dict(
                home=row["home"],
                valid=row["confirmed"] == "True",
                inside=float(row["true_indoor_range"]),
                outside=float(row["true_outdoor_range"]),
                nights=[],
            ),
        )
        hour, minute, second = map(int, row["clock"].split(":"))
        sample["nights"].append(
            dict(
                day=int(row["day"]),
                clock=row["clock"],
                seconds=hour * 3600 + minute * 60 + second,
                target=int(row["setting"]),
                actor=int(row["person"]),
                indoor=float(row["indoor"]),
                outdoor=float(row["outdoor"]),
            )
        )
    if sorted(x["valid"] for x in samples.values()) != [False, True]:
        raise ValueError("expected one example on each side of the temperature rule")
    for x in samples.values():
        rows = x["nights"]
        if len(rows) != 5 or any(b["day"] != a["day"] + 1 for a, b in zip(rows, rows[1:], strict=False)):
            raise ValueError("non-consecutive evenings")
    return dict(
        samples=sorted(samples.values(), key=lambda x: not x["valid"]),
        cohort={x["rule"]: x for x in table("temperature_context")},
        calendar=table("calendar"),
        draws=read(EVIDENCE / "calendar.json")["source"]["trials"],
    )


def build():
    directory = Path(__file__).resolve().parent
    template = (directory / "nights.html").read_text(encoding="utf8")
    css = (directory / "nights.css").read_text(encoding="utf8")
    script = (directory / "nights.js").read_text(encoding="utf8")
    payload = json.dumps(data(), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    code = script.replace("null /*evidence*/", payload).replace("</script", "<\\/script")
    return template.replace("/*style*/", css).replace("/*script*/", code)


if __name__ == "__main__":
    target = RUNS / "five-nights.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(build(), encoding="utf8")
    print(target.relative_to(ROOT), target.stat().st_size, "bytes")
