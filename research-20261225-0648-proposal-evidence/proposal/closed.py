"""Isolated simulator evaluation. Only this module can read the sealed synthetic outcomes."""

import argparse
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor
from functools import partial

import pandas as pd
from homelearn.contracts import OFF, Mode
from homelearn.runtime import Cohort, configure, read, save
from homelearn.sandbox.replay import Household, replay
from homelearn.service.engine import Service
from homelearn.service.policy import Builder
from homelearn.service.types import Choice, Offer, Signal

from . import EVIDENCE, RUNS, UPSTREAM
from .learner import ShortRule, Tracker
from .policy import assess

STRATEGIES = ("legacy15", "beta", "logit", "pause", "utility")
LIMIT = 3


def approval(yes, replies):
    return (1 + yes) / (2 + replies)


def worthwhile(p, willing):
    # Illustrative values: one useful trigger +1, one mistake -3, asking costs .2.
    return willing * (p - 3 * (1 - p)) >= 0.2


class Limited(Service):
    def scan(self):
        if self.offers < LIMIT:
            super().scan()


class Adaptive(Service):
    def __init__(self, household, method, model):
        super().__init__(household, Builder())
        self.method, self.model = method, model
        self.tracker = Tracker(ShortRule())
        self.reactions = deque(maxlen=3)
        self.pauses = self.skips = 0

    def scan(self):
        # Candidate state is already advanced by observe(), including during cooldown.
        pass

    def observe(self, signal):
        super().observe(signal)
        if self.decision.action.on:
            self.reactions.append((self.day, signal.kind in (Signal.ADJUST, Signal.QUICK_STOP)))
        point = self.tracker.close(self.day, self.cue, signal)
        if point is None or self.offers >= LIMIT or self.day < self.next_scan:
            return None
        method = "beta" if self.method == "beta" else "logit"
        ask = assess(method, point, self.model)
        if not ask or not ask.plan.rule.differs(self.active.rule if self.active else None):
            return None
        if self.method == "utility" and not worthwhile(ask.score, approval(self.accepted, self.offers)):
            self.skips += 1
            return None
        if self.blocked.get(ask.plan.rule, -1) > self.day:
            return None
        self.pending = Offer(
            self.day,
            ask.plan.rule,
            self.active.number if self.active else None,
            {"precision": ask.score, "predicted": point.n},
        )
        self.offers += 1
        return self.pending

    def review(self, choice):
        asked = self.pending is not None
        before = self.active
        super().review(choice)
        if self.method == "pause" and self.active and not asked and len(self.reactions) == 3:
            if self.day - self.reactions[0][0] <= 20 and sum(flag for _, flag in self.reactions) >= 2:
                self.disable()
                self.pauses += 1
        if self.active != before:
            self.reactions.clear()
        if asked or self.active != before:
            self.tracker = Tracker(ShortRule())


def simulate(house, method, model):
    key = house.profile.home.id
    service = Limited(key, Builder()) if method == "legacy15" else Adaptive(key, method, model)
    days, _ = replay(house, service)
    metrics = Counter({c.value: 0 for c in Choice})
    metrics.update(
        offers=0,
        yes=0,
        actions=0,
        hit=0,
        quiet=0,
        demand=0,
        brier=0.0,
        expected=0.0,
        silent=0,
        silent_miss=0,
        changed_active=0,
        post_actions=0,
        post_hit=0,
        post_off=0,
    )
    first = None
    shifted = house.profile.change
    old = None
    for day, latent in zip(days, house.cases, strict=True):
        i = day["day"]
        if i == shifted and day["version"]:
            old = day["version"]
            metrics["changed_active"] += 1
        wish = latent.wish
        metrics["demand"] += int(wish.on)
        if day["action"] != OFF.mode.value:
            if day["origin"] in (Signal.MANUAL, Signal.QUIET):
                raise AssertionError("leaked natural evidence")
            hit = wish.mode == Mode(day["action"]) and abs(wish.target - day["target"]) <= 1
            metrics["actions"] += 1
            metrics["hit"] += int(hit)
            metrics["quiet"] += int(not wish.on)
            if day["origin"] == Signal.MASKED:
                metrics["silent"] += 1
                metrics["silent_miss"] += int(not hit)
            if old and i < shifted + 60:
                metrics["post_actions"] += 1
                metrics["post_hit"] += int(hit)
        if old and i < shifted + 60 and day["version"] == old and day["next_version"] != old:
            metrics["post_off"] += 1
        if day["reply"]:
            metrics[day["reply"]] += 1
        if day["offer"]:
            if first is None:
                first = i + 1
            p = approval(metrics["yes"], metrics["offers"])
            yes = day["reply"] in (Choice.ACCEPT, Choice.UPDATE)
            metrics["expected"] += p
            metrics["brier"] += (p - yes) ** 2
            metrics["offers"] += 1
            metrics["yes"] += int(yes)
    if (
        service.offers != metrics["offers"]
        or service.offers > LIMIT
        or service.accepted != metrics["yes"]
    ):
        raise AssertionError("invalid review totals")
    return dict(
        home=key,
        method=method,
        first=first,
        pauses=getattr(service, "pauses", 0),
        skips=getattr(service, "skips", 0),
        **metrics,
    )


def one(index, *, cohort, model):
    house = Household.load(cohort, index)
    return [simulate(house, name, model) for name in STRATEGIES]


def run(group, size, workers):
    from .freeze import check

    lock = check()
    if group not in {"repeat-standard", "repeat-alternate", "year"}:
        raise ValueError("original synthetic simulator only")
    cohort = Cohort(**read(UPSTREAM / "runs" / group / "examples.json")["config"])
    if not 0 < size <= cohort.homes:
        raise ValueError("sample outside cohort")
    out = RUNS / f"closed-{group}-{size}"
    out.mkdir(parents=True, exist_ok=True)
    model = read(EVIDENCE / "model.json")
    job = partial(one, cohort=cohort, model=model)
    with ProcessPoolExecutor(workers, initializer=configure) as pool:
        rows = []
        for i, batch in enumerate(pool.map(job, range(size), chunksize=4), 1):
            rows.extend(batch)
            if i % 100 == 0:
                print(group, i, flush=True)
    data = pd.DataFrame(rows)
    data.to_csv(out / "homes.csv", index=False, float_format="%.9f")
    groups = data.groupby("method")
    table = groups.sum(numeric_only=True)
    table["first"] = groups["first"].median()
    table["reached"] = groups["first"].count()
    table["coverage"] = table.hit / table.demand
    table["rate"] = table.hit / table.actions
    table["adoption"] = table.yes / table.offers
    table["approval_brier"] = table.brier / table.offers
    table.to_csv(out / "closed.csv", float_format="%.8f")
    save(out / "identity.json", dict(size=size, cohort=cohort.info(), lock=lock))
    print(table.to_string(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort")
    parser.add_argument("--size", type=int, default=500)
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    configure()
    run(args.cohort, args.size, args.workers)
