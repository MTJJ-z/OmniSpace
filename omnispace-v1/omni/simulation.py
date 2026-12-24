"""Small event-driven virtual household. The clock advances only when requested."""

from __future__ import annotations

from dataclasses import asdict

from . import command_feedback, executor, response_probe
from .bedroom import (
    AC,
    ACTIVE,
    CONFIRM_TTL,
    GOAL,
    START,
    THERM,
    Scenario,
    house,
    inspect,
    propose,
    reading,
    setup,
)
from .world import MASTER

TEMP = "sensor.master_thermometer"
MOVEMENT = "binary_sensor.master_presence"


def new_state(cfg: Scenario | None = None):
    return {
        "now": START,
        "site": setup(cfg or Scenario(), START, 1),
        "task": None,
        "history": [],
        "speed": 0,
        "count": 0,
        "lock": {"paused": cfg.paused if cfg else False, "sent": [], "stopped": []},
    }


def _log(s, kind, message, **details):
    task = s["task"]
    task["events"].append(dict(at=s["now"], kind=kind, message=message, **details))
    task["reason"] = message


def _finish(s, phase, why):
    task = s["task"]
    if task["ended_at"] is not None:
        return
    if task["command"]:
        scene = inspect(s["site"], s["now"])
        task["environment"] = _environment(task, scene)
        task["device_state"] = command_feedback.current(task, s["site"], scene)
    task.update(phase=phase, ended_at=s["now"])
    s["speed"] = 0
    s["lock"]["stopped"].append(task["id"])
    _log(s, phase, why)


def _execute(s):
    task = s["task"]
    if task["phase"] != "ready":
        return
    assessment = inspect(s["site"], s["now"])
    command, error = executor.dispatch(task["plan"], s)
    _log(
        s,
        "check",
        error or "执行器复查通过，授权、设备与最新现场均匹配",
        snapshot=assessment.evidence(),
    )
    if error:
        _finish(s, "blocked", error)
        return
    task.update(
        phase="tracking", command=command, deadline=s["now"] + s["site"]["scenario"]["minutes"] * 60
    )
    _log(
        s,
        "sent",
        f"已向虚拟空调发出一次制热 {GOAL} ℃ 请求，等待独立回报",
        action_id=command["action_id"],
    )


def _plan(s):
    task = s["task"]
    scene = inspect(s["site"], s["now"])
    choice = propose(task, scene)
    _log(
        s,
        "plan",
        choice.reason,
        choice=choice.choice,
        snapshot=scene.evidence(),
        candidates=["keep", "ask", "heat"],
        policy="bedroom-rules/1",
        probability=1,
    )
    if choice.choice in ("skip", "comfortable"):
        _finish(s, choice.choice, choice.reason)
        return
    if choice.choice in ("ask_room", "ask_target"):
        task.update(phase=choice.choice, deadline=s["now"] + CONFIRM_TTL)
        return
    task.update(
        phase=choice.choice, plan=asdict(choice.plan), planned_at=s["now"], deadline=choice.plan.expires
    )
    if choice.choice == "confirm":
        _log(s, "ask", f"本次允许主卧制热到 {GOAL} ℃ 吗？60 秒内未答将退出。")
    elif not s["site"]["scenario"]["hold"]:
        _execute(s)


def _begin(s):
    if s["task"] is not None:
        return
    cfg = Scenario(**s["site"]["scenario"])
    s["count"] += 1
    s["task"] = dict(
        id=f"S{s['count']:03}",
        member=cfg.member,
        room=cfg.room,
        phase="starting",
        reason="",
        started_at=s["now"],
        planned_at=None,
        ended_at=None,
        deadline=None,
        plan=None,
        confirmation=None,
        command=None,
        gateway=None,
        device=None,
        ambient=None,
        notice=None,
        events=[],
        profile=cfg.response,
    )
    _log(s, "start", "家人明确开启了洗澡模式")
    _plan(s)


def receive(s, event):
    """Receive one transport observation outside the timed fixture scheduler."""
    if not _record(s, event):
        return False
    _complete(s)
    return True


def _record(s, event):
    if not command_feedback.valid(s, event):
        return False
    t, site = s["task"], s["site"]
    event = event | {"received_at": s["now"]}
    channel, observed = event["kind"], event["observed_at"]
    status = command_feedback.order(t, event)
    if status == "duplicate":
        return False
    if channel == "device":
        event["registry"] = list(event["registry"])
        graph = house(site)
        # Both mode and setpoint come from the same atomic device message.
        for key, value in (("state", event["mode"]), ("temperature", event["setpoint"])):
            identifier = f"{site['entity']}/{key}/{observed}/reply-{len(t['events'])}"
            sample = reading(graph, site["entity"], value, observed, attribute=key, event_id=identifier)
            sample.update(received_at=s["now"], available_at=s["now"])
            site["samples"].append(sample)
    if status != "current":
        t[channel] = None
        source = "空调" if channel == "device" else "红外网关"
        issue = "同一时刻回报冲突" if status == "conflict" else "较早的采样延迟到达"
        _log(
            s,
            "contested",
            source + issue + "，保留未知，等待新采样",
            channel=channel,
            status=status,
            receipt=event,
        )
        return False
    if channel == "gateway":
        t["gateway"] = event
        _log(
            s,
            "gateway",
            "网关仅报告红外已发射，未证明空调执行"
            if event["result"] == "transmitted_only"
            else "网关仅报告输出电平，尚未证明红外发射",
            result=event["result"],
            observed_at=observed,
            receipt=event,
        )
        return True
    ok = event["mode"] == "heat" and event["setpoint"] == t["command"]["setpoint"]
    t["device"] = event | {"matched": ok}
    _log(
        s,
        "device",
        f"空调回报制热 {event['setpoint']} ℃，等待环境核验" if ok else "设备回报与计划不符，不重发",
        receipt=event,
    )
    return True


def _environment(t, scene):
    """Rejoin the latest independent fact at the evaluation cut, never a cached success."""
    if not t or not t["command"]:
        return {"status": "not_requested"}
    cmd = t["command"]
    fact = scene.temperature
    if cmd["plan"]["version"] != scene.graph.version:
        return {"status": "unknown", "reason": "binding_changed"}
    if not fact.valid:
        return {"status": "unknown", "reason": fact.validity}
    independent = [
        e
        for e in fact.evidence
        if e["source_ref"] == THERM
        and e["validity"] == "valid"
        and e["baseline"] is False
        and e["observed_at"] > cmd["sent_at"]
    ]
    if not independent:
        return {"status": "unknown", "reason": "no_independent_sample"}
    cursor = t.get("response_order", {}).get("meter")
    if (
        cursor
        and cursor["status"] != "current"
        and max(e["observed_at"] for e in independent) <= cursor["latest"]
    ):
        return {"status": "unknown", "reason": cursor["status"]}
    reached = scene.lower <= fact.value <= scene.upper
    return {
        "status": "reached" if reached else "outside",
        "at": max(e["observed_at"] for e in independent),
        "value": fact.value,
        "source": THERM,
        "reached": reached,
        "evidence": independent,
    }


def _current_measurement(s, scene):
    t = s["task"]
    report = _environment(t, scene)
    # The historical receipt remains inspectable after its TTL expires.
    if report["status"] in ("reached", "outside") and (
        not t["ambient"]
        or (t["ambient"]["at"], t["ambient"]["value"]) != (report["at"], report["value"])
    ):
        t["ambient"] = report
        _log(
            s,
            "temperature",
            f"独立温度计 {report['value']:g} ℃，" + ("室温已达标" if report["reached"] else "尚未达标"),
            observed_at=report["at"],
        )
    return report


def _complete(s):
    t = s["task"]
    if t["phase"] != "tracking":
        return
    if t["device"] and not t["device"]["matched"]:
        if t["device"]["mode"] == "off":
            _finish(s, "takeover", "空调已关闭，停止本次任务")
        else:
            _finish(s, "mismatch", "设备模式或设定值不符，停止跟踪，不重发")
        return
    scene = inspect(s["site"], s["now"])
    report = _current_measurement(s, scene)
    if (
        report["status"] == "reached"
        and command_feedback.current(t, s["site"], scene)["status"] == "matched"
    ):
        _finish(s, "done", "设备已响应，独立温度计确认室温达标")


def _record_meter(s, event, identifier):
    site, t = s["site"], s["task"]
    status = "current"
    if t["phase"] == "tracking" and t["profile"] == "manual":
        status = command_feedback.order(t, event)
        if status == "duplicate":
            return False
    sample = reading(house(site), TEMP, event["value"], event["observed_at"], event_id=identifier)
    sample.update(received_at=s["now"], available_at=s["now"])
    site["samples"].append(sample)
    return status == "current"


def _ambient(s, value, *, injected=False):
    t, site, now = s["task"], s["site"], s["now"]
    if type(value) not in (int, float) or not 5 <= value <= 40:
        raise ValueError("温度超出模拟范围")
    identifier = f"{TEMP}/injected/{now}" if injected else None
    _record_meter(s, dict(kind="meter", value=value, observed_at=now), identifier)
    if t["phase"] != "tracking":
        _log(s, "temperature", f"独立温度计新读数 {value:g} ℃")
    elif injected:
        scene = inspect(site, now)
        if scene.temperature.validity == "conflict":
            _log(
                s,
                "temperature_conflict",
                "同一时刻的独立测温不一致，等待新采样。",
                snapshot=scene.evidence(),
            )


def _probe(s, channel, pattern):
    t, now = s["task"], s["now"]
    arrivals = []
    for i, packet in enumerate(response_probe.pair(s["site"], t["command"], channel, pattern, now)):
        if channel == "meter":
            accepted = _record_meter(s, packet, f"{TEMP}/pair/{now}/{i}")
        else:
            accepted = _record(s, packet)
        arrivals.append(packet | dict(received_at=now, accepted=accepted))
    order = t["response_order"][channel]["status"]
    _log(
        s,
        "probe",
        response_probe.CHANNELS[channel] + " · " + response_probe.PATTERNS[pattern],
        channel=channel,
        pattern=pattern,
        arrivals=arrivals,
        status=order,
    )


def _telemetry(s):
    """Periodic lab sensor publications are separate from command acknowledgements."""
    site, task, now = s["site"], s["task"], s["now"]
    graph = house(site)
    if site["scenario"]["occupancy"] == "empty":
        site["samples"].append(reading(graph, MOVEMENT, False, now))
    # Only the two normally connected climate fixtures publish periodic state.
    if task["profile"] in ("normal", "cold") and (task["device"] or {}).get("matched"):
        for attr, value in (
            ("state", task["device"]["mode"]),
            ("temperature", task["device"]["setpoint"]),
        ):
            site["samples"].append(reading(graph, site["entity"], value, now, attribute=attr))


def _schedule(t, site):
    if t["phase"] != "tracking":
        return []
    start = t["command"]["sent_at"]
    end = t["deadline"]
    profile = t["profile"]
    out = []
    if profile in ("normal", "cold", "ir_only", "wrong"):
        out.append((start + 2, "ir", None))
    if profile in ("normal", "cold", "wrong"):
        out.append((start + 5, "wrong" if profile == "wrong" else "report", None))
    if profile in ("normal", "cold", "temperature_only"):
        # Simulated thermometer has its own channel. Temperature-only explicitly
        # models a different source of heat and a lost appliance report.
        temp = site["scenario"]["temperature"]
        for i in range(1, (end - start) // 60 + 1):
            v = temp if profile == "cold" else temp + (GOAL - temp) * min(i / 18, 1)
            out.append((start + i * 60, "reading", round(v, 1)))
    return out


def _due(s):
    t = s["task"]
    if t["phase"] in ("ask_room", "ask_target", "confirm", "ready"):
        _finish(s, "expired", "等待超时，本次退出，不补发指令")
    elif t["phase"] == "tracking":
        scene = inspect(s["site"], s["now"])
        result = _current_measurement(s, scene)
        observed = command_feedback.current(t, s["site"], scene)
        device = "设备已响应" if observed["status"] == "matched" else "设备响应未知"
        if (t["device"] or {}).get("matched") and observed["status"] != "matched":
            device = "设备曾回报，当前模式或设定值未确认"
        environment = {"reached": "室温已达标", "outside": "室温未达标", "unknown": "室温结果未知"}[
            result["status"]
        ]
        message = f"{device}，{environment}。跟踪到期，不重试。"
        if result["status"] != "reached":
            t["notice"] = {
                "at": s["now"],
                "text": message,
                "channel": "local_record",
                "delivered": False,
            }
            _log(s, "notice", "已在本机记录一次到期提醒")
        _finish(s, "timeout", message)


def _presence(s, action):
    site, t, now = s["site"], s["task"], s["now"]
    occupied = {"enter": True, "leave": False, "lost": None}[action]
    site["samples"].append(
        reading(house(site), MOVEMENT, occupied, now, event_id=f"{MOVEMENT}/injected/{now}")
    )
    _log(s, "occupancy", {"enter": "家人进入主卧", "leave": "主卧无人", "lost": "占用读数缺测"}[action])
    if t["phase"] == "tracking" and occupied is not False:
        _finish(s, "blocked", "无法继续确认无人，停止本次跟踪，不追加指令")


def _advance(s, seconds, injection=None):
    if type(seconds) is not int or not 1 <= seconds <= 7200:
        raise ValueError("请以秒推进模拟时钟")
    t = s["task"]
    if not t or t["ended_at"] is not None:
        return
    target = min(s["now"] + seconds, t["deadline"])
    timeline = {}
    for at, kind, value in _schedule(t, s["site"]):
        if s["now"] < at <= target:
            timeline.setdefault(at, []).append((kind, value))
    if injection is not None:
        timeline.setdefault(target, []).append(injection)
    # A synthetic user intervention and scheduled samples in the same tick
    # share a visibility cut. Never decide success between them.
    for at in sorted(timeline):
        s["now"] = at
        if t["phase"] != "tracking" and at >= t["deadline"]:
            _due(s)
            return
        for kind, value in timeline[at]:
            if kind == "reading":
                _telemetry(s)
                _ambient(s, value)
            elif kind == "meter":
                _ambient(s, value, injected=True)
            elif kind in ("enter", "leave", "lost"):
                _presence(s, kind)
            elif kind == "probe":
                _probe(s, *value)
            else:
                _record(s, response_probe.reply(s["site"], t["command"], kind, at))
            if t["ended_at"] is not None:
                return
        _complete(s)
        if t["ended_at"] is not None:
            return
    s["now"] = target
    if target >= t["deadline"]:
        _due(s)


def advance(s, seconds):
    _advance(s, seconds)


def interrupt(s, reason="服务重新启动，旧任务已结束，不补发、不重放"):
    t = s["task"]
    s["speed"] = 0
    if t and t["phase"] in ACTIVE:
        _finish(s, "interrupted", reason)
        return True
    return False


def _reset_scene(s, cfg):
    s["site"] = setup(cfg, s["now"], s["site"]["version"] + 1)
    s["lock"]["paused"] = cfg.paused


def _next(s):
    t = s["task"]
    if not t or t["phase"] in ACTIVE:
        raise ValueError("请先结束本次任务")
    s["history"] = [t] + s["history"][:11]
    s["task"] = None
    s["now"] += 60
    _reset_scene(s, Scenario(**s["site"]["scenario"]))
    # Retain stopped episode IDs across refreshes. No replay endpoint exists.
    s["lock"]["stopped"] = s["lock"]["stopped"][-32:]
    s["lock"]["sent"] = s["lock"]["sent"][-32:]


def _disagreement(s):
    """An isolated fixture reports opposite values for one presence sample."""
    t, site = s["task"], s["site"]
    advance(s, 1)
    if t["ended_at"] is not None:
        return
    graph = house(site)
    when = s["now"]
    site["samples"].append(reading(graph, MOVEMENT, True, when))
    _log(s, "occupancy", "主卧探头报告有人")
    advance(s, 1)
    if t["ended_at"] is not None:
        return
    delayed = reading(graph, MOVEMENT, False, when, event_id=f"{MOVEMENT}/late/{when}")
    delayed.update(received_at=s["now"], available_at=s["now"])
    site["samples"].append(delayed)
    _log(
        s,
        "occupancy",
        "同一探头在相同采样时刻给出了相反读数。当前占用未知，不满足制热条件。",
        snapshot=inspect(site, s["now"]).evidence(),
    )


def _change(s, action, value):
    t, site = s["task"], s["site"]
    if action == "pause":
        site["paused"] = s["lock"]["paused"] = site["scenario"]["paused"] = True
        _finish(s, "paused", "设备自动化已暂停，本次任务结束")
    elif action == "takeover":
        if house(site).lookup(site["entity"]):
            s["now"] += 1
            site["samples"].append(reading(house(site), site["entity"], "off", s["now"]))
        _finish(s, "takeover", "家人已手动关机，停止本次任务，不再开机")
    elif action == "cancel":
        _finish(
            s, "cancelled", "本次已取消，原设置保留" + ("。此前的指令无法撤回" if t["command"] else "")
        )
    elif action == "revoke":
        site["permit"]["mode"] = site["scenario"]["permission"] = "observe"
        site["permit"]["revision"] += 1
        _finish(s, "blocked", "授权已撤销，停止本次任务")
    elif action in ("swap", "rename"):
        old = site["device_id"]
        site["version"] += 1
        if action == "swap":
            site["device_id"] = "ha/ac-02"
            site["scenario"]["permission"] = "observe"
            reason = "已换机，新设备不继承旧授权"
        else:
            site["entity"] = "climate.master_renamed"
            reason = "空调地址已变，注册身份未变，请按新绑定复核"
        _log(s, action, reason, previous=old, current=site["device_id"], version=site["version"])
        _finish(s, "blocked", reason)
    elif action == "offline":
        site["online"] = False
        _finish(s, "blocked", "空调已离线，停止跟踪，不补发指令")
    elif action in ("enter", "leave", "meter", "lost"):
        _advance(s, 1, (action, value))


def act(s, action, payload=None):
    """Reduce a UI action under a transaction. The caller checks session and revision."""
    if not isinstance(action, str):
        raise ValueError("操作无效")
    p = {} if payload is None else payload
    if not isinstance(p, dict):
        raise ValueError("参数须为对象")
    # A transition and its UI clock change must commit together. A delayed
    # network reply may otherwise try to restart a task after a takeover.
    auto = p.get("autoplay", False)
    if action != "configure":
        fields = {
            "advance": "seconds",
            "meter": "value",
            "speed": "value",
            "choose": "room",
            "select": "node",
            "confirm": "member",
        }
        allowed = {"task"}
        if action == "probe":
            allowed.update(("channel", "pattern"))
        if action in fields:
            allowed.add(fields[action])
        if action in ("start", "confirm", "choose", "select", "execute"):
            allowed.add("autoplay")
        if type(auto) is not bool or set(p) - allowed:
            raise ValueError("操作包含不支持的参数")
        if "task" in p and p["task"] != (s["task"] or {}).get("id"):
            raise ValueError("操作不属于本次任务")
    duplicate = action == "start" and s["task"] is not None
    _transition(s, action, p)
    if auto and not duplicate:
        task = s["task"]
        phase = task["phase"]
        if phase in ("ask_room", "ask_target", "confirm"):
            s["speed"] = 1
        elif phase == "tracking" and task["profile"] != "manual":
            s["speed"] = 60
        else:
            s["speed"] = 0


def _transition(s, action, p):
    t = s["task"]
    site = s["site"]
    if action == "configure":
        if t is not None:
            raise ValueError("请先进入下一次场景")
        try:
            cfg = Scenario(**(site["scenario"] | p))
        except TypeError as exc:
            raise ValueError("场景参数无效") from exc
        _reset_scene(s, cfg)
        return
    if action == "start":
        _begin(s)
        return
    if action == "reboot":
        interrupt(s)
        return
    if not t or p.get("task") != t["id"]:
        raise ValueError("操作不属于本次任务")
    if action == "next":
        _next(s)
        return
    if t["phase"] not in ACTIVE:
        raise ValueError("任务已结束")
    if action == "advance":
        advance(s, p.get("seconds"))
    elif action == "speed":
        speed = p.get("value")
        if type(speed) is not int or speed not in (0, 1, 5, 30, 60, 120):
            raise ValueError("模拟倍速无效")
        s["speed"] = speed
    elif action in (
        "cancel",
        "takeover",
        "pause",
        "swap",
        "rename",
        "revoke",
        "offline",
        "enter",
        "leave",
        "meter",
        "lost",
    ):
        _change(s, action, p.get("value"))
    elif action == "disagree" and t["phase"] in ("confirm", "ready"):
        _disagreement(s)
    elif action == "choose" and t["phase"] == "ask_room" and p.get("room") == MASTER:
        t["room"] = MASTER
        _log(s, "answer", "家人指定本次准备主卧")
        _plan(s)
    elif action == "select" and t["phase"] == "ask_target" and p.get("node") in (AC, "ha/other"):
        t["selection"] = p["node"]
        _log(s, "answer", "家人指定了本次空调", node=p["node"])
        _plan(s)
    elif action == "confirm" and t["phase"] == "confirm":
        if p.get("member") != t["member"] or s["now"] >= t["deadline"]:
            raise ValueError("确认者或确认时间无效")
        plan = t["plan"]
        t["confirmation"] = {
            "by": t["member"],
            "task": t["id"],
            "version": plan["version"],
            "revision": plan["grant_revision"],
            "at": s["now"],
        }
        _log(s, "answer", "仅同意本次制热，重新检查现场")
        t["phase"] = "ready"
        if not site["scenario"]["hold"]:
            _execute(s)
    elif action == "execute" and t["phase"] == "ready":
        _execute(s)
    elif action == "probe" and t["phase"] == "tracking" and t["profile"] == "manual":
        choice = response_probe.validate(t, s["now"], p)
        _advance(s, response_probe.STEP, ("probe", choice))
    elif (
        action in ("ir", "level", "report", "wrong")
        and t["phase"] == "tracking"
        and t["profile"] == "manual"
    ):
        _advance(s, 1, (action, None))
    else:
        raise ValueError("当前阶段不允许此操作")


def view(s):
    t = s["task"]
    scene = inspect(s["site"], s["now"])
    return {
        "now": s["now"],
        "task": t,
        "history": [
            {k: item[k] for k in ("id", "phase", "started_at", "ended_at", "reason")}
            for item in s["history"]
        ],
        "scenario": s["site"]["scenario"],
        "speed": s["speed"],
        "evidence": scene.evidence(),
        "environment": _environment(t, scene),
        "device_state": command_feedback.current(t, s["site"], scene),
        "active": bool(t and t["phase"] in ACTIVE),
    }
