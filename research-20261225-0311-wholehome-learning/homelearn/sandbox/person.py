"""The daily reviewer sees a concrete proposal. Only a single categorical choice is returned."""

from dataclasses import dataclass

from homelearn.contracts import Mode
from homelearn.service.types import Choice, Offer, Version
from homelearn.world.house import Profile
from homelearn.world.resident import Evening


@dataclass
class Reviewer:
    profile: Profile

    def choose(self, e: Evening, active: Version | None, offer: Offer | None, changes: int):
        # e.quit and e.adoption are fixed for a household/day, including days with no exposure.
        tired = active and (e.breakpoint or (changes >= 4 and e.quit < 0.24) or e.quit < 0.0015)
        if not offer:
            return Choice.DISABLE if tired else None
        p = self.profile
        center = p.cooling if offer.rule.mode == Mode.COOL else p.heating
        if p.change >= 0 and e.day >= p.change:
            center += p.shift
        mismatch = abs(offer.rule.target - center)
        readiness = max(0.015, min(0.97, e.consent + 0.19 - 0.135 * max(0, mismatch - 0.6)))
        if active:
            if tired or (changes >= 3 and e.quit < 0.34):
                return Choice.STOP
            return Choice.UPDATE if e.adoption < readiness else Choice.KEEP
        return Choice.ACCEPT if e.adoption < readiness else Choice.DECLINE
