"""Turn the discovery transcript into fixed, inspectable feature choices for offline replay."""

from homelearn.agent.discover import CANDIDATES, STUDY
from homelearn.agent.novel import NOVEL
from homelearn.features.formula import Recipe
from homelearn.runtime import ROOT, read, save, signature

FROZEN = ROOT / "configs" / "recipes.json"


def export():
    primary = read(CANDIDATES)
    explore = read(NOVEL)
    if explore["parent"] != signature(primary):
        raise ValueError("inconsistent feature runs")
    tasks = {}
    for task in STUDY:
        base = primary["tasks"][task]
        extra = explore["tasks"][task]
        first = Recipe.load(base["rounds"][0]["valid"])
        tasks[task] = {
            "select": Recipe(first.fields).dump(),
            "create": first.dump(),
            "checked": base["verification"]["chosen"],
            "novel": extra["valid"],
            "checked_novel": extra["verification"]["chosen"],
        }
    result = {
        "model": primary["model"],
        "pilot": primary["data"],
        "tasks": tasks,
        "traces": {
            t: [r["record"] for r in primary["tasks"][t]["rounds"]] + [explore["tasks"][t]["record"]]
            for t in STUDY
        },
    }
    save(FROZEN, result)
    return result


if __name__ == "__main__":
    export()
