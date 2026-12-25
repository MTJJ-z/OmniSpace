"""Offline counterfactual-free evaluation on untouched natural opportunities."""

from .policy import FOLLOW, NEXT, WINDOW


def future(panel, day, plan):
    # Explicit start and mode labels may be available without a complete command.
    n = hit = quiet = mae = correct = exact = unknown = starts = modes = 0
    first = None
    for event in panel[day + 1 : day + 1 + FOLLOW]:
        if not plan.fires(event.cue):
            continue
        if event.started:
            starts += 1
            if event.mode:
                modes += 1
                correct += int(event.mode == plan.rule.mode)
        if not event.result.natural:
            unknown += 1
            continue
        if event.started:
            error = abs(plan.rule.target - event.result.chosen.target)
            mae += error
            exact += int(error == 0)
        else:
            quiet += 1
        match = int(plan.hit(event.result))
        if n == 0:
            first = match
        n += 1
        hit += match
        if n == NEXT:
            break
    return dict(
        n=n,
        hit=hit,
        first=first,
        quiet=quiet,
        mae=mae,
        exact=exact,
        unknown=unknown,
        starts=starts,
        modes=modes,
        correct=correct,
    )


def evaluate(key, method, ask, panel, window=WINDOW):
    data = dict(
        home=key,
        method=method,
        demand=sum(e.result.chosen.on for e in panel[: window + FOLLOW]),
        follow_hits=0,
        follow_triggers=0,
    )
    if ask is None:
        return dict(data, day=None)
    plan = ask.plan
    for e in panel[ask.day + 1 : ask.day + 1 + FOLLOW]:
        if plan.fires(e.cue) and e.result.natural:
            data["follow_triggers"] += 1
            data["follow_hits"] += int(plan.hit(e.result))
    return dict(
        data,
        day=ask.day + 1,
        born=ask.born + 1,
        score=ask.score,
        trigger=plan.rule.trigger,
        target=plan.rule.target,
        mode=plan.rule.mode.value,
        condition=str(plan.condition),
        valid_n=ask.n,
        wins=ask.wins,
        manual=ask.starts,
        mass=ask.mass,
        streak=ask.streak,
        counter=ask.counter,
        **future(panel, ask.day, plan),
    )
