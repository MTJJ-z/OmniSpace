"""Replay a common set of manual and coincident observations on two trees.

Run in each omnispace-v1 directory using python3 - < /path/to/bedroom_matrix.py
All times and data here belong to the virtual fixture. Nothing contacts HA.
"""

import hashlib
import json
from collections import Counter
from copy import deepcopy
from itertools import product
from pathlib import Path

from omni import bedroom, simulation

TTL = 120


def start(**changes):
    cfg = bedroom.Scenario(**({"permission": "auto", "response": "manual", "minutes": 5} | changes))
    s = simulation.new_state(cfg)
    simulation.act(s, "start")
    assert s["task"]["phase"] == "tracking"
    return s


def inject(s, action, **payload):
    simulation.act(s, action, dict(task=s["task"]["id"], **payload))


def compare(group, label, s, expected, *, gateway=None, notice=None):
    t = s["task"]
    want = {"phase": expected, "commands": 1, "sends": 1}
    actual = {
        "phase": t["phase"],
        "commands": len(s["lock"]["sent"]),
        "sends": sum(e["kind"] == "sent" for e in t["events"]),
    }
    if group == "gateway":
        want["receipt"] = gateway
        actual["receipt"] = (t["gateway"] or {}).get("result")
    if notice is not None:
        want.update(local_notices=notice, delivered=False)
        actual.update(
            local_notices=sum(e["kind"] == "notice" for e in t["events"]),
            delivered=bool((t["notice"] or {}).get("delivered")),
        )
    return {"group": group, "id": label, "expected": want, "actual": actual, "ok": actual == want}


def joined():
    # The first report is one second after dispatch. The second report is
    # injected at the exact requested age, including the final allowed second.
    for order, gap in product(
        ("device", "meter"), (1, 2, 30, 59, 60, 119, 120, 121, 122, 240, 298, 299)
    ):
        s = start()
        first = ("report", {}) if order == "device" else ("meter", {"value": 26})
        last = ("meter", {"value": 26}) if order == "device" else ("report", {})
        inject(s, first[0], **first[1])
        if gap > 1:
            simulation.advance(s, gap - 1)
        inject(s, last[0], **last[1])
        expected = "done" if gap <= TTL else "timeout" if gap == 299 else "tracking"
        needed = int(gap == 299 and order == "meter")
        yield compare("age", f"{order}-first/{gap}", s, expected, notice=needed)
    for deadline in (60, 120, 180, 300):
        for order in ("meter", "device"):
            s = start(minutes=deadline // 60)
            simulation.advance(s, deadline - 2)
            for kind in ("report", "meter") if order == "device" else ("meter", "report"):
                inject(s, kind, **({"value": 26} if kind == "meter" else {}))
            yield compare("deadline", f"{order}-first/{deadline}", s, "done", notice=0)


def crossing():
    for initial, threshold in product((5, 18, 22, 24), (25, 26)):
        base = start(response="normal", temperature=initial, lower=threshold, minutes=20)
        reference = deepcopy(base)
        simulation.advance(reference, 1200)
        end = reference["task"]
        assert end["phase"] == "done"
        warm = end["ended_at"] - base["now"]
        for offset in (-1, 0, 1):
            prepared = deepcopy(base)
            simulation.advance(prepared, warm + offset - 1)
            for name in ("enter", "lost", "leave", "cold", "equal", "different"):
                s = deepcopy(prepared)
                expected = "done"
                if offset == 1:
                    # A completed task must stay closed. A new observation
                    # would otherwise amend the historical decision.
                    try:
                        inject(s, "meter", value=22)
                    except ValueError:
                        pass
                    else:
                        raise AssertionError("a completed episode accepted a new observation")
                    assert s == prepared
                    yield compare("closed", f"{initial}/{threshold}", s, expected)
                    break
                vals = {"cold": 22, "equal": end["ambient"]["value"], "different": 27}
                if name in vals:
                    inject(s, "meter", value=vals[name])
                    if (offset == 0 and name != "equal") or (offset == -1 and name == "cold"):
                        expected = "tracking"
                else:
                    inject(s, name)
                    if name != "leave":
                        expected = "blocked"
                    elif offset < 0:
                        expected = "tracking"
                yield compare("coincident", f"{initial}/{threshold}/{offset}/{name}", s, expected)


def packet(s, channel, when, change):
    cmd = s["task"]["command"]
    data = dict(
        kind=channel,
        action_id=cmd["action_id"],
        home=cmd["plan"]["home"],
        node=cmd["plan"]["node"],
        observed_at=bedroom.START + when,
        version=cmd["plan"]["version"],
    )
    if channel == "gateway":
        result = "output_level_only" if change == "level" else "transmitted_only"
        return data | dict(source="virtual_gateway", result=result)
    mode = change if change in ("cool", "off") else "heat"
    return data | dict(
        source="climate_report",
        registry=cmd["plan"]["registry"],
        mode=mode,
        setpoint=24 if change == "target" else 26,
    )


def delivered():
    for channel in ("device", "gateway"):
        changes = ("same", "target", "cool", "off") if channel == "device" else ("same", "level")
        for change, observed, delay in product(changes, (3, 4, 5), (0, 1, 117, 118, 119, 120, 121)):
            s = start()
            simulation.advance(s, 4)
            if not simulation.receive(s, packet(s, channel, 4, "same")):
                raise AssertionError("the reference receipt must be accepted before perturbation")
            simulation.advance(s, 1 + delay)
            simulation.receive(s, packet(s, channel, observed, change))
            if s["task"]["phase"] == "tracking":
                inject(s, "meter", value=26)
            # Unknown older samples, or inconsistent claims at the same
            # physical time, invalidate only that channel. Known duplicate
            # copies and packets outside the lifetime cannot replace it.
            live = 5 + delay - observed <= TTL
            contested = live and (observed < 4 or (observed == 4 and change != "same"))
            forward = live and observed > 4
            label = f"{change}/sample{observed}/delay{delay}"
            if channel == "gateway":
                gateway = None if contested else "transmitted_only"
                yield compare(channel, label, s, "tracking", gateway=gateway)
            else:
                if forward and change != "same":
                    expected = "takeover" if change == "off" else "mismatch"
                else:
                    age = 6 + delay - (observed if forward else 4)
                    expected = "tracking" if contested or age > TTL else "done"
                yield compare(channel, label, s, expected)


def run():
    files = ("simulation", "bedroom", "world", "command_feedback", "response_probe", "executor")
    source = Path(simulation.__file__).parent
    sha = {
        n: hashlib.sha256((source / f"{n}.py").read_bytes()).hexdigest()
        for n in files
        if (source / f"{n}.py").is_file()
    }
    cases = [*joined(), *crossing(), *delivered()]
    assert len({(r["group"], r["id"]) for r in cases}) == len(cases)
    return dict(
        virtual_only=True,
        hashes=sha,
        cases=cases,
        summary=dict(
            total=len(cases),
            failures=Counter(r["group"] for r in cases if not r["ok"]),
            groups=Counter(r["group"] for r in cases),
            false_completions=sum(
                r["expected"]["phase"] != "done" and r["actual"]["phase"] == "done" for r in cases
            ),
            missed_completions=sum(
                r["expected"]["phase"] == "done" and r["actual"]["phase"] != "done" for r in cases
            ),
            repeated=sum(r["actual"]["sends"] > 1 or r["actual"]["commands"] > 1 for r in cases),
        ),
    )


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, sort_keys=True, indent=2))
