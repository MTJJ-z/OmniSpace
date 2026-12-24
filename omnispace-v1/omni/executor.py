"""An in-process virtual actuator. This module has no HA client or network transport."""

from dataclasses import asdict

from .bedroom import AC, COMMAND, CONFIRM_TTL, GOAL, MASTER, Plan, inspect


def check(plan: Plan, site: dict, task: dict, now: int, interlock: dict):
    """Re-resolve the trusted environment; a planner cannot self-authorize."""
    if task["id"] != plan.task_id or task["phase"] != "ready" or task["ended_at"] is not None:
        return "任务已结束或没有待执行的计划"
    if task["command"] or task["id"] in interlock["sent"]:
        return "本次已发令，不重发"
    if task["id"] in interlock["stopped"] or site["paused"] or interlock["paused"]:
        return "设备已暂停或被接管"
    scene = inspect(site, now)
    p = scene.permit
    # Python compares True equal to 1. Reject it as a version, deadline or parameter.
    if any(
        type(value) is not int or value <= 0
        for value in (
            p.setpoint,
            p.revision,
            p.version,
            p.expires,
            plan.setpoint,
            plan.grant_revision,
            plan.version,
            plan.expires,
            task["planned_at"],
        )
    ):
        return "授权或计划参数格式无效"
    if (
        p.mode not in ("auto", "confirm")
        or now >= p.expires
        or now >= plan.expires
        or plan.expires != task["planned_at"] + CONFIRM_TTL
        or now < task["planned_at"]
    ):
        return "计划已过期或授权失效"
    if not (scene.graph.version == plan.version == p.version and p.revision == plan.grant_revision):
        return "绑定或权限版本已变化，原计划失效"
    expected = ("lab", "U", MASTER, AC, ("climate", "virtual", "ac-01"), COMMAND, GOAL)
    if any(
        (x.home, x.member, x.room, x.node, x.registry, x.action, x.setpoint) != expected
        for x in (plan, p)
    ):
        return "成员、房间、设备、动作或设定值不在授权范围"
    if (
        scene.graph.home != plan.home
        or task["member"] != plan.member
        or task["room"] != plan.room
        or plan.mode != p.mode
    ):
        return "当前任务与授权范围不符"
    if p.mode == "confirm":
        ack = task["confirmation"]
        stamp = ack.get("at") if isinstance(ack, dict) else None
        # A held plan may be reviewed later. The approval belongs to the
        # original, still live plan and never extends its deadline.
        if (
            type(stamp) is not int
            or type(ack.get("revision")) is not int
            or type(ack.get("version")) is not int
            or not task["planned_at"] <= stamp <= now
            or ack
            != {
                "by": p.member,
                "task": task["id"],
                "version": plan.version,
                "revision": p.revision,
                "at": stamp,
            }
        ):
            return "缺少本次有效确认"
    targets = scene.graph.targets(MASTER, COMMAND)
    if task.get("selection"):
        targets = tuple(b for b in targets if b.node == task["selection"])
    if len(targets) != 1:
        return "执行时目标不唯一"
    b = targets[0]
    if (
        b.node != plan.node
        or b.registry != plan.registry
        or not b.trusted
        or not b.online
        or b.platform != "virtual"
        or not {"mode", "setpoint"} <= set(b.verifies)
    ):
        return "设备身份、在线状态或回报能力不满足"
    if scene.occupied.validity == "conflict":
        return "复查时占用读数冲突，未能确认主卧无人"
    if scene.occupied.value is not False or not scene.occupied.valid:
        return "复查未能确认主卧无人"
    if not scene.temperature.valid or not 5 <= scene.temperature.value < scene.lower:
        return "复查时温度已不满足制热条件"
    if not scene.ac_mode.valid or scene.ac_mode.value != "off":
        return "复查时空调未确认关闭"
    if any(e["lineage"] == b.lineage or e["source_ref"] == b.node for e in scene.temperature.evidence):
        return "缺少独立温度计"
    return None


def dispatch(plan_data, state):
    plan = Plan(**(plan_data | {"registry": tuple(plan_data["registry"])}))
    task = state["task"]
    now = state["now"]
    error = check(plan, state["site"], task, now, state["lock"])
    if error:
        return None, error
    # An append to this durable ledger IS the entire virtual command. No
    # consumer, HA credentials, or outbox exists that could replay it on boot.
    (binding,) = (
        b for b in inspect(state["site"], now).graph.targets(MASTER, COMMAND) if b.node == plan.node
    )
    command = {
        "action_id": task["id"] + "/heat",
        "entity": binding.entity,
        "sent_at": now,
        "transport": "virtual",
        "mode": "heat",
        "setpoint": GOAL,
        "plan": asdict(plan),
    }
    state["lock"]["sent"].append(task["id"])
    return command, None
