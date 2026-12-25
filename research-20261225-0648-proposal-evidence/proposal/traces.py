"""Four post hoc illustrations. Only pre-decision cues and observable labels are rendered."""

import pandas as pd
from homelearn.runtime import encode, read

from . import EVIDENCE, RUNS
from .learner import ShortRule, Tracker
from .panel import read_home
from .policy import FOLLOW, NEXT, WINDOW, assess, probability, valid
from .verify import examples, require

EXAMPLES = [
    ("repeat-standard", "H0476", 5, "连续五天相同"),
    ("repeat-standard", "H0312", 5, "同一天误提"),
    ("repeat-standard", "H0007", 18, "十五次后仍等待"),
    ("bridge", "H7228", 105, "换人群后失准"),
]


def collect(group, home, focus, title, model):
    panel = read_home(examples(group) / (home + ".parquet"))
    baseline = pd.read_csv(RUNS / group / "offers.csv").fillna({"day": 0})
    saved = baseline[(baseline.origin == 1) & (baseline.home == home)].set_index("method")
    asked = saved.loc["logit"]
    tracker = Tracker(ShortRule())
    offer = None
    future = []
    rows = []
    for e in panel[: WINDOW + FOLLOW]:
        if (not offer and e.day >= WINDOW) or (offer and e.day > offer.day + FOLLOW):
            break
        point = None
        reason = ""
        stage = "missing"
        if not offer:
            point = tracker.close(e.day, e.cue, e.result)
            trial = tracker.trial
            plan = point.plan if point else (trial.plan if trial else None)
            if point:
                stage = "yes" if point.last_hit else "no"
                offer = assess("logit", point, model)
                if offer:
                    reason = "分数和证据都达到实验门槛，仍需明确授权。"
                elif not point.last_hit:
                    reason = "当天出现反例，暂缓询问。"
                elif not valid(point):
                    reason = "验证权重不足。" if not point.counter else "反例或证据权重未过关。"
                else:
                    reason = "预测命中率低于实验门槛。"
            elif e.result.natural:
                stage = "train" if trial and trial.born == e.day else "outside"
        else:
            plan = offer.plan
            if e.result.natural:
                if plan.fires(e.cue):
                    future.append(int(plan.hit(e.result)))
                    stage = "hit" if future[-1] else "miss"
                else:
                    stage = "outside"
        chosen = e.result.chosen
        rows.append(
            dict(
                day=e.day + 1,
                temp=round(e.cue.indoor, 1) if e.cue else None,
                action=[chosen.mode.value, chosen.target] if e.result.natural else None,
                stage=stage,
                reason=reason,
                plan=[plan.rule.mode.value, plan.rule.trigger, plan.rule.target] if plan else None,
                manual=tracker.starts,
                evidence=[
                    point.wins,
                    point.n,
                    round(point.mass, 3),
                    point.counter,
                    round(probability(point, model["models"]["logit"]), 6),
                ]
                if point
                else None,
            )
        )
        if len(future) == NEXT:
            break
    require((offer.day + 1 if offer else 0) == asked.day, home)
    if offer:
        require(sum(future) == asked.hit and len(future) == asked.n, home)
    return dict(
        home=home,
        title=title,
        group=group,
        focus=focus,
        ask=int(asked.day),
        legacy=int(saved.loc["legacy15"].day),
        hit=sum(future),
        n=len(future),
        rows=rows,
    )


def render():
    model = read(EVIDENCE / "model.json")
    records = [collect(*case, model) for case in EXAMPLES]
    data = encode({"threshold": model["cutoffs"]["logit"], "cases": records})
    return "const study = " + data + ";\n"
