"""Local semantic proposal → paired pilot checks → revision → disjoint confirmation."""

import argparse
from dataclasses import asdict

import numpy as np

from homelearn.agent.assets import QWEN, RELEASE, SHA
from homelearn.agent.local import offline_engine
from homelearn.contracts import Task
from homelearn.features.catalog import CORE, VOCABULARY
from homelearn.features.formula import NUMBERS, OPS, Formula, Recipe
from homelearn.models.registry import run
from homelearn.prepare import path_at
from homelearn.runtime import RUNS, configure, encode, read, save, signature
from homelearn.storage import settings
from homelearn.studies.evaluate import scores
from homelearn.studies.windows import Design, History

STUDY = (Task.START, Task.TEMP, Task.MODE, Task.MINUTES, Task.REACH)
QUESTIONS = {
    Task.START: "入卧室后30分钟内是否主动开启卧室空调制冷或制热，考虑冷热两个方向。",
    Task.MODE: "已知用户即将开卧室空调，预测选择制热还是制冷。",
    Task.TEMP: "已知用户即将开卧室空调，预测用户主动设定的摄氏温度。还不知道模式。",
    Task.MINUTES: "已知用户即将开卧室空调，预测多久之后会手动关机。",
    Task.REACH: "已知用户即将开卧室空调，预测实测室温与新设定相差不超过1度所需时间。",
}
VOCAB = {k: v for k, v in VOCABULARY.items() if k not in ("temp_age",)}
CANDIDATES = RUNS / "agent" / "recipes.json"


def obj(props):
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


def schema():
    def codes(items):
        return {"type": "string", "enum": list(items)}

    formula = obj({"op": codes(OPS), "left": codes(VOCAB), "right": codes([*VOCAB, *NUMBERS])})
    return obj(
        {
            "fields": {"type": "array", "items": codes(VOCAB), "minItems": 5, "maxItems": 5},
            "derived": {"type": "array", "items": formula, "minItems": 4, "maxItems": 4},
        }
    )


def instruction(task, feedback):
    return f"""你在为一户家庭的空调做特征工程，只有15个有效日可供学习。
建模时点为每天傍晚用户首次进入卧室，确认卧室空调还未开启。
任务：{QUESTIONS[task]}
只使用以下当时可见的读数：{encode(VOCAB)}
选5个互补且不重复的字段放入 fields。另给4个相互不同的派生特征放入 derived。
运算 diff 为左减右，distance 为绝对差，above 为正超出量，below 为正不足量，
product 为乘积，mean、max、min 分别为均值、最大、最小。可将右操作数设成字符串数字。
优先直接物理因素、温度偏离舒适区、昼夜和个人行为相关特征，避免重复已有字段定义。
需要实际可计算的候选，所有输出均需在未来数据验证。
{feedback}
/no_think"""


def clean(raw):
    invalid = []
    fields = []
    for k in raw["fields"]:
        if k not in VOCAB or k in fields:
            invalid.append(k)
        else:
            fields.append(k)
    extras = []
    for item in raw["derived"]:
        try:
            formula = Formula(**item)
            if formula in extras:
                raise ValueError("duplicate")
            extras.append(formula)
        except (TypeError, ValueError):
            invalid.append(item)
    if not fields:
        raise ValueError("empty proposal")
    return Recipe(tuple(fields), tuple(extras)), invalid


def pilot_cases(cohort, task):
    if cohort.partition != "development" or cohort.name != "pilot":
        raise ValueError("use the independent pilot for screening")
    design = Design("probe", cohort.homes, [task.value], [15], 7, ["linear"], ["core"])
    for rank, i in enumerate(design.indices(cohort)):
        data = History.load(path_at(cohort, i))
        window = next(iter(data.windows(design)), None)
        if window is not None:
            yield data, window, rank < int(cohort.homes * 0.6)


def assess(cases, recipe, screen):
    losses = []
    for data, window, part in cases:
        if part != screen:
            continue
        task = window.task
        matrix = recipe.matrix(data.data)
        x, y = matrix[window.train], data.data[task][window.train]
        pred = run("linear", x, y, matrix[window.future], task.kind).values
        if task == Task.TEMP:
            pred = pred.clip(16, 30)
        losses.append(scores(task, data.data[task][window.future], pred)["loss"])
    if not losses:
        raise ValueError("empty validation block")
    return np.asarray(losses)


def compare(cases, before, after, screen):
    control = assess(cases, before, screen)
    candidate = assess(cases, after, screen)
    diff = control - candidate
    return {
        "homes": len(control),
        "improved": int(np.sum(diff > 1.0e-6)),
        "worse": int(np.sum(diff < -1.0e-6)),
        "gain": round(float(diff.mean()), 7),
        "loss": round(float(candidate.mean()), 7),
    }


def evaluate_round(cases, recipe):
    base = Recipe(recipe.fields)
    check = compare(cases, Recipe(CORE), base, True)
    extra = {f.name: compare(cases, base, Recipe(base.fields, (f,)), True) for f in recipe.derived}
    return {"base_vs_core": check, "one_at_a_time": extra}


def validate(cases, recipes, task):
    # The screening households choose the proposal. Confirmation households make a single pass/fail decision.
    core = Recipe(CORE)
    minimum = {
        Task.START: 0.001,
        Task.MODE: 0.001,
        Task.TEMP: 0.01,
        Task.MINUTES: 0.2,
        Task.REACH: 0.15,
    }[task]
    winner = core
    steps = []
    for option in recipes:
        trial = Recipe(option.fields)
        gain = compare(cases, winner, trial, True)
        if gain["gain"] > minimum:
            winner = trial
        steps.append({"try": trial.dump(), **gain, "kept": winner == trial})
    for item in dict.fromkeys(f for r in recipes for f in r.derived):
        trial = Recipe(winner.fields, (*winner.derived, item))
        gain = compare(cases, winner, trial, True)
        if gain["gain"] > minimum:
            winner = trial
        steps.append({"try": item.name, **gain, "kept": winner == trial})
    held = compare(cases, core, winner, False)
    accepted = held["gain"] > minimum
    return {
        "steps": steps,
        "final_check": held,
        "accepted": accepted,
        "minimum_gain": minimum,
        "candidate": winner.dump(),
        "chosen": (winner if accepted else core).dump(),
    }


def discovery():
    cohort = settings("pilot")
    source = read(cohort.path / "examples.json")["content"]
    report = {
        "protocol": "two rounds / pilot screening 60-40 / 15 to 7 / ridge-logistic",
        "data": source,
        "model": asdict(QWEN),
        "engine": RELEASE,
        "binary_sha256": SHA,
        "tasks": {},
    }
    with offline_engine() as client:
        for task in STUDY:
            examples = list(pilot_cases(cohort, task))
            rounds = []
            prompts = []
            feedback = ""
            for step in range(2):
                prompt = instruction(task, feedback)
                uid = signature([prompt, schema(), source, QWEN.sha256, SHA, step])
                path = RUNS / "agent" / "transcripts" / (uid + ".json")
                if not path.exists():
                    artifact = client.propose(prompt, schema(), 91 + step)
                    save(path, artifact)
                record = read(path)
                proposal, bad = clean(record["response"])
                prompts.append(proposal)
                checks = evaluate_round(examples, proposal)
                feedback = (
                    "第一轮方案"
                    + encode(proposal.dump())
                    + "。历史检验，gain为正代表误差降低："
                    + encode(checks)
                    + ("。下一轮保留有效思路，替换无效特征，补充新假设。")
                )
                rounds.append(
                    {
                        "record": uid,
                        "invalid": bad,
                        "valid": proposal.dump(),
                        "checks": checks,
                        "tokens": record["tokens"],
                        "elapsed_s": record["elapsed_s"],
                    }
                )
                print(task, step + 1, proposal.names, len(bad), "invalid", flush=True)
            validation = validate(examples, prompts, task)
            report["tasks"][task.value] = {"rounds": rounds, "verification": validation}
            print("confirmation", task, validation["final_check"], validation["accepted"], flush=True)
    save(CANDIDATES, report)
    return report


if __name__ == "__main__":
    configure()
    argparse.ArgumentParser(description=__doc__).parse_args()
    discovery()
