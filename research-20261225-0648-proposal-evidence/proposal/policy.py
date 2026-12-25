"""First-offer policies. Forecast, support for asking and permission are distinct."""

from dataclasses import dataclass
from math import exp

from homelearn.service.engine import Service
from homelearn.service.policy import Builder

from .learner import Plan, Point, ShortRule, Tracker

METHODS = ("legacy15", "beta", "discount", "logit", "context", "separate", "etest")
TUNED = ("beta", "discount", "logit", "context")
WINDOW = 120
FOLLOW = 60
NEXT = 6
RISK = 0.15
CAP = 0.4


def valid(point: Point):
    # A recent pattern of contradictions cannot be erased by refitting a similar plan.
    return (
        point.last_hit
        and point.recent_rate >= 2 / 3
        and point.mass >= 1.75
        and point.wins >= 2 * point.counter
    )


def probability(point, coef):
    features = point.features()
    z = coef["intercept"] + sum(features[k] * v for k, v in coef["weights"].items())
    return 1 / (1 + exp(-z))


@dataclass(frozen=True)
class Ask:
    day: int
    plan: Plan
    score: float
    born: int
    n: int
    wins: int
    starts: int
    streak: int = 0
    mass: float = 0
    counter: int = 0


def assess(method, point, model):
    if not valid(point):
        return None
    if method == "separate":
        if point.separation * point.n < 1.5:
            return None
        method = "logit"
    if method == "etest":
        if not point.crosses:
            return None
        # e-values are not probabilities. Report a separate probability forecast.
        score = point.beta
    else:
        if method == "beta":
            score = point.beta
        elif method == "discount":
            score = point.discounted
        else:
            score = probability(point, model["models"][method])
        if score < model["cutoffs"][method]:
            return None
    return Ask(
        point.day,
        point.plan,
        score,
        point.born,
        point.n,
        point.wins,
        point.starts,
        point.streak,
        point.mass,
        point.counter,
    )


def legacy(window, key):
    service = Service(key, Builder())
    starts = 0
    for i, event in enumerate(window):
        service.begin(i, event.cue)
        starts += int(event.result.chosen.on)
        offer = service.observe(event.result)
        if offer:
            pred = offer.prediction
            return Ask(
                i,
                Plan(offer.rule),
                pred["precision"],
                i - pred["age"],
                pred["predicted"],
                pred["matched"],
                starts,
                mass=pred["support"] + pred["counter"],
            )
        service.review(None)
    return None


def steps(window, contextual):
    tracker = Tracker(ShortRule(contextual))
    for event in window:
        point = tracker.close(event.day, event.cue, event.result)
        if point:
            yield point


def choose(window, key, model):
    answers = {"legacy15": legacy(window, key)}
    for contextual, methods in (
        (False, ("beta", "discount", "logit", "separate", "etest")),
        (True, ("context",)),
    ):
        for point in steps(window, contextual):
            for method in methods:
                if method not in answers and (offer := assess(method, point, model)):
                    answers[method] = offer
            if all(m in answers for m in methods):
                break
    return answers
