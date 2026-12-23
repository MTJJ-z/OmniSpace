"""Inspect a generated H-07 fixture through four separate read-only purpose views."""

from __future__ import annotations

import tempfile
from functools import lru_cache
from pathlib import Path

from . import h07, predict
from .replay import Replay
from .series import OFFSETS, frame, observation, sequence

CUTS = (0, 300, 600, 720, h07.REPLY, h07.REPLY + 60)


def features(state, id, cut):
    frames = []
    for offset in OFFSETS:
        try:
            snap = state.before(id, cut, -offset)
        except ValueError:
            if offset == 0:
                raise
            frames.append(frame({}))
            continue
        data, age, invalid = observation(snap)
        relative = snap.at - h07.START
        # The reliable end time and member are assumptions of this synthetic fixture.
        data.update(
            member_known=True,
            late=21 + relative / 3600,
            weekend=False,
            end_age=(relative + 300) / 60 if relative >= -300 else None,
            elapsed_play=relative / 60 if data.get("playing") else None,
        )
        frames.append(frame(data, age, invalid))
    return sequence([], frames)


def inspect(case, index):
    if case not in h07.CASES or type(index) is not int or index not in range(len(CUTS)):
        raise ValueError("未知回放位置")
    return _inspect(case, CUTS[index])


@lru_cache(maxsize=64)
def _inspect(case, offset):
    # Cache only deterministic, public simulations. Never share a browser's session data.
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "synthetic.db"
        scope = h07.build(path, case)
        at = h07.START + offset

        def read(purpose):
            return Replay(path, scope.id, purpose, lambda: at)

        with (
            read("replay") as facts,
            read("state") as states,
            read("goal") as goals,
            read("policy") as policies,
        ):
            decisions = []
            for event in facts.episodes(at):
                id = event["id"]
                x = features(states, id, at)
                projection = predict.infer(x, allowed=("quiet", "remind"))
                labels = {}
                for horizon in (720,) if id == "D1" else (300, 420):
                    row = states.sample(id, at, obj=h07.HEATER, feature="heating", horizon=horizon)
                    labels[str(horizon)] = row["label"]
                masked = states.sample(id, at, obj=h07.HEATER, feature="heating", typical=True)
                goal = goals.sample(id, at)
                policy = policies.sample(id, at)
                decisions.append(
                    {
                        **event,
                        "labels": labels,
                        "projection": projection,
                        "reply_to": goal["reply_to"],
                        "credit_at": policy["available"],
                        "masked_sources": sorted({s["entity"] for s in masked["inputs"]}),
                    }
                )
            now = facts.live(at)
            return {
                "case": case,
                "start": h07.START,
                "now": at,
                "decisions": decisions,
                "heat": now.fact(h07.HEATER, "heating").value,
                "version": now.graph.version,
                "gaps": now.gaps,
                "cuts": [h07.START + t for t in CUTS],
                "choices": h07.CASES,
                "home": scope.home,
                "origin": scope.origin,
                "writes": 0,
                "sent": 0,
            }
