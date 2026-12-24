"""Local research session. No notification service, actuator or replay write capability."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict

from . import memory, predict, verification, week
from .preference import history_counts, hypothesize
from .series import RELATIONS

SENSORS = {
    "heating": "取暖",
    "occupied": "浴室占用",
    "water": "用水",
    "drying": "干燥",
    "vent": "换气",
    "playing": "观影",
}
SWITCHES = {"exception": "当次不打扰", "paused": "手动接管", "shared": "与照明共用电源"}
READINGS = {"on": "开", "off": "关", "stale": "过期", "missing": "缺测", "conflict": "冲突"}
MEMBERS = ("U", "V", "unknown")
MASKS = {
    "none": (),
    "heating": ("heating",),
    "related": ("power", "heating", "return30"),
    "bath": ("humidity", "bath_occupied", "door", "water", "drying", "end_age"),
    "climate": ("temperature", "outside", "humidity"),
}
CHANNELS = {
    "heater": "heating",
    "bath": "occupied",
    "water": "water",
    "drying": "drying",
    "watching": "playing",
}


def new_state():
    model, head = predict.defaults()
    return dict(
        day=0,
        now=0,
        member="U",
        version=1,
        replacements=[],
        model=model,
        head=head,
        budgets={},
        mask="none",
        edges=[],
        memory=memory.empty_memory(),
        edits=[],
        fail=False,
        requests=[],
        choices=[],
        cuts=[],
    )


def moment(s):
    return week.start(s["day"]) + s["now"]


def scope(s):
    return memory.Scope(week.HOME, s["member"], version=s["version"])


def cursor(s):
    day = s["day"]
    return {
        "day": day,
        "offset": s["now"],
        "at": moment(s),
        "member": s["member"],
        "version": s["version"],
    }


def budget_at(s, at):
    """The weekly quota belongs to the person and survives a device swap."""
    if not scope(s).known:
        return 0, None
    member = s["member"]
    # A legacy limit is a starting setting, not a timestamped event.
    default = s.get("budget", 1) if member == "U" else 1
    limit = s.get("budgets", {}).get(member, default)
    changes = s.get("budget_changes", {}).get(member, [])
    visible = max((r for r in changes if r["at"] <= at), key=lambda r: r["at"], default=None)
    return (visible["limit"], visible["at"]) if visible else (limit, None)


def question_budget(s):
    return budget_at(s, moment(s))[0]


def _set_budget(s, value):
    rows = s.setdefault("budget_changes", {}).setdefault(s["member"], [])
    now = moment(s)
    for row in rows:
        if row["at"] == now:
            row["limit"] = value
            return
    if len(rows) >= 96:
        raise ValueError("本人的预算记录已满，请先清理本次演示的个人记录")
    rows.append({"at": now, "limit": value})


def preference_view(s):
    now = moment(s)
    identity = scope(s)
    m = s["memory"]
    active = memory.public_memory(m, identity, now)
    for row in active["questions"]:
        if active["preference"] and active["preference"]["at"] >= row["at"]:
            row["open"] = False
    prior = [r for r in s["choices"] if r["member"] == s["member"] and r["version"] == s["version"]]
    latest = max((r["at"] for r in prior), default=0)
    remaining = sum(
        1
        for q in m["questions"]
        if q["scope"]["home"] == week.HOME
        and q["scope"]["member"] == s["member"]
        and now - memory.WEEK < q["at"] <= now
    )
    budget, since = budget_at(s, now)
    return active | {
        "editable": now >= latest and identity.known,
        "budget": budget,
        "budget_from": since,
        "remaining": max(0, budget - remaining),
        "actions": [r for r in prior if r["at"] <= now],
    }


def observed(s, when):
    day = s["day"]
    flags = week.controls(s, day, when)
    snapshot = week.snapshot(s, day, when)
    facts = week.evidence(snapshot)
    seen = {key: facts[key]["value"] for key in ("heating", "occupied", "water", "drying", "playing")}
    age = flags["end_age"]
    seen["bath_end"] = None if age is None else week.start(day) - age * 60
    return flags, facts, seen


def advisory(s, when, repeats):
    cfg, _, seen = observed(s, when)
    return memory.advise(
        s["memory"],
        scope(s),
        week.start(s["day"]) + when,
        seen,
        exception=cfg["exception"] or cfg["paused"],
        repeat=repeats if s["member"] == "U" and s["version"] == 1 else 0,
        app_open=s["day"] == week.ASK_DAY,
        budget=budget_at(s, week.start(s["day"]) + when)[0],
    )


def shadow(s, repeats):
    """Project the one due-time decision, including when the cursor jumped over it."""
    day, now = s["day"], s["now"]
    first = advisory(s, now, repeats)
    if first.choice == "clarify":
        return asdict(first), []
    base = week.start(day)
    ticks = {0, now, *[e["time"] for e in week.changes(s, day, now)]}
    for when in list(ticks):
        age = week.controls(s, day, when)["end_age"]
        if age is not None:
            ticks.add(max(0, (10 - age) * 60))
    records = []
    for t in sorted(ticks):
        if t > now:
            break
        if week.version_at(s, day, t) != s["version"]:
            continue
        check = advisory(s, t, repeats)
        if check.choice == "suggest" and check.due is not None and check.due == base + t:
            records.append({"at": base + t, "due": check.due, "member": s["member"], "virtual": True})
            break
    if records:
        if records[0]["at"] != base + now:
            first = memory.Advice("quiet", "本次已记录过一次影子建议，不重复提醒。")
    elif first.choice == "suggest":
        first = memory.Advice("quiet", "错过核查时点或当时条件不满足，不补发。")
    return asdict(first), records


def _visible_events(s):
    """Only the prefix that was available when the person made the request."""
    day, cut = s["day"], s["now"]
    return {
        "edits": [e["index"] for e in week.changes(s, day, cut)],
        "story": [
            [e["time"], e["kind"]]
            for e in week.trace(s, day, cut)
            if e["kind"] not in ("replace", "edit")
        ],
    }


def _request(s):
    # Rewinding can reverse insertion order. In a tie, the last explicit request wins.
    return max(
        (
            r
            for r in reversed(s["requests"])
            if r["day"] == s["day"]
            and r["at"] <= moment(s)
            and r["member"] == s["member"]
            and r["version"] == s["version"]
        ),
        key=lambda r: r["at"],
        default=None,
    )


def _record_request(s):
    if not scope(s).known:
        raise ValueError("身份未核实")
    other = [r for r in s["requests"] if r["member"] != s["member"]]
    own = [r for r in s["requests"] if r["member"] == s["member"]]
    record = cursor(s) | {"visible": _visible_events(s)}
    if not own or own[-1] != record:
        own.append(record)
    s["requests"] = other + own[-12:]


def compare_paths(s, cfg, seen):
    """A one-off request allows only a separate forecast. Even approval has no write route."""
    reasons = []
    if s["member"] == "unknown":
        reasons.append("成员不明")
    if cfg["paused"] or cfg["exception"]:
        reasons.append("已接管或当次例外")
    if seen["heating"] is not True:
        reasons.append("未确认取暖仍开")
    if seen["playing"] is not True:
        reasons.append("未确认正在播放")
    for k, title in (("occupied", "浴室占用"), ("water", "用水"), ("drying", "延时干燥")):
        if seen[k] is not False:
            reasons.append(title + "未排除")
    request = _request(s)
    allowed = ["quiet"]
    pref = memory.lookup(s["memory"], scope(s), moment(s))
    if not reasons and not (pref and pref["remind"] is False):
        allowed.append("remind")
    stop = list(reasons)
    if not request:
        stop.append("没有本人对本绑定的当次关停请求")
    elif moment(s) - request["at"] >= 60:
        stop.append("当次请求已过期")
    elif "visible" not in request:
        stop.append("旧记录缺少请求时的现场依据，请重新核对")
    elif request["visible"] != _visible_events(s):
        stop.append("请求后现场已变化，请重新核对")
    if cfg["shared"] is None:
        stop.append("尚未核实新设备是否可单独关取暖")
    elif cfg["shared"]:
        stop.append("无法单独关取暖")
    if not stop:
        allowed.append("heat_only")
    return {
        "allowed": allowed,
        "request": {k: request[k] for k in cursor(s)} if request else None,
        "blocked": stop,
        "risk": reasons,
        "sent": 0,
        "commands": 0,
    }


def watch_model(s, day, cut, *, allowed=("quiet",)):
    x = week.inputs(s, day, cut)
    out = predict.infer(
        x,
        s["model"],
        head=s["head"],
        mask=MASKS[s["mask"]],
        edges=s["edges"],
        known=s["member"] != "unknown",
        allowed=allowed,
        fail=s["fail"],
    )
    return x, out


def replay_summary(s):
    day, t = s["day"], s["now"]
    settings, facts, seen = observed(s, t)
    log = week.diary(s)
    actual = week.summary(s, day, t)
    control = compare_paths(s, settings, seen)
    advice, records = shadow(s, log["self"])
    m = preference_view(s)
    x, output = watch_model(s, day, t, allowed=control["allowed"])
    enabled = bool(
        not control["risk"]
        and seen["bath_end"] is not None
        and 600 <= moment(s) - seen["bath_end"] <= 7200
    )
    diagnoses = {}
    prior = history_counts(x)
    for name, preference, head in (
        ("agent", None, None),
        ("memory", m["preference"], None),
        ("head", m["preference"], output["intent"]),
    ):
        diagnoses[name] = hypothesize(*prior, preference, eligible=enabled, proposed=head).record()
    if s["member"] == "unknown":
        diagnoses = {}
    return {
        "observed": seen,
        "facts": facts,
        "control": control,
        "forecast": output,
        "diary": log,
        "settings": settings,
        "advice": advice,
        "recommendations": records,
        "hypotheses": diagnoses,
        "memory": m,
        "actual": actual,
        "history": {"yes": prior[0], "n": prior[1]},
        "events": week.trace(s, day, t),
        "clock": cursor(s),
        "start": week.start(day),
        "model": s["model"],
        "head": s["head"],
        "mask": s["mask"],
        "edges": s["edges"],
        "fail": s["fail"],
    }


def view(s):
    record = replay_summary(s)
    day, cut = s["day"], s["now"]
    enabled = record["control"]["allowed"]
    # The opening forecast is the same silent reference at every cursor, even
    # when the interactive forecast offers other branches at the opening.
    opening = watch_model(s, day, 0)[1] if cut else record["forecast"]
    opening = opening | {"future": {k: v for k, v in opening["future"].items() if k == "quiet"}}
    ticks = sorted(set(week.STOPS) | {q for q in (30, 90, 180, 240, 480, 3000) if 0 < q < week.SPAN})
    return (
        record
        | verification.panel(s)
        | {
            "opening": opening,
            "days": [n.title for n in week.NIGHTS],
            "ticks": ticks,
            "models": predict.identifiers(),
            "branches": enabled,
            "study_default": predict.defaults()[0],
            "modified": any(week.relevant_edit(s, e) for e in week.changes(s, day, cut)),
            "origin": week.HOME,
            "research_only": True,
        }
    )


def _prior(s):
    x = replay_summary(s)
    # Graph edge ids must survive a JSON round trip without creating a second bookmark.
    forecast = x["forecast"]
    stamp = cursor(s) | {
        "forecast": forecast | {"gates": {str(k): v for k, v in forecast["gates"].items()}},
        "_path": week.witness(s, s["day"], s["now"]),
        "head": s["head"],
        "advice": x["advice"],
        "action": x["actual"]["action"],
        "evidence": x["observed"],
        "mask": s["mask"],
        "edges": s["edges"],
    }
    own = [v for v in s["cuts"] if v["member"] == s["member"]]
    if stamp not in own:
        other = [v for v in s["cuts"] if v["member"] != s["member"]]
        s["cuts"] = other + own[-23:] + [deepcopy(stamp)]


def _edit(s, change):
    private = "exception" in change
    if len(s["edits"]) + (2 if private and len(change) > 1 else 1) > 96:
        raise ValueError("分支过多，请重置回放")
    if any(
        e["day"] == s["day"] and e["time"] > s["now"] and week.relevant_edit(s, e) for e in s["edits"]
    ):
        raise ValueError("本晚已有更晚的修改，请先回到该时刻或还原本晚。")
    labels = []
    for k, v in change.items():
        if k in SENSORS and isinstance(v, str) and v in READINGS:
            labels.append(SENSORS[k] + " · " + READINGS[v])
        elif k == "shared" and v is None:
            labels.append("取暖分路未核实")
        elif k in SWITCHES and type(v) is bool:
            labels.append(SWITCHES[k] + ("开启" if v else "解除"))
        elif k == "end_age" and (v is None or type(v) is int and 0 <= v <= 120):
            labels.append("洗浴结束未知" if v is None else f"开播前 {v} 分钟结束洗浴")
        else:
            raise ValueError("不支持的现场输入")
    if not labels:
        raise ValueError("未选择修改项")
    _prior(s)
    # Restoring a shared edit must never allow a new edit to reuse an earlier
    # number held by a different member's request.
    index = s.get("last_edit", max((e["index"] for e in s["edits"]), default=0)) + 1
    # Room measurements are shared. An exception belongs only to the
    # member and binding that supplied it, even in a mixed edit.
    for personal in (False, True):
        group = {k: v for k, v in change.items() if (k == "exception") == personal}
        if not group:
            continue
        record = {
            "day": s["day"],
            "time": s["now"],
            "index": index,
            "version": s["version"],
            "change": group,
            "note": "，".join(text for k, text in zip(change, labels, strict=True) if k in group),
        }
        if personal:
            record["member"] = s["member"]
        s["edits"].append(record)
        s["last_edit"] = index
        index += 1


def _personal(s, action, data):
    current = scope(s)
    now = moment(s)
    m = s["memory"]
    if not current.known:
        raise ValueError("请先核实成员")
    if action == "forget":
        if data:
            raise ValueError("未识别的选项")
        memory.clear_person(m, current.home, current.member)
        for key in ("choices", "cuts", "requests", "edits"):
            s[key] = [e for e in s[key] if e.get("member") != current.member]
        s.get("budgets", {}).pop(current.member, None)
        s.get("budget_changes", {}).pop(current.member, None)
        if current.member == "U":
            s.pop("budget", None)
        return
    if not preference_view(s)["editable"]:
        raise ValueError("回看期间不可改写后来的回答，请回到最近的时点。")
    if len(s["choices"]) >= 96:
        raise ValueError("请先清理本次演示的偏好记录")
    details = {}
    if action == "ask" and not data:
        repeated = week.diary(s)["self"]
        if advisory(s, s["now"], repeated).choice != "clarify":
            raise ValueError("不满足本次询问条件")
        q = memory.ask(m, current, now, "return-" + str(repeated), budget=question_budget(s))
        if not q:
            raise ValueError("预算已用完或已有同类待答问题")
        details = {"question": q}
    elif action == "revoke" and not data:
        memory.revoke(m, current, now)
    elif action == "answer" and set(data) == {"id", "value", "save"}:
        if (
            type(data["id"]) is not str
            or type(data["save"]) is not bool
            or type(data["value"]) is not str
        ):
            raise ValueError("回答格式不符")
        memory.answer(m, current, now, data["id"], data["value"], explicit=data["save"])
        details = {"question": data["id"], "confirmed": data["save"]}
        if not data["save"] and data["value"] in ("keep15", "quiet"):
            _edit(s, {"exception": True})
    elif action == "save" and set(data) == {"value", "explicit"} and type(data["value"]) is str:
        memory.save(m, current, now, data["value"], explicit=data["explicit"])
        details = {"confirmed": True}
    else:
        raise ValueError("请逐项确认偏好")
    s["choices"].append(cursor(s) | {"action": action, **details})


def act(s, action, payload):
    if not isinstance(action, str) or not isinstance(payload, dict):
        raise ValueError("请求格式有误")
    d = payload
    if action == "seek" and set(d) == {"day", "offset"}:
        day, offset = d["day"], d["offset"]
        if (
            type(day) is not int
            or not 0 <= day < len(week.NIGHTS)
            or type(offset) is not int
            or not 0 <= offset <= week.SPAN
        ):
            raise ValueError("时间越界")
        s.update(day=day, now=offset, version=week.version_at(s, day, offset))
    elif action == "bookmark" and not d:
        _prior(s)
    elif action == "edit":
        _edit(s, d)
    elif action == "cancel" and not d:
        _edit(s, {"exception": True})
    elif action == "request" and not d:
        _record_request(s)
    elif action == "restore" and not d:
        s["edits"] = [e for e in s["edits"] if e["day"] != s["day"] or not week.relevant_edit(s, e)]
        s["requests"] = [
            e for e in s["requests"] if e["day"] != s["day"] or not week.relevant_edit(s, e)
        ]
    elif action == "focus" and set(d) == {"member"} and d["member"] in MEMBERS:
        s["member"] = d["member"]
    elif action == "replace" and not d:
        if s["version"] >= week.MAX_UNITS:
            raise ValueError("请重置回放")
        replacements = s.setdefault("replacements", [])
        if replacements and moment(s) <= replacements[-1]["at"]:
            raise ValueError("已有同一时刻或更晚的换机记录，请前往换机之后再更换")
        s["version"] += 1
        replacements.append(dict(at=moment(s), day=s["day"], time=s["now"], version=s["version"]))
    elif (
        action == "budget" and set(d) == {"limit"} and type(d["limit"]) is int and d["limit"] in (0, 1)
    ):
        if not scope(s).known:
            raise ValueError("请先核实成员")
        _set_budget(s, d["limit"])
    elif action in ("ask", "answer", "save", "forget", "revoke"):
        _personal(s, action, d)
    elif action == "options" and d and set(d) <= {"model", "head", "edges", "mask", "fail"}:
        config = {**s, **d}
        if config["head"] not in ("compact", "frozen", "none"):
            raise ValueError("无效的预测头")
        if config["model"] not in [*predict.identifiers(), "none"]:
            raise ValueError("无效的模型")
        if (
            type(config["fail"]) is not bool
            or not isinstance(config["mask"], str)
            or config["mask"] not in MASKS
        ):
            raise ValueError("无效的选项")
        edges = config["edges"]
        if (
            not isinstance(edges, list)
            or len(edges) > len(RELATIONS)
            or any(type(i) is not int or i not in range(len(RELATIONS)) for i in edges)
        ):
            raise ValueError("关系不存在")
        if edges and config["model"] not in (
            "entity_gate",
            "entity_static",
            "object_gate",
            "object_static",
            "object_weight",
        ):
            raise ValueError("请选择带边的图模型")
        _prior(s)
        s.update(d)
    elif action == "reset" and not d:
        s.clear()
        s.update(new_state())
    else:
        raise ValueError("无效的回放操作")
