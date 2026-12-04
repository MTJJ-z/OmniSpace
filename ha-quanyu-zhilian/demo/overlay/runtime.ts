import type { LogbookEntry, LogbookStreamMessage } from "../../../../src/data/logbook";
import type { MockBaseEntity } from "../../../../src/fake_data/entities/base-entity";
import type { MockHomeAssistant } from "../../../../src/fake_data/provide_hass";
import { DEVICE_LINKS, gatewayEntity } from "./device-links";
import { demoAutomations, selectedDemo, selectedDemoConfig } from "../demo-configs";

export const DOOR = "binary_sensor.qyzl_entrance_door";
export const GATEWAY = "binary_sensor.qyzl_cyd_01_online";
export const DOOR_BUTTON = "button.qyzl_simulate_door";
export const GATEWAY_BUTTON = "button.qyzl_simulate_gateway";
export const IR = "button.qyzl_ir_power";
export const RESULT = "sensor.qyzl_last_command";
const RULE = "automation.qyzl_arrive_home";
const WAN = "binary_sensor.qyzl_wan_online";
const WAN_BUTTON = "button.qyzl_simulate_wan";
const IR_ACCEPTANCE = "sensor.qyzl_ir_acceptance";
const IR_CONFIRM = "button.qyzl_confirm_ir";
const TRACE = "sensor.qyzl_dispatch_trace";
type Step = { label: string; detail: string; status: "running" | "done" | "blocked"; gateway?: string; entity?: string };
const showStep = () => new Promise<void>((resolve) => setTimeout(resolve, 400));

// Extend only the marked demo entities. The upstream service dispatcher and its
// existing entities, including original automations, keep their own handlers.
export const wireQuanyu = (hass: MockHomeAssistant) => {
  const entities = hass.mockEntities as Record<string, MockBaseEntity>;
  const report = (state: string) => {
    entities[RESULT].update({ state });
    addActivity({ when: Date.now() / 1000, entity_id: RESULT, state });
  };
  const trace = entities[TRACE];
  const baseTraceState = trace.toState.bind(trace);
  // Generic mock sensors publish only standard attributes. Expose the structured
  // dispatch receipt on this entity so every HA view sees the same snapshot.
  trace.toState = () => {
    const state = baseTraceState();
    return { ...state, attributes: { ...state.attributes, title: trace.attributes.title, steps: trace.attributes.steps } };
  };
  const setTrace = (title: string, steps: Step[], state = "running") =>
    entities[TRACE].update({ state, attributes: { friendly_name: "全域动作链路", title, steps: steps.map((step) => ({ ...step })) } });
  let activeRun = false;
  const wanOnline = () => entities[WAN].state === "on";
  const gatewayOnline = () => entities[GATEWAY].state === "on";
  const wrap = (
    id: string,
    action: (domain: string, service: string, data: Record<string, unknown>) => Promise<boolean> | boolean
  ) => {
    const entity = entities[id];
    const handle = entity.handleService.bind(entity);
    entity.handleService = async (domain, service, data) => {
      if (!(await action(domain, service, data))) {
        await handle(domain, service, data);
      }
    };
  };
  for (const link of DEVICE_LINKS) {
    for (const id of link.entities.filter((id) => /^(light|climate|cover)\./.test(id))) {
      const entity = entities[id];
      const handle = entity.handleService.bind(entity);
      entity.handleService = async (domain, service, data) => {
        const steps: Step[] = [{ label: `HA 调用 · ${entity.attributes.friendly_name}`, detail: `${domain}.${service}`, status: "done", entity: id }];
        if (entities[gatewayEntity(link.gateway)].state !== "on") {
          const detail = `CYD-${link.gateway} 离线，动作未下发`;
          steps.push({ label: `CYD-${link.gateway} · 拦截`, detail, status: "blocked", gateway: link.gateway, entity: id });
          if (!activeRun) setTrace("手动控制", steps, "blocked");
          report(detail);
          throw new Error(detail);
        }
        await handle(domain, service, data);
        const detail = `${link.protocol} · ${entity.domain === "cover" ? "已接收指令，等待最终位置" : "状态已回传"}（模拟）`;
        steps.push({ label: `CYD-${link.gateway} · 回执`, detail, status: "done", gateway: link.gateway, entity: id });
        if (!activeRun) setTrace("手动控制", steps, "done");
        report(`${entity.attributes.friendly_name} · ${detail}`);
      };
    }
  }
  for (const id of [RULE, "automation.qyzl_night_mode"]) {
    wrap(id, async (domain, service, data) => {
      if (domain !== "automation" || service !== "trigger") return false;
      const definition = demoAutomations(selectedDemo, await selectedDemoConfig)
        .find((item) => item.entityId === id);
      if (!definition) return false;
      // Deliberately scope execution to the entity actions advertised here.
      // The demo does not implement the full Home Assistant automation engine.
      const allowed = ["light.turn_on", "light.turn_off", "light.toggle", "climate.set_temperature", "cover.close_cover"];
      if (activeRun) throw new Error("已有联动正在执行");
      const title = definition.config.alias;
      const steps: Step[] = data.qyzl_trigger === "door" ? [
        { label: "玄关门磁 → CYD-04", detail: "Zigbee 门磁上报开门，本地链路同步到 HA 实体", status: "done", gateway: "04", entity: DOOR },
      ] : [];
      steps.push({ label: "HA 编排", detail: [data.qyzl_trigger === "door" ? "匹配开门触发器" : "手动运行自动化", wanOnline() ? "走本地链路" : "外网已断开，通过局域网调度"].join(" · "), status: "done", entity: id });
      activeRun = true;
      setTrace(title, steps);
      let executed = 0;
      let blocked = 0;
      try {
        for (const step of [definition.config.actions].flat()) {
          if (!("action" in step) || typeof step.action !== "string" || !allowed.includes(step.action) || !("target" in step)) {
            throw new Error("演示仅支持此处列出的实体动作");
          }
          const target = step.target && typeof step.target === "object" && "entity_id" in step.target ? step.target.entity_id : undefined;
          if (typeof target !== "string" || !target.split(".")[1]?.startsWith("qyzl_") || !entities[target]) {
            throw new Error("动作目标须为有效的全域智联演示实体");
          }
          const [targetDomain, targetService] = step.action.split(".");
          const link = DEVICE_LINKS.find(({ entities: linked }) => linked.includes(target));
          if (!link) throw new Error("动作目标未绑定空间网关");
          const actionData = ("data" in step && step.data && typeof step.data === "object") ? step.data : {};
          const parameters = Object.entries(actionData).map(([key, value]) => `${key}=${value}`).join(" · ");
          const entry: Step = { label: `CYD-${link.gateway} → ${link.name}`, detail: `${step.action}${parameters ? ` · ${parameters}` : ""}`, status: "running", gateway: link.gateway, entity: target };
          steps.push(entry);
          setTrace(title, steps);
          await showStep();
          try {
            await entities[target].handleService(targetDomain, targetService, actionData);
            entry.status = "done";
            entry.detail += targetDomain === "cover" ? " · 指令已接收" : " · 状态已回传";
            executed += 1;
          } catch (error) {
            if (!step.continue_on_error) throw error;
            entry.status = "blocked";
            entry.detail += ` · ${error instanceof Error ? error.message : String(error)} · 继续下一步`;
            blocked += 1;
          }
          setTrace(title, steps);
        }
        entities[id].update({ attributes: { last_triggered: new Date().toISOString() } });
        const result = blocked ? (executed ? "partial" : "blocked") : "done";
        setTrace(title, steps, result);
        report(`${title} · 已回执 ${executed} 项${blocked ? `，拦截 ${blocked} 项` : ""}${wanOnline() ? "" : " · 外网断开期间"}`);
      } catch (error) {
        const detail = error instanceof Error ? error.message : String(error);
        const failed = steps.at(-1);
        if (failed?.status === "running") {
          failed.status = "blocked";
          failed.detail += ` · ${detail}`;
        } else {
          steps.push({ label: "HA 停止调度", detail, status: "blocked" });
        }
        setTrace(title, steps, "blocked");
        report(`${title} · 已完成 ${executed} 步，${detail}`);
        throw error;
      } finally {
        activeRun = false;
      }
      return true;
    });
  }
  wrap(DOOR_BUTTON, async (_domain, service) => {
    if (service !== "press") return false;
    const opened = entities[DOOR].state !== "on";
    entities[DOOR].update({ state: opened ? "on" : "off" });
    entities[DOOR_BUTTON].update({ state: new Date().toISOString() });
    if (!opened) {
      if (!activeRun) setTrace("玄关关门", [
        { label: "玄关门磁 → CYD-04", detail: "门磁状态已同步到 HA · 仅开门触发回家联动", status: "done", gateway: "04", entity: DOOR },
      ], "done");
      report("玄关门已关 · 门磁上报");
      return true;
    }
    const rule = demoAutomations(selectedDemo, await selectedDemoConfig)
      .find((item) => item.entityId === RULE);
    const matches = rule && [rule.config.triggers].flat().some((trigger) =>
      "entity_id" in trigger && trigger.trigger === "state" &&
      [trigger.entity_id].flat().includes(DOOR) && "to" in trigger && trigger.to === "on"
    );
    if (entities[RULE].state === "on" && matches && !rule?.config.conditions) {
      await entities[RULE].handleService("automation", "trigger", { qyzl_trigger: "door" });
    } else {
      if (!activeRun) setTrace("玄关开门", [
        { label: "玄关门磁 → CYD-04", detail: "门磁状态已同步到 HA", status: "done", gateway: "04", entity: DOOR },
        { label: "HA 触发判断", detail: "回家联动未启用，或当前规则与开门事件不匹配", status: "blocked", entity: RULE },
      ], "blocked");
      report("玄关门已开 · 未触发回家联动");
    }
    return true;
  });
  wrap(GATEWAY_BUTTON, (_domain, service) => {
    if (service !== "press") return false;
    const online = !gatewayOnline();
    entities[GATEWAY].update({ state: online ? "on" : "off" });
    entities["sensor.qyzl_cyd_01_rssi"].update({ state: online ? "-48" : "unavailable" });
    entities[GATEWAY_BUTTON].update({ state: new Date().toISOString() });
    if (!activeRun) setTrace("客厅链路诊断", [{
      label: online ? "CYD-01 已恢复" : "CYD-01 离线",
      detail: online ? "可以重新下发控制" : "HA 停止向此网关下发控制，已拦截的指令不会补发",
      status: online ? "done" : "blocked", gateway: "01", entity: GATEWAY,
    }], online ? "done" : "blocked");
    report(online ? "CYD-01 已恢复 · 可接收动作" : "CYD-01 离线 · 该网关动作暂停");
    return true;
  });
  wrap(WAN_BUTTON, (_domain, service) => {
    if (service !== "press") return false;
    const connected = !wanOnline();
    entities[WAN].update({ state: connected ? "on" : "off" });
    entities[WAN_BUTTON].update({ state: new Date().toISOString() });
    const state = connected ? "外网已恢复" : "外网已断开";
    if (!activeRun) setTrace("本地运行", [
      { label: state, detail: "模拟公网连接变化，现场局域网保持可用", status: "done", entity: WAN },
      { label: "HA ↔ CYD", detail: "可继续触发房间联动，查看网关回传", status: "done" },
    ], "done");
    report(`${state}（模拟）· 本地控制链路独立运行`);
    return true;
  });
  wrap(IR, async (_domain, service) => {
    if (service !== "press") return false;
    const title = "存量电视 · 红外试发";
    const steps: Step[] = [
      { label: "HA 调用 · 电视红外电源键", detail: "通过已配置的电源码发送指令", status: "done", entity: IR },
      { label: "CYD-01 → 红外发射器", detail: "等待网关回执", status: "running", gateway: "01", entity: IR },
    ];
    if (!activeRun) setTrace(title, steps);
    await showStep();
    if (!gatewayOnline()) {
      steps[1] = { ...steps[1], detail: "网关离线，红外指令未下发", status: "blocked" };
      if (!activeRun) setTrace(title, steps, "blocked");
      report("红外发送已拦截 · CYD-01 离线");
      throw new Error("CYD-01 离线，红外动作未下发");
    }
    entities[IR].update({ state: new Date().toISOString() });
    entities[IR_ACCEPTANCE].update({ state: "待现场确认" });
    steps[1] = { ...steps[1], detail: "网关仅确认发射，电视状态未知", status: "done" };
    if (!activeRun) setTrace(title, steps, "done");
    report("红外已发射（模拟）· 电视状态未知");
    return true;
  });
  wrap(IR_CONFIRM, (_domain, service) => {
    if (service !== "press") return false;
    if (entities[IR_ACCEPTANCE].state !== "待现场确认") {
      throw new Error("请先试发红外指令，再记录现场验收");
    }
    entities[IR_CONFIRM].update({ state: new Date().toISOString() });
    entities[IR_ACCEPTANCE].update({ state: "人工已确认" });
    if (!activeRun) setTrace("存量电视 · 验收", [
      { label: "CYD-01 · 发射已确认", detail: "网关返回上一次试发回执", status: "done", gateway: "01", entity: IR },
      { label: "现场人员确认（模拟）", detail: "记录设备有响应，电视实时状态仍未知", status: "done", entity: IR_ACCEPTANCE },
    ], "done");
    report("存量电视 · 已记录人工验收（模拟）");
    return true;
  });
};


type Filter = { entity_ids?: string[]; device_ids?: string[]; start_time?: string; end_time?: string; context_id?: string };
const activity: LogbookEntry[] = [];
const observers = new Set<(entry: LogbookEntry) => void>();

const addActivity = (entry: LogbookEntry) => {
  activity.push(entry);
  if (activity.length > 100) activity.shift();
  observers.forEach((observer) => observer(entry));
};

export const mockQuanyuActivity = (hass: MockHomeAssistant) => {
  const matches = (filter: Filter, entry: LogbookEntry, current: MockHomeAssistant) => {
    if (filter.context_id && filter.context_id !== entry.context_id) return false;
    const device = entry.entity_id ? current.entities[entry.entity_id]?.device_id : undefined;
    return (!filter.entity_ids?.length && !filter.device_ids?.length) ||
      (entry.entity_id && filter.entity_ids?.includes(entry.entity_id)) ||
      (device && filter.device_ids?.includes(device));
  };
  const history = (filter: Filter, current: MockHomeAssistant) => activity.filter((entry) =>
    matches(filter, entry, current) &&
    (!filter.start_time || entry.when >= Date.parse(filter.start_time) / 1000) &&
    (!filter.end_time || entry.when <= Date.parse(filter.end_time) / 1000)
  );
  // The native logbook asks for Core trace mappings. Demo receipts live on
  // the dispatch sensor and do not have a corresponding Core trace.
  hass.mockWS("trace/contexts", () => ({}));
  hass.mockWS("logbook/get_events", history);
  hass.mockWS("logbook/event_stream", (filter: Filter, current, callback?: (value: LogbookStreamMessage) => void) => {
    callback?.({ events: history(filter, current), partial: false });
    const observe = (entry: LogbookEntry) => {
      if (matches(filter, entry, current)) callback?.({ events: [entry] });
    };
    observers.add(observe);
    return () => observers.delete(observe);
  });
};


