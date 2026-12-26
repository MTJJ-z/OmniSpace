"""Select audit-only, cross-checked excerpts of household timing and remote use."""

import argparse

import numpy as np
import pyarrow.parquet as pq
from homelearn.runtime import digest, read, save, signature

from . import RUNS, integrated, reconsider
from .adjustments import TARGET, changes, messages
from .building import ACTOR, SET
from .evenings import revise
from .housework import RICE
from .layout import DAY, EAT, rises
from .report import EVIDENCE
from .run import files
from .scenes import excerpt
from .variant import BASE, LOCK, cohort, inputs, inspect, paths
from .variation import choices

CONTROL = (
    TARGET,
    "bedroom.ac.mode",
    "bedroom.air.temp",
    "bedroom.ac.watts",
    "bedroom.presence.motion",
    "bedroom.bed.occupied",
)
CASES = {
    "handoff": (62, 12, 0, CONTROL),
    "missed_stop": (92, 12, 0, CONTROL),
    "late_rice": (
        37,
        28,
        0,
        (
            RICE,
            "kitchen.hob.watts",
            "living.tv.watts",
            "kitchen.light.on",
            "living.presence.motion",
            "home.meter.net",
        ),
    ),
}
OUTPUT = RUNS / "diagnostics" / "actions.json"


def candidates(name, b, who, p):
    d = b.loads
    n = d.life.n
    before, after = CASES[name][:2]
    if name == "late_rice":
        meal = rises((d.life.task[: d.life.members] == EAT).any(axis=0))
        for t in meal:
            if t % DAY < 990 or not before < t < n - after or not (d[RICE][t : t + 7] > 50).all():
                continue
            last = p[p["received_s"] < (t + 1) * 60][-1:]
            if len(last) and last["value"][0] > 50 and (d[RICE][t : t + after + 1] <= 50).any():
                yield int(t)
        return
    start = np.flatnonzero(b.op(ACTOR))
    target = b.op(SET)
    if name == "handoff":
        for t in np.flatnonzero(who):
            a = start[start.searchsorted(t) - 1]
            if not before < t < n - after or t - a > before - 3 or b.op(ACTOR)[a] == who[t]:
                continue
            if np.any(who[a:t]) or not target[t + 1]:
                continue
            sent = (p["received_s"] >= 60 * t) & (p["received_s"] < 60 * (t + 2))
            if (p["value"][sent] == target[t]).any():
                yield int(t)
        return
    for j in changes(p["value"]):
        a, t = p["received_s"][j - 1 : j + 1].astype(int) // 60
        if not before < t < n - after or t - a > before - 2 or target[t] != p["value"][j]:
            continue
        # Only two successive settings reach the gateway. There must be an actual, unseen off interval.
        off = target[a:t] == 0
        if (
            off.sum() >= 9
            and not off[0]
            and not who[a : t + 1].any()
            and (b.op(ACTOR)[a + 1 : t + 1] > 0).sum() == 1
        ):
            yield int(t)


def extract():
    tag = inputs()
    signature_tag = signature(tag)
    marker = read(BASE / "private/study/complete.json")
    proof = read(EVIDENCE / "variation.json")["summary"]
    if (
        tag != read(LOCK)
        or marker["stamp"] != signature_tag
        or signature(marker["homes"]) != proof["cohort"]
    ):
        raise ValueError("unreported cohort")
    found = {}
    for c in cohort("study"):
        if len(found) == len(CASES):
            break
        path, public = paths(c)
        if digest(path) != marker["homes"][c.key]:
            raise ValueError("record changed")
        record = inspect(c, signature_tag, True)
        last = record["arms"]["remote"]
        inventory = {x["name"]: i for i, x in enumerate(read(public / "channels.json"))}
        wanted = [
            k
            for k, s in CASES.items()
            if k not in found
            and s[3][0] in inventory
            and (k != "handoff" or last["events"]["another"] > 0)
            and (
                k != "missed_stop"
                or last["visibility"][-1]["reported"] > last["visibility"][-1]["linked"]
            )
        ]
        if not wanted:
            continue
        (_, d), plans = integrated.worlds(c)
        alt, _ = revise(d, plans)
        b, who = reconsider.solve(alt, choices(alt.life))
        packets = pq.read_table(public / "packets.parquet", use_threads=False).to_pandas()
        for name in wanted:
            first = CASES[name][3][0]
            stream = packets[packets.channel == inventory[first]].to_records(index=False)
            if first == TARGET and not np.array_equal(stream, messages(b)):
                raise ValueError("remote channel replay")
            t = next(candidates(name, b, who, stream), None)
            if t is None:
                continue
            item = excerpt(name, t, b, inventory, packets, specs=CASES)
            if first == TARGET:
                events = []
                for at in range(item["first"], item["last"] + 1):
                    operator = b.op(ACTOR)[at] or who[at]
                    if operator:
                        events.append(
                            dict(
                                at=at,
                                member=int(operator),
                                start=bool(b.op(ACTOR)[at]),
                                value=int(b.op(SET)[at]),
                            )
                        )
                item["actions"] = events
            found[name] = item
            print(c.key, name, t, item.get("actions"), flush=True)
        del d, alt, b, packets
    if set(found) != set(CASES):
        raise ValueError("not all excerpts found")
    rows = [found[k] for k in CASES]
    save(OUTPUT, rows)
    save(
        EVIDENCE / "actions.json",
        dict(
            sources=files(("actions", "scenes")),
            batch=proof["cohort"],
            base=read(EVIDENCE / "excerpts.json")["checksum"],
            extra=signature(rows),
            anchors={k: dict(home=v["home"], minute=v["anchor"]) for k, v in found.items()},
        ),
    )
    verify()


def verify():
    receipt = read(EVIDENCE / "actions.json")
    if (
        receipt["sources"] != files(("actions", "scenes"))
        or receipt["base"] != read(EVIDENCE / "excerpts.json")["checksum"]
        or receipt["batch"] != read(EVIDENCE / "variation.json")["summary"]["cohort"]
        or set(receipt["anchors"]) != set(CASES)
    ):
        raise ValueError("wrong excerpt sources")
    if OUTPUT.exists():
        extra = read(OUTPUT)
        if signature(extra) != receipt["extra"] or [s["key"] for s in extra] != list(CASES):
            raise ValueError("wrong control examples")
        for scene in extra:
            anchor = receipt["anchors"][scene["key"]]
            if anchor != {"home": scene["home"], "minute": scene["anchor"]}:
                raise ValueError("wrong anchor")
    print("verified control examples", receipt["extra"])


if __name__ == "__main__":
    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("action", choices=("extract", "verify"))
    (extract if command.parse_args().action == "extract" else verify)()
