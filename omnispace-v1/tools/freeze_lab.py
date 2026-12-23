"""Validate isolated HA logs and reduce them to the fields used in the read-only exhibit."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

from omni import lab

from .ha_capture import CHANNELS, HUM, MIST, POWER


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def time(value):
    return datetime.fromisoformat(value).timestamp()


def reduce_table(source):
    report = source["relation"]
    sha = report["sha256"]
    assert report["final_sha256"] == sha
    rows = []
    starts = []
    commands = []
    for run in report["runs"]:
        if run["pid"] not in starts:
            starts.append(run["pid"])
        nodes = run["query"]["nodes"]
        event = run["trace"]["trace"]["trigger/0"][0]["changed_variables"]["trigger"]["event"]["data"]
        match = run["match"]
        before, after = event["previous_c"], event["current_c"]
        assert before <= 26 < after and after == event["observation"]["value"]
        table = nodes["furniture:living-table"]
        assert table["ha"] is None
        lights = []
        for node in nodes.values():
            if node.get("on_item_id") == table["id"] and node.get("placement_valid"):
                for entity in node["ha"]["entity_ids"]:
                    if entity.startswith("light."):
                        lights.append({"id": entity, "xz": node["position"][::2]})
        row = dict(
            boot=starts.index(run["pid"]) + 1,
            reason=match["reason"],
            area=nodes["room:living"]["ha"].get("area_id"),
            table=dict(
                id=table["id"], xz=table["position"][::2], yaw=table["yaw"], size=table["size"][::2]
            ),
            lights=sorted(lights, key=lambda x: x["id"]),
            source=event["observation"]["entity_id"],
            before=before,
            after=after,
            trigger_at=event["observation"]["last_updated"],
        )
        commands.extend(run["commands"])
        if row["reason"] == "unique":
            [cmd] = run["commands"]
            [entry] = lights
            initial, final = run["before_feedback"], run["feedback"]
            entity = entry["id"]
            assert initial["entity_id"] == final["entity_id"] == entity == match["entity_id"]
            assert (cmd["payload"], initial["state"], final["state"]) == ("ON", "off", "on")
            assert time(row["trigger_at"]) <= time(cmd["time"]) <= time(final["last_changed"])
            row["delivery"] = dict(
                entity=entity,
                payload=cmd["payload"],
                sent_at=cmd["time"],
                previous=initial["state"],
                feedback=final["state"],
                reported_at=final["last_changed"],
            )
        else:
            assert not run["commands"] and "feedback" not in run
        rows.append(row)
    assert [r["reason"] for r in rows] == [
        "unique",
        "unique",
        "no_light",
        "ambiguous",
        "unavailable",
        "unbound_room",
        "unique",
        "unique",
    ]
    assert list(map(lambda row: len(row["lights"]), rows)) == [1, 1, 0, 2, 1, 0, 1, 1]
    assert (
        rows[0]["source"] != rows[1]["source"]
        and rows[0]["delivery"]["entity"] != rows[1]["delivery"]["entity"]
    )
    assert rows[0]["table"] != rows[1]["table"] and rows[5]["area"] is None
    assert len(starts) == 2 and rows[-2]["boot"] < rows[-1]["boot"]
    assert report["commands"] == commands and len(commands) == 4
    rejected = [report[key]["result"]["reason"] for key in ("switch", "foreign", "missing")]
    assert rejected == ["stale_observation", "wrong_area", "missing_temperature"]
    return dict(
        rows=rows,
        boots=len(starts),
        commands=len(commands),
        rejected=rejected,
        sha256=sha,
        final_sha256=report["final_sha256"],
    )


def reduce_air(source, capture):
    first, restart = source["first"], source["restart"]
    assert first["pid"] != restart["pid"]
    assert all(first[key] == restart[key] for key in ("ids", "positions", "model"))
    assert restart["browser_commands"] == []
    sha = source["sha256"]["examples/first_room/air.yaml"]
    assert sha == capture["rule_sha256"]
    closed = source["closed"]
    commands = [c["payload"] for c in closed["commands"]]
    feedback = [c["payload"] for c in closed["feedback"]]
    assert commands == ["ON", "OFF"] and feedback == ["OFF", "ON", "OFF"]
    assert closed["samples"][0]["state"][0] == 48 and closed["samples"][-1]["state"][:2] == [57, "off"]
    return dict(
        sha256=sha,
        identity_retained=True,
        restart_commands=len(restart["browser_commands"]),
        closed_commands=commands,
        closed_feedback=feedback,
        browser_seconds_per_minute=first["seconds_per_minute"],
    )


def verify_capture(data):
    assert data["collector_role"] == "system-read-only" and not data["collector_writes"]
    assert data["subscriptions"] == "subscribe_entities" and data["origin"] == "isolated_ha"
    assert set(data["purposes"]) == {"state", "replay"} and set(data["channels"]) == set(CHANNELS)
    items = {b["entity"]: b for b in data["bindings"]}
    assert set(items) == set(CHANNELS)
    assert items[POWER]["node"] == items[MIST]["node"] != items[HUM]["node"]
    assert set(data["scenarios"]) == set(lab.SCENARIOS)
    for name, record in data["scenarios"].items():
        cuts, events, commands = record["cuts"], record["events"], record["commands"]
        assert len(events) == record["duplicates_discarded"] == cuts[-1]["count"]
        assert len({e["event"] for e in events}) == len(events)
        for e in events:
            assert e["entity"] in CHANNELS
            assert e["observed"] is None or e["observed"] <= e["occurred"]
            assert e["occurred"] <= e["received"] <= e["available"]
        assert all(
            b["mark"] > a["mark"] and b["count"] >= a["count"] and b["frozen"] >= a["frozen"]
            for a, b in zip(cuts, cuts[1:], strict=False)
        )
        assert cuts[0]["count"] == len(CHANNELS)
        assert all(e["baseline"] for e in events[: cuts[0]["count"]])
        for cut in cuts:
            assert set(cut["readings"]) == set(CHANNELS)
            prefix = events[: cut["count"]]
            assert all(e["available"] <= cut["frozen"] for e in prefix)
            assert all(e["available"] >= cut["frozen"] for e in events[cut["count"] :])
            for entity, item in cut["readings"].items():
                if item["event"] is not None:
                    assert any(e["event"] == item["event"] and e["entity"] == entity for e in prefix)
        expected = {"offline": [], "missing": [], "silent": ["ON"]}.get(name, ["ON", "OFF"])
        assert [c["value"] for c in commands] == expected
        assert all(cuts[0]["frozen"] < cmd["time"] <= record["end"] for cmd in commands)
        if name == "silent":
            assert cuts[-1]["frozen"] - commands[0]["time"] >= 7
        if name == "delay":
            assert (
                next(e["observed"] for e in events if e["entity"] == MIST and e["state"] == "on")
                - commands[0]["time"]
                >= 5
            )


def build(relation, air, capture):
    if not __debug__:
        raise RuntimeError("封装实验需要 Python 断言")
    logs = {
        k: path.read_bytes() for k, path in dict(relation=relation, air=air, capture=capture).items()
    }
    src, humid, rec = [json.loads(content) for content in logs.values()]
    verify_capture(rec)
    assert src["environment"]["core"] == humid["core"] == rec["core"]
    return dict(
        core=rec["core"],
        sources={k: digest(v) for k, v in logs.items()},
        table=reduce_table(src),
        air=reduce_air(humid, rec),
        capture=rec,
    )


def main():
    p = argparse.ArgumentParser()
    for key in ("relation", "air", "capture"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--out", type=Path, default=Path("runs/lab.json"))
    args = p.parse_args()
    value = build(args.relation, args.air, args.capture)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    print(args.out, digest(args.out.read_bytes()))


if __name__ == "__main__":
    main()
