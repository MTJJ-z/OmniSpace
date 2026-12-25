from dataclasses import replace

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from homelearn.contracts import Mode
from homelearn.runtime import read
from homelearn.service.types import MASKED, UNKNOWN, Choice, Fact, Observation, Rule, Signal

from proposal import EVIDENCE
from proposal.closed import Adaptive, approval, worthwhile
from proposal.diagnostics import event, interventions, same_five
from proposal.evaluate import one, reset
from proposal.freeze import check
from proposal.learner import Context, Plan, ShortRule, Tracker
from proposal.metrics import budget, summary, tables
from proposal.panel import parse, read_home
from proposal.policy import METHODS, assess, choose, legacy, steps
from proposal.scoring import future

MODEL = read(EVIDENCE / "model.json")


def raw(i, **change):
    row = dict(
        day=i,
        tick=i * 144 + 110,
        indoor=29.0,
        start_ready=i * 144 + 117,
        start=1.0,
        mode=0.0,
        setpoint=25.0,
    )
    return row | change


def constant(n):
    return [event(i, 25) for i in range(n)]


def test_freeze():
    assert len(check()) == 64


@pytest.mark.parametrize(
    "status", ["lost_log", "ambiguous_state", "multiple_commands", "intervened", "prior_uncertain"]
)
def test_missing_never_counts_as_quiet(status):
    assert parse(raw(0, label_status=status), 0).result == UNKNOWN
    assert not parse(raw(0, start_ready=-1), 0).result.natural


def test_label_validation():
    assert parse(raw(0, mode=1), 0).result.chosen.mode == Mode.HEAT
    for r in (raw(0, mode=2), raw(0, tick=97), raw(0, start_ready=180), raw(0, start=0), raw(1)):
        with pytest.raises(ValueError):
            parse(r, 0)
    e = parse(raw(0, setpoint=None), 0)
    assert e.started and e.mode == Mode.COOL and e.result == UNKNOWN
    assert parse(raw(0, mode=None, setpoint=None, start=0), 0).result.kind == Signal.QUIET


def test_first_day_training_not_validation():
    tracker = Tracker(ShortRule())
    a = event(0, 25)
    assert tracker.close(0, a.cue, a.result) is None
    assert tracker.trial.born == 0
    with pytest.raises(ValueError):
        tracker.close(0, a.cue, a.result)
    with pytest.raises(ValueError):
        tracker.trial.record(Fact(a.cue, a.result), [], 1, 1)
    skip = event(1, 25)
    tracker.close(1, skip.cue, MASKED)
    tracker.close(2, event(2, 25).cue, UNKNOWN)
    quiet = event(3, None)
    p = tracker.close(3, quiet.cue, quiet.result)
    assert (p.n, p.wins, p.counter) == (1, 0, 1)
    assert p.beta == pytest.approx(1 / 3)
    assert not assess("logit", p, MODEL)


def test_early_or_never_and_original():
    stable = constant(42)
    asks = choose(stable, "A", MODEL)
    assert asks["logit"].day == 4 and asks["logit"].n == 4
    assert asks["logit"].mass == pytest.approx(1.922, abs=1e-3)
    assert asks["legacy15"].born == 14 and asks["legacy15"].day == 21
    assert asks["etest"].day == 8 and "separate" not in asks
    assert same_five(stable[:5])
    intermittent = [event(i, None if i % 2 else 25) for i in range(42)]
    assert "logit" not in choose(intermittent, "A", MODEL)
    assert not same_five(intermittent[:5])
    assert not legacy(constant(21), "A")
    # A gap between episodes can trigger earlier than a single uninterrupted spell.
    split = [event(0, 25, 33), event(1, 25, 33), event(2, 25, 33, 27)]
    assert choose(split, "A", MODEL)["logit"].day == 2


def test_context_search_and_missing():
    recent = []
    for i in range(9):
        e = event(i, None if i % 3 == 1 else 25)
        recent.append(
            Fact(replace(e.cue, fields={"indoor": 29, "exercise": int(i % 3 != 1)}), e.result)
        )
    plan = ShortRule(True).propose(recent)
    assert plan.condition == Context("exercise", True)
    assert not plan.fires(event(10, 25).cue)
    assert not plan.fires(recent[1].cue)
    assert plan.fires(recent[-1].cue)
    assert not ShortRule(False).propose(recent).condition.name


def test_prefix_invariance_and_shift():
    prefix = constant(5)
    later = prefix + [event(i, None) for i in range(5, 180)]
    offered = choose(prefix, "A", MODEL)["logit"]
    assert offered == choose(later, "A", MODEL)["logit"]
    assert list(steps(later, False))[:4] == list(steps(prefix, False))
    assert future(later, 4, offered.plan)["quiet"] == 6
    assert future(prefix, 4, offered.plan)["n"] == 0
    cases = interventions(MODEL)
    assert not any(r["eligible"] for r in cases if r["case"] == "masked" and r["day"] > 30)
    assert (
        next(r["day"] for r in cases if r["case"] == "drift" and r["day"] > 30 and r["eligible"]) == 56
    )


def test_exact_subscores_and_clock():
    series = [
        event(0, 25),
        event(1, None),
        event(2, 25, 20),
        event(3, 26),
        parse(raw(4, setpoint=None), 4),
        parse(raw(5, mode=1), 5),
        event(6, 27),
    ]
    result = future(series, 0, Plan(Rule(Mode.COOL, 27, 25)))
    assert result == dict(
        n=4, hit=1, first=0, quiet=1, mae=3, exact=1, unknown=1, starts=4, modes=4, correct=3
    )
    rebased = reset(series[2:], 2)
    assert rebased[0].cue.tick == 110 and rebased[0].day == 0
    assert series[2].cue.tick == 398


def test_quota_never_uses_future():
    data = pd.DataFrame(
        dict(
            home=list("BCDEA"),
            day=[2, 2, 4, 5, 2],
            follow_hits=[0, 6, 6, 5, 0],
            follow_triggers=[3, 6, 6, 6, 1],
        )
    )
    frame = budget(data)
    assert list(frame[frame.day.notna()].home) == ["A", "B"]
    assert frame.follow_triggers.sum() == 4


def test_external_port_and_unscored(tmp_path):
    for home, truth in (("H0001", 100), ("H0002", -100)):
        out = tmp_path / f"{home}.parquet"
        rows = [raw(i, latent=truth, duration=i) for i in range(180)]
        pq.write_table(pa.Table.from_pylist(rows), out)
    assert read_home(tmp_path / "H0001.parquet") == read_home(tmp_path / "H0002.parquet")
    groups = [
        one(path, model=MODEL, window=120, offsets=[0])[0]
        for path in sorted(tmp_path.glob("*.parquet"))
    ]
    table = pd.DataFrame([row for group in groups for row in group])
    result = tables(table, 120)
    assert len(result["summary"]) == 2 * len(METHODS)
    original = next(row for row in result["summary"] if row["method"] == "legacy15")
    assert (
        original["n"] == 12 and original["rate"] == 1 and original["coverage"] == pytest.approx(1 / 3)
    )
    empty, _ = summary(table[table.method == "separate"], 120)
    assert empty["offers"] == 0 and empty["wait"] == 121


def begin_service(method, choice):
    service = Adaptive("X", method, MODEL)
    for e in constant(5):
        assert not service.begin(e.day, e.cue).action.on
        ask = service.observe(e.result)
        assert bool(ask) == (e.day == 4)
        service.review(choice if ask else None)
    return service


def test_explicit_consent_and_masking():
    with pytest.raises(ValueError):
        begin_service("logit", None)
    rejected = begin_service("logit", Choice.DECLINE)
    assert not rejected.begin(5, event(5, 25).cue).action.on
    accepted = begin_service("logit", Choice.ACCEPT)
    assert accepted.begin(5, event(5, 25).cue).action.on
    with pytest.raises(ValueError):
        accepted.observe(event(5, 25).result)
    accepted.observe(MASKED)
    accepted.review(None)
    assert accepted.tracker.history == []
    assert accepted.accepted == 1
    assert worthwhile(0.87, approval(0, 0)) and not worthwhile(0.87, approval(0, 1))


def test_pause_after_repeated_visible_corrections():
    service = begin_service("pause", Choice.ACCEPT)
    for i, signal in enumerate(
        [Observation(Signal.QUICK_STOP), MASKED, Observation(Signal.QUICK_STOP)], 5
    ):
        assert service.begin(i, event(i, 25).cue).action.on
        assert service.observe(signal) is None
        service.review(None)
    assert service.pauses == 1 and service.active is None
    assert not service.begin(8, event(8, 25).cue).action.on
