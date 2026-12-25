"""Exploratory arm: the same greedy proposer gets a finite, non-repeating hypothesis menu."""

from itertools import product

import numpy as np

from homelearn.agent.assets import QWEN, SHA
from homelearn.agent.discover import (
    CANDIDATES,
    QUESTIONS,
    STUDY,
    evaluate_round,
    obj,
    pilot_cases,
    validate,
)
from homelearn.agent.local import offline_engine
from homelearn.features.formula import Formula, Recipe
from homelearn.runtime import RUNS, configure, encode, read, save, signature
from homelearn.storage import settings

NOVEL = RUNS / "agent" / "novel.json"


def menus(seen):
    menus = {
        "comfort": product(
            ["distance", "above", "below"], ["indoor"], ["18", "20", "22", "24", "26", "28"]
        ),
        "envelope": product(["distance", "diff"], ["indoor", "outdoor"], ["out_mean", "wall", "living"]),
        "activity": product(
            ["product"], ["distance", "trend", "swing", "indoor"], ["people", "guests", "exercise"]
        ),
        "schedule": product(
            ["product"], ["distance", "trend", "swing", "indoor"], ["price", "workday", "season", "hour"]
        ),
    }
    # Offer only comparable thermal units for differences.
    return {
        k: {f.name: f for f in map(lambda args: Formula(*args), items) if f not in seen}
        for k, items in menus.items()
    }


def filter_novel(cases, proposal, earlier):
    screen = [(h, w.train) for h, w, flag in cases if flag]
    base = np.vstack([Recipe(proposal.fields, tuple(earlier)).matrix(h.data)[idx] for h, idx in screen])
    keep = []
    rejected = {}
    for item in proposal.derived:
        v = np.concatenate([item.compute(h.data)[idx] for h, idx in screen])
        if np.isfinite(v).mean() < 0.75 or np.nanstd(v) < 0.01:
            rejected[item.name] = "low coverage or variation"
            continue
        correlation = 0.0
        for x in base.T:
            rows = np.isfinite(x) & np.isfinite(v)
            if rows.sum() > 10 and x[rows].std() > 0.001 and v[rows].std() > 0.001:
                correlation = max(correlation, abs(np.corrcoef(x[rows], v[rows])[0, 1]))
        if correlation >= 0.995:
            rejected[item.name] = "collinear"
        else:
            keep.append(item)
            base = np.column_stack((base, v))
    return Recipe(proposal.fields, tuple(keep)), rejected


def explore():
    cohort = settings("pilot")
    raw = read(CANDIDATES)
    report = {"parent": signature(raw), "tasks": {}}
    with offline_engine() as client:
        for task in STUDY:
            source = raw["tasks"][task]
            first = Recipe.load(source["rounds"][0]["valid"])
            previous = list(
                dict.fromkeys(f for r in source["rounds"] for f in Recipe.load(r["valid"]).derived)
            )
            options = menus(previous)
            schema = obj({k: {"type": "string", "enum": list(pool)} for k, pool in options.items()})
            prompt = f"""在卧室空调任务中提出可检验的特征。{QUESTIONS[task]}
已选测量为 {encode(first.fields)}。前次方案和在合成家庭上测得的误差下降是 {encode(source["rounds"][0]["checks"])}。
在以下各组候选式中各挑一个最有希望的，不要使用前次已有的公式。
distance 是绝对温差，above 是高于右操作数的幅度，below 是低于右操作数的幅度，diff 是相减，product 是相乘。
公式中单独出现的 distance 字段代表室温与23度的绝对差，trend 为一小时温度变化，swing 为室内外温差。
{encode({k: list(pool) for k, pool in options.items()})}
/no_think"""
            uid = signature([prompt, schema, raw["data"], QWEN.sha256, SHA, 92])
            path = RUNS / "agent" / "transcripts" / (uid + ".json")
            if not path.is_file():
                save(path, client.propose(prompt, schema, 92))
            record = read(path)
            candidate = Recipe(
                first.fields, tuple(pool[record["response"][key]] for key, pool in options.items())
            )
            cases = list(pilot_cases(cohort, task))
            new, rejected = filter_novel(cases, candidate, previous)
            result = validate(cases, [new], task)
            report["tasks"][task] = {
                "record": uid,
                "proposed": candidate.dump(),
                "valid": new.dump(),
                "rejected": rejected,
                "screen": evaluate_round(cases, new),
                "verification": result,
                "tokens": record["tokens"],
                "elapsed_s": record["elapsed_s"],
            }
            print(task, new.names, result["final_check"], result["accepted"], flush=True)
    save(NOVEL, report)


if __name__ == "__main__":
    configure()
    explore()
