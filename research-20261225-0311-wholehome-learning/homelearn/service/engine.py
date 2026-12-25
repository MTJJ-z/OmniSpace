"""One user's state machine. Each day has exactly one decision, one observation and one review."""

from dataclasses import asdict

from homelearn.contracts import OFF
from homelearn.service.evidence import Trial
from homelearn.service.types import (
    Choice,
    Cue,
    Decision,
    Fact,
    Gate,
    Observation,
    Offer,
    Proposer,
    Signal,
    Version,
)


class Service:
    def __init__(self, household: str, proposer: Proposer, gate: Gate | None = None):
        self.household = household
        self.proposer = proposer
        self.gate = gate or Gate()
        self.active: Version | None = None
        self.versions: list[Version] = []
        self.facts: list[Fact] = []
        self.trial: Trial | None = None
        self.number = 0
        self.journal: list[dict] = []
        self.offers = 0
        self.accepted = 0
        self.day = -1
        self.phase = "closed"
        self.pending: Offer | None = None
        self.next_scan = 0
        self.blocked = {}
        self.last_training = -1
        self.last_stop = -1
        self.changes = 0

    @property
    def adoption(self):
        return self.accepted / self.offers if self.offers else None

    def log(self, kind, **payload):
        self.journal.append({"day": self.day, "kind": kind, "trial": self.number or None, **payload})

    def begin(self, day: int, cue: Cue | None):
        if self.phase != "closed" or day != self.day + 1 or (cue and cue.day != day):
            raise ValueError("out of order")
        self.day = day
        self.cue = cue
        self.phase = "observing"
        active = self.active
        shadow = self.trial.draft.rule.action(cue) if self.trial else OFF
        action = active.rule.action(cue) if active else OFF
        self.decision = Decision(
            day, active.number if active else None, action, shadow, self.number if self.trial else None
        )
        return self.decision

    def observe(self, signal: Observation):
        if self.phase != "observing":
            raise ValueError("no outstanding decision")
        if not self.cue and signal.kind != Signal.UNKNOWN:
            raise ValueError("no usable opportunity")
        if signal.natural and self.decision.action.on:
            raise ValueError("an automatic action masks the natural label")
        if (
            signal.kind in (Signal.ADJUST, Signal.QUICK_STOP, Signal.MASKED)
            and not self.decision.action.on
        ):
            raise ValueError("no automation to correct")
        if self.cue and signal.identified:
            fact = Fact(self.cue, signal)
            self.facts.append(fact)
            if self.trial:
                item = self.trial.observe(fact)
                if item:
                    self.log("evidence", item=asdict(item))
        if signal.kind in (Signal.ADJUST, Signal.QUICK_STOP):
            self.changes += 1
        self.phase = "review"
        self.pending = None
        if self.trial:
            summary = self.trial.summary(self.day)
            if summary["ready"]:
                self.pending = Offer(
                    self.day, self.trial.draft.rule, self.active.number if self.active else None, summary
                )
                self.log("offer", offer=asdict(self.pending), prior_adoption=self.adoption)
                self.offers += 1
            elif summary["age"] >= self.gate.expiry:
                self.log("expire", prediction=summary)
                self.trial = None
        return self.pending

    def disable(self):
        self.blocked[self.active.rule] = self.day + self.gate.stop_pause
        self.last_stop = self.day
        self.next_scan = self.day + self.gate.stop_pause
        self.trial = None
        self.active = None
        self.changes = 0

    def review(self, choice: Choice | None):
        if self.phase != "review":
            raise ValueError("review requires a completed observation")
        if choice is not None and not isinstance(choice, Choice):
            raise ValueError("invalid user choice")
        active = self.active
        before = active.number if active else None
        if self.pending:
            options = (
                (Choice.UPDATE, Choice.KEEP, Choice.STOP) if active else (Choice.ACCEPT, Choice.DECLINE)
            )
            if choice not in options:
                raise ValueError("incompatible reply to proposal")
            self.next_scan = self.day + self.gate.reconsider
            if choice in (Choice.UPDATE, Choice.ACCEPT):
                self.active = Version(len(self.versions) + 1, self.pending.rule, self.day)
                self.versions.append(self.active)
                self.accepted += 1
                self.changes = 0
            else:
                self.next_scan = self.day + self.gate.rejection_pause
                self.blocked[self.pending.rule] = self.next_scan
                if choice == Choice.STOP:
                    self.disable()
            self.pending = None
            self.trial = None
        elif choice == Choice.DISABLE and active:
            self.disable()
        elif choice is not None:
            raise ValueError("no offer or active version for this review")
        if choice is not None:
            self.log(
                "review",
                choice=choice.value,
                before=before,
                after=self.active.number if self.active else None,
                adoption=self.adoption,
            )
        self.phase = "closed"
        if self.trial is None and self.day >= self.next_scan:
            self.scan()

    def scan(self):
        # No scan can replay an old decision after rejection without collecting fresh evidence.
        g = self.gate
        if self.phase != "closed" or self.trial or self.day < self.next_scan:
            raise ValueError("not time to scan")
        recent = [f for f in self.facts if f.day > self.last_stop]
        if len(recent) < g.min_days or recent[-1].day <= self.last_training:
            return
        old = self.active.rule if self.active else None
        draft = self.proposer.propose(recent, self.day, g, old)
        if not draft:
            self.next_scan = self.day + 1
            return
        if (
            draft.trained_through != self.day
            or max(draft.origin_days) > self.day
            or draft.settings < g.min_specific_days
            or draft.natural_days < g.min_days
        ):
            raise ValueError("insufficient or future training support")
        self.last_training = self.day
        self.next_scan = self.day + g.reconsider
        if not draft.rule.differs(old) or self.blocked.get(draft.rule, -1) > self.day:
            return
        self.number += 1
        self.trial = Trial(draft, old, g)
        self.log("candidate", draft=asdict(draft), prior=self.active.number if self.active else None)
