"""Closed set of paired local observations for the manual bedroom simulation."""

from __future__ import annotations

from .bedroom import GOAL, house

STEP = 2
CHANNELS = {"gateway": "红外网关", "device": "空调", "meter": "独立温度计"}
PATTERNS = {
    "ordered": "按采样顺序到达",
    "late": "旧样本后到",
    "conflict": "同时刻读数冲突",
    "echo": "同一份回报重复到达",
}


def validate(task, now, payload):
    channel, pattern = payload.get("channel"), payload.get("pattern")
    if (
        not isinstance(channel, str)
        or channel not in CHANNELS
        or not isinstance(pattern, str)
        or pattern not in PATTERNS
    ):
        raise ValueError("请选择回报来源与到达顺序")
    if task["deadline"] - now < STEP:
        raise ValueError("剩余时间不足两秒，无法加入两份回报")
    return channel, pattern


def reply(site, command, kind, at):
    packet = dict(
        action_id=command["action_id"],
        home=command["plan"]["home"],
        observed_at=at,
        node=site["device_id"],
        version=site["version"],
    )
    if kind in ("ir", "level"):
        return packet | dict(
            kind="gateway",
            source="virtual_gateway",
            result="transmitted_only" if kind == "ir" else "output_level_only",
        )
    if kind not in ("report", "wrong"):
        raise ValueError("不支持的回报类型")
    return packet | dict(
        kind="device",
        source="climate_report",
        mode="heat",
        setpoint=GOAL if kind == "report" else 24,
        registry=list(house(site).lookup(site["entity"]).registry),
    )


def pair(site, command, channel, pattern, now):
    # Both packets become visible in one batch. Only arrival order changes
    # between "ordered" and "late", including the original sample values.
    before = now if pattern == "conflict" else now - 1
    if channel == "meter":
        low = min(22, site["scenario"]["lower"] - 1)
        first = dict(kind=channel, observed_at=before, value=low)
        last = dict(kind=channel, observed_at=now, value=GOAL)
    else:
        a, b = ("level", "ir") if channel == "gateway" else ("wrong", "report")
        first, last = reply(site, command, a, before), reply(site, command, b, now)
    if pattern == "echo":
        return last, last.copy()
    return (first, last) if pattern == "ordered" else (last, first)
