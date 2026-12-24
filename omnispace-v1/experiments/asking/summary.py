"""Pool prespecified denominators and preserve independent household/seed uncertainty."""

from __future__ import annotations

import numpy as np
from scipy.stats import t

from omni.series import INTENT

from .guard import BASE, MAX_COMPLAINT_RISE, SELECTABLE, prior
from .measure import ENDPOINTS, VIEWS, ratio
from .models import MODELS
from .policy import ARMS, RULES, SCHEDULED

SIMPLE_MARGIN = 0.003
MAX_MISS_RISE = 0.02
HEAD_MARGIN = 0.0005
DRAWS = 2000


def add(rows):
    return {k: sum(r[k] for r in rows) for k in rows[0]}


def pooled(scores):
    known = sum(r["n"] for r in scores)
    result = {
        key: sum(r.get(key, 0) for r in scores)
        for key in ("n", "missing", "decided", "correct", "tp", "tn", "fp", "fn")
    }
    result["coverage"] = ratio(result["decided"], known)
    result["accuracy_when_decided"] = ratio(result["correct"], result["decided"])
    result["fpr"] = ratio(result["fp"], result["fp"] + result["tn"])
    result["fnr"] = ratio(result["fn"], result["tp"] + result["fn"])
    result["brier"] = ratio(sum(r.get("brier", 0) * r["n"] for r in scores), known)
    if not known:
        return result
    if all("bins" in r or not r["n"] for r in scores):
        bins = []
        for i in range(10):
            values = [r["bins"][i] for r in scores if r["n"]]
            n = sum(r["n"] for r in values)
            bins.append(
                {
                    "n": n,
                    **{
                        k: ratio(sum(r[k] * r["n"] for r in values if r["n"]), n)
                        for k in ("p", "frequency")
                    },
                }
            )
        result["bins"] = bins
        result["ece"] = sum(r["n"] * abs(r["p"] - r["frequency"]) for r in bins if r["n"]) / known
    else:
        result["mean_seed_ece"] = ratio(sum(r.get("ece", 0) * r["n"] for r in scores), known)
    return result


def block(records):
    n = add([r["counts"] for r in records])
    attempts = n["attempts"]
    ctr = {
        "contacts": ratio(attempts, n["members"]),
        "usable": ratio(n["confirmed"], attempts),
        "end_of_week": ratio(n["week_confirmed"], attempts),
        "yield_per_member": ratio(n["confirmed"], n["members"]),
        "disrupted_lower": ratio(n["complaints"], attempts),
        "disrupted_upper": ratio(n["complaints"] + n["unrated"], attempts),
        "among_rated": ratio(n["complaints"], n["contact_rated"]),
        "omission_miss": ratio(n["missed"], n["eligible_omissions"]),
        "shadow_false_positive": ratio(n["false_shadow"], n["assessed_non_omissions"]),
        "unwelcome_among_rated": ratio(n["shadow_unwelcome"], n["shadow_rated"]),
        "mean_delay_of_confirmations_h": ratio(n["reply_hours_sum"], n["confirmed"]),
    }
    views = {}
    for name in VIEWS:
        by_view = [r["views"][name] for r in records]
        views[name] = {k: pooled([row[k] for row in by_view]) for k in INTENT}
        views[name]["review"] = add([row["review"] for row in by_view])
    return dict(
        counts=n,
        rates=ctr,
        views=views,
        slots=add([r["slots"] for r in records]),
        disposition=add([r["disposition"] for r in records]),
    )


def select(records):
    """Equal weight for warm future and cold validation. No stress or test outcomes."""
    if set(records) != {"dev_time", "dev_new"}:
        raise ValueError("选型只允许使用预定的两组验证记录")
    groups = [d["arms"] for d in records.values()]
    ranking = {}
    for arm in SELECTABLE:
        reasons = []
        for g in groups:
            if g[arm]["rates"]["contacts"] != 1:
                raise ValueError("主比较没有使用等额询问")
            rates = g[arm]["rates"]
            reference = g[BASE]["rates"]
            if rates["disrupted_lower"] > reference["disrupted_lower"] + MAX_COMPLAINT_RISE:
                reasons.append("more_complaints")
            if rates["omission_miss"] > reference["omission_miss"] + MAX_MISS_RISE:
                reasons.append("more_missed")
            if g[arm]["counts"]["unsafe_shadow"]:
                reasons.append("unsafe")
        ranking[arm] = dict(
            usable=float(np.mean([g[arm]["rates"]["usable"] for g in groups])),
            rejected=sorted(set(reasons)),
        )
    eligible = [k for k in SELECTABLE if not ranking[k]["rejected"]]
    high = max(ranking[k]["usable"] for k in eligible)
    winner = next(k for k in eligible if ranking[k]["usable"] >= high - SIMPLE_MARGIN)

    def best(options):
        return max(options, key=lambda k: ranking[k]["usable"])

    heads = {}
    for key in INTENT:
        losses = {
            k: float(np.mean([g[winner]["views"][k][key]["brier"] for g in groups]))
            for k in ("memory", "linear", "trees")
        }
        low = min(losses.values())
        heads[key] = dict(best=next(k for k in losses if losses[k] <= low + HEAD_MARGIN), scores=losses)
    return dict(
        winner=winner, scheduled=best(SCHEDULED[:3]), simple=best(RULES), ranking=ranking, heads=heads
    )


def paired_delta(cubes, choices, reference, key):
    """Bootstrap complete 2-member homes within each fixed seed by multinomial counts.

    The five possible sums are sufficient to exactly implement the paired empirical
    bootstrap of a binary endpoint. Report a second interval over independent runs.
    """
    rng = np.random.default_rng(321)
    replicates = np.zeros(DRAWS)
    effects = []
    for cube, j, k in zip(cubes, choices, reference, strict=True):
        value = cube[:, :, ENDPOINTS.index(key)].astype(int)
        diff = value[:, ARMS.index(j)] - value[:, ARMS.index(k)]
        household = diff.reshape(-1, 2).sum(axis=1)
        n = len(household)
        frequencies = np.bincount(household + 2, minlength=5) / n
        sample = rng.multinomial(n, frequencies, size=DRAWS)
        replicates += sample @ np.arange(-2, 3) / (2 * n)
        effects.append(float(diff.mean()))
    count = len(cubes)
    if count < 2:
        raise ValueError("至少需要两组独立种子")
    theta = float(np.mean(effects))
    width = float(t.ppf(0.975, count - 1) * np.std(effects, ddof=1) / np.sqrt(count))
    return dict(
        delta=theta,
        by_seed=effects,
        household_95=np.quantile(replicates / count, [0.025, 0.975]).tolist(),
        seed_t_95=[theta - width, theta + width],
    )


def summarize(part, items, selection=None):
    records = [row[0] for row in items]
    cubes = [row[1] for row in items]
    count = len(records)
    variants = {k: [k] * count for k in ARMS}
    comparison = {}
    logs = {}
    if selection:
        winner = selection["winner"]
        for name, sudden in (("guarded", False), ("sudden", True)):
            if sudden and not part.endswith("_reversal"):
                continue
            audit = prior(part, sudden=sudden)
            checks = [row[2][audit][winner] for row in items]
            variants[name] = [r["selected"] for r in checks]
            logs[name] = checks
        pairs = [
            (winner, BASE),
            (winner, selection["scheduled"]),
            (winner, selection["simple"]),
            ("guarded", BASE),
        ]
        if "sudden" in variants:
            pairs.append(("sudden", BASE))
        for arm, ref in dict.fromkeys(pairs):
            comparison[arm + "-" + ref] = {
                key: paired_delta(cubes, variants[arm], variants[ref], key) for key in ENDPOINTS
            }
    arms = {
        name: block([r["arms"][key] for r, key in zip(records, keys, strict=True)])
        for name, keys in variants.items()
    }
    predictions = {
        name: {
            key: pooled([r["forecast"][name][key] for r in records])
            for key in ("confirmed", "disrupted")
        }
        for name in MODELS
    }
    return dict(
        arms=arms,
        forecast=predictions,
        comparisons=comparison,
        prior_checks=logs,
        gates=add([r["gates"] for r in records]),
    )
