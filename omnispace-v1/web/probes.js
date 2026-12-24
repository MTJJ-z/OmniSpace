import { esc, icon, time, jsonBlock } from "./common.js"

const channels = { device: "空调", meter: "独立温度计", gateway: "红外网关" }
const patterns = { conflict: "同刻冲突", late: "旧样本后到", ordered: "顺序到达", echo: "重复回报" }
const causes = {
  missing: "尚无设备回报",
  conflict: "同刻冲突",
  late: "旧样本后到",
  stale: "读数过期",
  partial: "两项采样时间不同",
  binding_changed: "绑定或权限已变更",
  unverified: "回报无法核实",
  no_independent_sample: "尚无新测温",
  invalid: "读数无效",
  unsampled: "无采样时刻",
  assumed: "仅推定",
}
const describe = (reason) => causes[reason] || "缺少有效读数"
export const uncertain = (reason) => reason === "late" || reason === "conflict"
export const shortReason = (reason) => (reason === "late" ? "乱序" : reason === "conflict" ? "冲突" : "未知")
export function liveClaim(s) {
  const live = s.device_state
  if (live.status === "matched") return `制热 ${live.setpoint} ℃`
  if (live.status === "mismatch") return "与计划不符"
  if (uncertain(live.reason)) return shortReason(live.reason) + " · 响应未知"
  return s.task?.device ? (live.reason === "stale" ? "过期 · 响应未知" : "当前响应未知") : "设备响应未知"
}
export function deviceDetail(s, read) {
  if (!s.task?.command) return ""
  const current = s.device_state,
    receipt = s.task.device,
    matched = current.status === "matched"
  const historical = receipt && !matched && current.status !== "mismatch"
  return (
    read("模式与设定值", current.status === "unknown" ? describe(current.reason) : liveClaim(s)) +
    (current.at ? read("联合采样", time(current.at)) : "") +
    (receipt
      ? read("设备回报采样 / 到达", time(receipt.observed_at) + " / " + time(receipt.received_at))
      : "") +
    (historical
      ? `<p class="note">曾收到${receipt.matched ? "符合计划的" : "不同的"}回报。需要两项仍然有效且采样时刻一致，才能与独立温度合并判断。</p>`
      : "") +
    (current.evidence
      ? `<details><summary>核对当前两项读数</summary>${jsonBlock(current.evidence)}</details>`
      : "")
  )
}

export function guide(s) {
  if (location.hash !== "#bedroom/probe") return ""
  const t = s.task,
    c = s.scenario
  const manual = c.response === "manual"
  if (t?.profile === "manual" && t.command) return ""
  let tip = "在下方选择逐次确认或授权自动，再亲自开启洗澡模式。建议保留主卧 22 ℃、无人。"
  let action = ""
  if (t) {
    tip = s.active
      ? t.profile === "manual"
        ? "先完成本次房间、设备与授权确认。"
        : "当前任务继续按原设置运行。结束后点「准备下一次」再试。"
      : "选择「准备下一次」，检查现场与授权后重试。"
  } else if (!manual) {
    tip = "同一秒收到两份相反的回报，任务会怎么判？切换反馈方式，不会修改授权或发令。"
    action = '<button class="outline" data-probe-setup>切换到手动回报</button>'
  }
  return `<div class="probeGuide">${icon("wave", 23)}<div><b>回报顺序实验</b><p>${tip}</p></div>${action}</div>`
}
function value(row) {
  if (row.kind === "gateway") return row.result === "transmitted_only" ? "红外已发射" : "仅输出电平"
  return (row.kind === "device" ? "制热 " : "") + (row.value ?? row.setpoint) + " ℃"
}
export function arrivalTable(event) {
  const rows = event.arrivals
    .map(
      (r, i) =>
        `<tr><th scope="row">${i + 1}</th><td>${esc(value(r))}</td><td>${time(r.observed_at)}</td><td>${time(r.received_at)}</td></tr>`,
    )
    .join("")
  return `<table class="arrivals"><thead><tr><th scope="col">序</th><th scope="col">回报</th><th scope="col">采样</th><th scope="col">到达</th></tr></thead><tbody>${rows}</tbody></table>`
}
export function resultText(row) {
  if (row.status === "conflict") return "同一采样时刻出现两种值，这批回报无法确认结果。"
  if (row.status === "late") return "旧样本最后到达。保留两份原始记录，本批结果未知。"
  if (row.pattern === "echo") return "两份采样和值都相同，重复回报不增加证据。"
  return "同批按时间先后到达，采用更新的回报。"
}
export function trail(event) {
  return `<div class="probeTrail"><b>${channels[event.channel]} · ${patterns[event.pattern]}</b>${arrivalTable(event)}<p>${resultText(event)}</p></div>`
}
function proofNow(s) {
  const d = s.device_state,
    e = s.environment,
    g = s.task.gateway
  const facts = [
    ["空调", d.status === "matched", d.at, d.status === "unknown" ? describe(d.reason) : liveClaim(s)],
    [
      "测温",
      e.status === "reached",
      e.at,
      e.status === "unknown" ? describe(e.reason) : e.value + " ℃ · " + (e.reached ? "达标" : "未达标"),
    ],
    [
      "网关",
      g?.result === "transmitted_only",
      g?.observed_at,
      g ? value(g) : causes[s.task.response_order?.gateway?.status] || "发射未知",
    ],
  ]
  return facts
    .map(
      ([name, ok, at, label]) =>
        `<span class="probeFact ${ok ? "known" : ""}">${icon(ok ? "check" : "clock", 15)}${name} · ${esc(label)}${at ? `<small>${time(at)}</small>` : ""}</span>`,
    )
    .join("")
}
function advice(s, last) {
  const d = s.device_state,
    e = s.environment,
    t = s.task
  if (!s.active) return t.reason
  if (d.status === "matched" && e.status === "outside") return "空调已回报，室温仍在舒适区外。等待新的温度。"
  if (d.status === "matched") return "还需有效的独立测温。试试下方的「测温 26 ℃」。"
  if (e.status === "reached") return "室温达标，空调仍待核实。试试「设备回报 26 ℃」。"
  if (last?.channel === "gateway") return "网关回执只说明发射情况。还需设备回报和独立测温。"
  return "合并判断需要两项证据，空调模式和设定值一起回报，独立温度计确认室温。"
}

function choices(chosen, remaining) {
  const disabled = remaining < 2
  const options = Object.entries(channels)
    .map(([key, label]) => `<option value="${key}" ${chosen === key ? "selected" : ""}>${label}</option>`)
    .join("")
  const buttons = Object.entries(patterns)
    .map(
      ([key, label]) =>
        `<button data-arrival="${key}" ${disabled ? "disabled" : ""}>${label}${icon("next", 16)}</button>`,
    )
    .join("")
  return `<div class="pairPick"><label for="pairSource">回报来源</label><select id="pairSource" name="pairSource" ${disabled ? "disabled" : ""}>${options}</select></div>
    <div class="pairButtons">${buttons}</div><p>${disabled ? "不足两秒，已停止成组模拟。" : "每次加入两份回报，时钟前进 2 秒。不会再次发令。"}</p>`
}
export function probePanel(s, selected) {
  const t = s.task
  if (t?.profile !== "manual" || !t.command) return ""
  const last = t.events.findLast((r) => r.kind === "probe")
  if (!last && !s.active) return ""
  const channel = selected ?? last?.channel ?? "device"
  const remain = t.deadline - s.now
  const fresh = [
    ["report", "设备回报 26 ℃"],
    ["meter", "测温 26 ℃"],
    ["ir", "发射回执"],
    ["age", "推进 120 秒"],
  ]
    .map(
      ([key, label]) =>
        `<button data-fresh="${key}" ${key === "age" && remain < 120 ? "disabled" : ""}>${label}</button>`,
    )
    .join("")
  return `<div class="card probePanel">
    <div class="row"><h2 tabindex="-1" id="probeTitle">回报顺序实验</h2><span>${icon("clock", 16)} ${time(s.now)}</span></div>
    <div class="pairGrid ${s.active ? "" : "ended"}">
      ${s.active ? `<section>${choices(channel, remain)}</section>` : ""}
      <div class="pairLast" aria-live="polite">${last ? trail(last) : `<div class="pairBlank">${icon("wave", 28)}<b>试试「同刻冲突」</b><p>两份相反的回报在同一秒到达，系统能把哪一份当作证据？</p></div>`}</div>
    </div>
    <div class="probeFacts">${proofNow(s)}</div>
    <p role="status" class="probeNext">${esc(advice(s, last))}</p>
    ${s.active ? `<div class="probeFresh">${fresh}</div>` : ""}
    <a class="coreLink" href="#lab/bed/feedback">${icon("lab", 17)}对照隔离 HA 回报实验 ${icon("right", 15)}</a>
  </div>`
}
