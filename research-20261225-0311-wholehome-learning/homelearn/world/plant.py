"""A single evening intervention and its thermal response, replayable with a different decision."""

from dataclasses import dataclass
from math import copysign

from homelearn.contracts import AC, OFF, STEP_MIN, Action, Event, Mode, Origin
from homelearn.world.resident import Evening

# An episode includes the post-decision observation window and the manual switch-off.
HORIZON = 19


@dataclass(slots=True)
class Response:
    first: Action
    source: Origin | None
    correction: Action | None
    end: int
    events: list[Event]
    power: list[int]
    temperature: list[float]
    modes: list[int]
    targets: list[int]
    reached: int | None
    overridden: bool

    @property
    def kwh(self):
        return sum(self.power) * STEP_MIN / 60000


def operate(e: Evening, free, proposal: Action = OFF) -> Response:
    """A service can start AC. If it abstains the resident can still turn it on.

    The switch-off time is always chosen by the resident. A wrong start can be ignored.
    No oracle outcome is emitted as a user event.
    """
    if len(free) != HORIZON:
        raise ValueError("need the unconditioned room path after the decision")
    if proposal.on and not e.present:
        raise ValueError("no service in an empty room")
    first = proposal if proposal.on else e.wish
    source = Origin.CONTROL if proposal.on else Origin.PERSON if e.wish.on else None
    events = []

    def log(offset, action, actor):
        who = "P1" if actor == Origin.PERSON else None
        events.append(Event(e.tick + offset, e.tick + offset, AC, "mode", action.mode.value, actor, who))
        if action.on:
            events.append(
                Event(e.tick + offset, e.tick + offset, AC, "target", action.target, actor, who)
            )

    correction = None
    end = e.duration
    if first.on:
        log(1, first, source)
        if proposal.on:
            if not e.wish.on:
                end = 2 if e.correct < 0.83 else 7
                if end == 2:
                    correction = OFF
            elif e.wish.mode != proposal.mode or (
                abs(e.wish.target - proposal.target) > e.tolerance and e.correct < 0.86
            ):
                correction = e.wish
                log(3, correction, Origin.PERSON)
        log(1 + end, OFF, Origin.PERSON)
    offset = 0.0
    reached = None
    temps = []
    watts = []
    modes = []
    settings = []
    for i, baseline in enumerate(free):
        current = (correction if i >= 2 and correction is not None else first) if i < end else OFF
        if i:
            offset *= 0.918
        temp = float(baseline) + offset
        temps.append(temp)
        modes.append(1 if current.mode == Mode.COOL else 2 if current.mode == Mode.HEAT else 0)
        settings.append(current.target or 0)
        if current.on:
            sign = 1 if current.mode == Mode.HEAT else -1
            gap = (current.target - temp) * sign
            if abs(gap) <= 1 and reached is None and current == first:
                reached = i * STEP_MIN
            power = min(1, max(0, 0.08 + 0.44 * gap))
            offset += copysign(1.48 * power, sign)
            watts.append(round(52 + (1090 if sign < 0 else 1290) * power))
        else:
            watts.append(0)
    return Response(
        first,
        source,
        correction,
        end,
        events,
        watts,
        temps,
        modes,
        settings,
        reached,
        correction is not None,
    )
