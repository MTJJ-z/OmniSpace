import {
  $,
  $$,
  time,
  icon,
  tool,
  esc,
  sheet,
  close,
  discardSheet,
  toast,
  jsonBlock,
  request,
} from "./common.js"
import { mountScene, readouts } from "./scene.js"
import { uncertain, shortReason, liveClaim, deviceDetail, guide, probePanel, trail } from "./probes.js"

const phaseLabels = {
  tracking: "跟踪中",
  blocked: "已停止",
  confirm: "等待确认",
  ask_room: "需要指定房间",
  ask_target: "需要指定空调",
  ready: "待执行器复核",
  done: "已达标",
  comfortable: "室温合适",
  cancelled: "本次取消",
  takeover: "手动接管",
  skip: "保持现状",
  paused: "已暂停",
  mismatch: "回报不符",
  expired: "已过期",
  timeout: "跟踪到期",
  interrupted: "重启后已停止",
}
const powers = { observe: "仅观察", confirm: "逐次确认", auto: "授权自动" }
const device = {
  verified: "已核验 · 双向回报",
  ambiguous: "两台候选空调",
  offline: "离线",
  ir: "仅单向红外",
  absent: "未绑定",
  unknown: "身份未核实",
  already_on: "已在制热",
}
const occ = {
  empty: "无人",
  occupied: "有人",
  unknown: "未知",
  stale: "已过期",
  conflict: "读数冲突",
  assumed: "仅推定无人",
}
const quality = {
  valid: "有效读数",
  stale: "已过期",
  missing: "缺测",
  assumed: "仅推定值",
  unverified: "身份未核实",
  unsampled: "无采样时间",
  conflict: "双探头冲突",
}
const response = {
  normal: "正常升温",
  cold: "已响应，未升温",
  ir_only: "仅网关回执",
  temperature_only: "仅温度达标",
  silent: "无任何回报",
  wrong: "设定值不符",
  manual: "手动注入回报",
}
const permissions = {
  observe: "只记录判断，空调保持原状。",
  confirm: "逐次询问。60 秒未确认，结束本次任务。",
  auto: "仅允许主卧无人且偏冷时，制热至 26 ℃。",
}
const factNames = { air: "空调状态", meter: "独立温度", presence: "占用判断" }
const errors = { ...quality, invalid: "读数无效", conflict: "读数冲突" }
const taskTitle = (t) => (t ? phaseLabels[t.phase] || "处理中" : "尚未开启")
const fKey = { air: "mode", meter: "temperature", presence: "occupied" }
const button = (key, label, cl = "", attrs = "") =>
  `<button class="${cl}" data-command="${key}" ${attrs}>${label}</button>`
const options = (values, current) =>
  Object.entries(values)
    .map(([v, label]) => `<option value="${esc(v)}" ${current === v ? "selected" : ""}>${esc(label)}</option>`)
    .join("")
const select = (key, values, choice) => `<select name="${key}">${options(values, choice)}</select>`
const read = (label, value) => `<div class="kv"><span>${label}</span><b>${esc(value)}</b></div>`
const info = (key, title) => `<button class="link" data-detail="${key}">${title}${icon("right", 16)}</button>`
const status = (t, active) =>
  `<span class="status ${active ? "running" : t && ["done", "comfortable"].includes(t.phase) ? "done" : ""}"><i></i>${taskTitle(t)}</span>`

function settings(s) {
  const c = s.scenario
  return `<div class="row"><h2>场景设置</h2>${info("settings", "更多条件")}</div>
 <div class="field"><span>主卧温度</span><div class="adjust">${tool("minus", "降低温度", 'data-temperature="-1"')}<label><input aria-label="主卧温度" name="temperature" type="number" min="5" max="40" step=".1" value="${c.temperature}">℃</label>${tool("plus", "提高温度", 'data-temperature="1"')}</div></div>
 <label class="field"><span>主卧占用</span>${select("occupancy", occ, c.occupancy)}</label>
 <label class="field"><span>模拟反馈</span>${select("response", response, c.response)}</label>
 <div class="permission"><div class="row"><b>控制授权</b><button class="plain" data-detail="grant">${icon("info", 16)}<span class="sr">查看授权</span></button></div>
 <div class="tabs" aria-label="控制授权">${Object.entries(powers)
   .map(([k, v]) => `<button data-permission="${k}" aria-pressed="${c.permission === k}">${v}</button>`)
   .join("")}</div>
 <p>${c.member === "U" ? permissions[c.permission] : "当前成员没有此设备的控制授权。"}</p></div>
 ${button("start", icon("droplet") + "开启洗澡模式", "primary full start")}`
}
function advanced(c, revision) {
  const opt = (label, k, values) => `<label>${label}${select(k, values, c[k])}</label>`
  const numeric = (label, k, min, max) =>
    `<label>${label}<input name="${k}" value="${c[k]}" type="number" min="${min}" max="${max}" step="1" required></label>`
  const check = (label, k) =>
    `<label class="boxRow"><input type="checkbox" name="${k}" ${c[k] ? "checked" : ""}>${label}</label>`
  return `<form id="sceneForm" data-revision="${revision}"><p class="note">更改模拟现场或授权范围。只有你明确开启洗澡模式后，才会创建任务。</p><div class="formGrid">
 ${opt("当前成员", "member", { U: "成员 U", V: "成员 V", unknown: "身份未知" })}${opt("目的地", "room", { "room:master": "已保存主卧", "": "待指定" })}
 ${opt("温度来源", "quality", quality)}${opt("空调能力", "device", device)}
 ${numeric("舒适下限 / ℃", "lower", 20, 26)}${numeric("舒适上限 / ℃", "upper", 26, 32)}
 ${numeric("跟踪时限 / 分钟", "minutes", 1, 60)}${opt("控制授权", "permission", powers)}
 </div><p class="note">制热授权固定为 26 ℃，舒适区须包含此值。授权仅属于成员 U。</p>
 ${check("暂停这台设备的自动化", "paused")}${check("自动执行前停住，手动触发复核", "hold")}
 <button class="primary full" type="submit">应用到场景</button></form>`
}

function unknownReason(s) {
  const why = s.environment?.reason
  if (why === "late") return "旧样本后到"
  if (why === "binding_changed") return "绑定已变更"
  if (why === "no_independent_sample") return "发令后暂无独立读数"
  return errors[why] || "暂无可靠读数"
}
function receipts(s) {
  const t = s.task,
    gateway = t?.gateway?.result,
    sent = t?.command,
    env = s.environment,
    measured = env?.status === "reached" || env?.status === "outside",
    before = s.active ? "尚未发令" : "未请求"
  let temperature = before
  let at
  if (t?.phase === "comfortable") {
    temperature = "已在舒适区"
    at = t.started_at
  } else if (sent && measured) {
    temperature = `${env.value} ℃ · ${env.reached ? "已达标" : "未达标"}`
    at = env.at
  } else if (sent) {
    temperature = uncertain(env?.reason)
      ? shortReason(env.reason) + " · 达标未知"
      : env?.reason === "stale" && t.ambient
        ? "读数过期 · 未知"
        : "达标未知"
  }
  return [
    ["send", "指令", sent ? "制热 26 ℃ · 1 次" : "未发令", sent?.sent_at],
    [
      "signal",
      "网关",
      gateway === "transmitted_only"
        ? "红外已发射"
        : gateway === "output_level_only"
          ? "仅输出电平"
          : sent
            ? (uncertain(t.response_order?.gateway?.status)
                ? shortReason(t.response_order.gateway.status) + " · "
                : "") + "发射未知"
            : before,
      t?.gateway?.observed_at,
    ],
    ["air", "空调回报", sent ? liveClaim(s) : before, s.device_state?.at],
    ["temp", "环境结果", temperature, at],
  ]
}
function environmentDetail(s) {
  const t = s.task
  if (!t?.command || s.environment?.status !== "unknown") return ""
  const last = t.ambient
  return `${read("当前判断", unknownReason(s))}${last ? read("上次独立测量", time(last.at) + " · " + last.value + " ℃") + '<p class="note">保留上次测量供回查，当前结果仍未知。</p>' : ""}`
}
function currentReason(s) {
  const t = s.task
  if (t.phase !== "tracking") return t.reason
  const d = s.device_state,
    e = s.environment
  if ((t.ambient || uncertain(e?.reason)) && e?.status === "unknown") {
    return `${d.status === "matched" ? "空调已回报" : "空调响应未知"}，${unknownReason(s)}，室温结果未知`
  }
  if (d.status === "unknown" && (t.device || uncertain(d.reason))) {
    const reason =
      d.reason === "stale"
        ? "空调回报已过期"
        : uncertain(d.reason)
          ? "空调回报" + shortReason(d.reason)
          : "空调状态待核实"
    return (e.status === "reached" ? "室温已达标，" : "") + reason + "，等待新采样"
  }
  if (s.environment?.status === "reached" && !t.device) return "室温已在舒适区，空调是否响应仍未知"
  return t.reason
}
function proof(s) {
  return `<div class="row"><h2>执行证据</h2>${info("log", "查看任务记录")}</div>
 <div class="proof">${receipts(s)
   .map(
     ([ic, k, v, at], i) =>
       `<button data-proof="${i}" class="proofStep ${at ? "seen" : ""}"><span class="seal">${icon(ic, 22)}</span><span><small>${k}${at ? ` · ${time(at)}` : ""}</small><b>${v}</b></span>${icon("right", 16)}</button>`,
   )
   .join("")}</div>
 <div class="proofLinks">${!s.task && location.hash !== "#bedroom/probe" ? `<a class="coreLink" href="#bedroom/probe">${icon("wave", 17)}试试回报冲突 ${icon("right", 15)}</a>` : ""}
 <a class="coreLink" href="#lab/bed">${icon("lab", 17)}查看隔离 HA 的制热实验 ${icon("right", 15)}</a></div>`
}
function contested(f) {
  if (f?.validity !== "conflict") return ""
  const reports = f.evidence.filter((r) => r.validity === "valid")
  if (reports.length < 2 || reports.some((r) => typeof r.value !== "boolean")) return ""
  const same = reports.every(
    (r) => r.lineage === reports[0].lineage && r.observed_at === reports[0].observed_at,
  )
  const reason = same
    ? "同一探头在同一时刻的两条读数相互矛盾。后到的读数不能证明现场发生了变化。"
    : "占用来源的读数相互矛盾，当前无法确认无人。"
  return `<section class="presenceConflict">
    <h3>${same ? "同刻采样，读数相反" : "占用读数冲突"}</h3>
    <table><thead><tr><th scope="col">回报</th><th scope="col">采样</th><th scope="col">到达</th></tr></thead>
    <tbody>${reports.map((r) => `<tr><th scope="row">${r.value ? "有人" : "无人"}</th><td>${time(r.observed_at)}</td><td>${time(r.received_at)}</td></tr>`).join("")}</tbody></table>
    <p>${reason}需要新的有效读数。</p>
    ${same ? `<a class="coreLink" href="#lab/bed/order">查看隔离 HA 同刻冲突 ${icon("right", 15)}</a>` : ""}
  </section>`
}

function evidence(s, k) {
  const f = s.evidence[fKey[k]]
  return `<h3>${esc(readouts(s)[k])}</h3>${k === "presence" ? contested(f) : ""}${read("当前有效性", errors[f.validity] || f.validity)}${read("场景时刻", time(s.now))}${read("拓扑版本", s.evidence.topology_version)}
 ${f.evidence.map((r) => `<div class="block"><strong>${esc(r.entity)}</strong>${read("对象身份", r.source_ref)}${read("注册身份", r.registry.join(" / "))}${read("原始值", r.value === null ? "未知" : String(r.value) + (r.unit || ""))}${read("采样", time(r.observed_at))}${read("发生 / 到达 / 可见", [r.occurred_at, r.received_at, r.available_at].map((t) => time(t)).join(" / "))}${read("测量来源", r.lineage)}${read("有效期", r.ttl + " 秒")}${read("状态", errors[r.validity] || r.validity)}</div>`).join("")}
 ${k === "air" ? `<h3>候选设备 · ${s.evidence.targets.length}</h3>${jsonBlock(s.evidence.targets)}` : ""}`
}
export function timeline(t) {
  if (!t) return '<p class="empty">开启洗澡模式后，这里会按时间记录判断、动作和结果。</p>'
  return `<div class="row"><strong>任务 ${t.id}</strong>${status(t, !t.ended_at)}</div>${read("目标", t.room ? "主卧" : "待确认")}${read("开始时间", time(t.started_at))}${read("结束时间", time(t.ended_at))}
 <ol class="events">${t.events.map((e) => `<li><small>${time(e.at)}</small><div>${e.kind === "probe" ? trail(e) : esc(e.message)}${e.receipt ? `<details><summary>核对采样与到达</summary>${read("采样", time(e.receipt.observed_at))}${read("到达", time(e.receipt.received_at))}${jsonBlock(e.receipt)}</details>` : ""}${e.kind === "occupancy" ? contested(e.snapshot?.occupied) : ""}${e.snapshot ? `<details><summary>查看当时的证据</summary>${jsonBlock(e.snapshot)}</details>` : ""}</div></li>`).join("")}</ol>
 ${t.notice ? `<p class="note">到期提醒已留在本地，未对外发送。</p>` : ""}
 <details><summary>查看完整任务数据</summary>${jsonBlock(t)}</details>`
}
function workflow(s) {
  const t = s.task
  const remain = Math.max(0, t.deadline - s.now)
  const head = `<div class="row"><h2>${taskTitle(t)}</h2><small class="number">${t.id}</small></div>`
  const plan = t.events.findLast((e) => e.kind === "plan")
  const choices = {
    confirm: button("confirm", "仅同意本次制热", "primary full"),
    ready: button("execute", "复核并执行", "primary full"),
    ask_room: button("choose", "这次准备主卧", "primary full"),
    ask_target:
      button("select", "主卧空调", "primary", 'data-node="ha/ac-01"') +
      button("select", "备用空调", "", "data-node='ha/other'"),
  }
  let body = `<div class="decision"><strong>${esc(currentReason(s))}</strong>${plan && t.reason !== plan.message ? `<p>计划依据 · ${time(plan.at)}<br>${esc(plan.message)}</p>` : ""}</div>`
  if (s.evidence.occupied.validity === "conflict")
    body += `<button class="link" data-fact="presence">查看冲突读数 ${icon("right", 16)}</button>`
  if (s.active) {
    body += `<div class="row timing"><span>${t.phase === "tracking" ? "剩余跟踪" : "有效期剩余"}</span><b>${Math.floor(remain / 60)} 分 ${remain % 60} 秒</b></div>
   <progress max="${t.deadline - (t.command?.sent_at || t.planned_at || t.started_at)}" value="${remain}"></progress>`
    if (t.phase === "tracking" && t.profile === "manual")
      body += `<button class="link probeJump" data-detail="probe">${icon("wave", 17)}模拟回报与冲突 ${icon("down", 16)}</button>`
    if (choices[t.phase]) body += `<div class="choices">${choices[t.phase]}</div>`
    body += `<div class="quick">${button("cancel", "这次不用")}${button("takeover", "手动接管", "danger")}</div>
   <div class="row"><button class="link" data-detail="change">${icon("tune", 17)}改变现场</button>${info("log", "判断依据")}</div>`
  } else {
    body += `<div class="results">${read("发令次数", t.command ? "1 次" : "0 次")}${read("任务时段", time(t.started_at) + " – " + time(t.ended_at))}${read("到期提醒", t.notice ? "已记录 1 次 · 未发送" : "无")}</div>
   ${button("next", icon("reset", 18) + "准备下一次", "primary full")}`
  }
  return head + body
}
function changes(s) {
  const t = s.task
  const items = [
    ["enter", "有人进入"],
    ["lost", "占用缺测"],
    ["offline", "空调离线"],
    ["pause", "暂停自动化"],
    ["swap", "换一台空调"],
    ["rename", "更改实体地址"],
    ["revoke", "撤销授权"],
    ["reboot", "模拟服务重启"],
  ]
  if (["confirm", "ready"].includes(t.phase))
    items.splice(2, 0, ["disagree", "同刻占用冲突"], ["leave", "再测为无人"])
  if (t.profile === "manual" && t.phase === "tracking")
    items.unshift(
      ["ir", "红外已发射"],
      ["level", "仅输出电平"],
      ["report", "回报制热 26 ℃"],
      ["wrong", "回报制热 24 ℃"],
    )
  return `<p class="note">只改变本次虚拟现场。换机和撤销授权后，后续场景退回仅观察。</p><div class="gridBtns">${items.map(([key, label]) => button(key, label)).join("")}</div>
 <form id="meterForm" class="row"><label>独立温度计 / ℃ <input type="number" step=".1" name="value" min="5" max="40" value="26" required></label><button class="primary">更新读数</button></form>`
}

function dock(s) {
  const t = s.task
  const actions = s.active
    ? `<div class="flex playback">${button("speed", icon(s.speed ? "pause" : "play", 16), "circle", `aria-label="${s.speed ? "暂停时钟" : "播放时钟"}"`)}
 <select title="模拟倍速" aria-label="模拟倍速" name="speed">${options({ 1: "1×", 5: "5×", 30: "30×", 60: "60×", 120: "120×" }, String(s.speed || (t.phase === "tracking" ? 60 : 1)))}</select>
 ${[5, 60, 300].map((n, i) => button("advance", ["+5 秒", "+1 分", "+5 分"][i], "step", `data-seconds="${n}"`)).join("")}
 </div>`
    : `<div class="flex goal">${icon("temp", 18)} 舒适区 ${s.scenario.lower}–${s.scenario.upper} ℃ <i></i>跟踪 ${s.scenario.minutes} 分钟</div>`
  return `<div class="now">${icon("clock", 18)}<b>${time(s.now)}</b><small>模拟时钟</small></div>${actions}`
}
function heading(c) {
  const extras = []
  if (c.room === "") extras.push("待指定房间")
  if (c.device !== "verified") extras.push(device[c.device])
  if (c.quality !== "valid") extras.push("温度" + quality[c.quality])
  if (c.paused) extras.push("已暂停")
  if (c.hold) extras.push("执行前停住")
  if (c.member !== "U") extras.push(c.member === "V" ? "成员 V" : "身份未知")
  return extras.length
    ? `<button class="warning" data-detail="settings">${icon("info", 16)}${extras.join(" · ")}</button>`
    : ""
}

export async function mount(root, initial, send) {
  const model = await request("model")
  root.innerHTML = `<div class="title"><div><h1>洗澡时准备卧室</h1><p>开启洗澡模式后，按主卧的温度、占用和授权决定是否制热。</p></div>
 <button class="outline" data-global="objects">${icon("graph", 18)}空间对象</button></div>
 <div id="probeGuide"></div>
 <div class="split">
 <div class="card viewport">
 <div id="scene" data-scene="loading">
  <div class="sceneHead"><div><span>${icon("bed", 20)}主卧</span><small id="sceneState"></small></div>
  <div class="tabs floatTabs"><button data-view="3d" aria-pressed="true">三维</button><button data-view="map" aria-pressed="false">户型</button></div></div>
  <canvas aria-label="主卧三维视图，可用方向键旋转" tabindex="0"></canvas><div class="pins"></div><div hidden class="plan"></div>
  <div class="sceneControls">${tool("plus", "放大", 'data-camera="plus"')}${tool("minus", "缩小", 'data-camera="minus"')}${tool("reset", "复原视角", 'data-camera="reset"')}</div>
  <small class="gesture">拖动旋转 · 滚轮缩放</small><div class="spinner">正在加载主卧…</div>
 </div><div id="dock"></div>
 </div>
 <div class="card control" id="control"></div>
 </div>
 <div class="card proofBox" id="proof"></div>
 <div id="probes"></div>
 <div class="facts"></div>`
  let s = initial,
    selectedSource,
    configuring = 0
  // Never open another settings form or start a task on an unacknowledged
  // grant. Leave other edits, cancel and manual takeover available.
  const control = $("#control", root)
  const syncSettings = () => {
    if (!control.isConnected) return
    for (const el of $$("[data-detail=settings],[data-command=start]", root)) el.disabled = configuring > 0
    control.setAttribute("aria-busy", String(configuring > 0))
    if (!s.task) $("#sceneState", root).textContent = configuring ? "保存中…" : "未启动"
  }
  const jumpToProbe = () => {
    const title = $("#probeTitle")
    title?.focus({ preventScroll: true })
    title?.closest(".probePanel")?.scrollIntoView({ block: "center" })
  }
  const scene = mountScene($("#scene"), model, s)
  const render = (v) => {
    const previous = s
    s = v
    const same = !!s.task && previous.task?.phase === s.task.phase
    const focus = document.activeElement
    const cmd = focus?.dataset.command
    const name = focus?.name
    const p = $("#control")
    const preserve = focus?.closest("#dock, #control, #probes, #proof")
    const currentSpeed = $('[name="speed"]')?.value
    const currentName = focus?.dataset.permission
    p.innerHTML = s.task ? workflow(s) : settings(s)
    $("#proof").innerHTML = proof(s)
    $("#probeGuide").innerHTML = guide(s)
    if (!s.task) selectedSource = undefined
    $("#probes").innerHTML = probePanel(s, selectedSource)
    $("#dock").innerHTML = dock(s)
    if (currentSpeed && !s.speed && same && s.active) $('[name="speed"]').value = currentSpeed
    $("#sceneState").innerHTML = s.task ? status(s.task, s.active) : "未启动"
    $(".facts").innerHTML =
      (!s.task ? heading(s.scenario) : "") +
      Object.entries(factNames)
        .map(
          ([key, label]) =>
            `<button data-fact="${key}">${label} · ${readouts(s)[key]} ${icon("right", 15)}</button>`,
        )
        .join("")
    if (preserve) {
      const controls = $$("button, input, select", preserve)
      const sameBtn = controls.find((el) =>
        focus.dataset.arrival
          ? el.dataset.arrival === focus.dataset.arrival
          : focus.dataset.fresh
            ? el.dataset.fresh === focus.dataset.fresh
            : focus.dataset.proof
              ? el.dataset.proof === focus.dataset.proof
              : cmd
                ? el.dataset.command === cmd && focus.dataset.seconds === el.dataset.seconds
                : currentName
                  ? el.dataset.permission === currentName
                  : name && name === el.name,
      )
      if (sameBtn) sameBtn.focus({ preventScroll: true })
      else if (preserve.id === "probes" && !s.active)
        ($("#probeTitle") || $('[data-command="next"]'))?.focus({ preventScroll: true })
    }
    const form = $("#sheet[open] #sceneForm")
    if (form && Number(form.dataset.revision) !== s.revision) discardSheet()
    syncSettings()
    scene.update(s)
  }
  render(initial)
  const configure = async (d, revision) => {
    configuring++
    syncSettings()
    try {
      return await send("configure", d, revision)
    } finally {
      configuring--
      syncSettings()
    }
  }
  const command = async (el) => {
    const key = el.dataset.command
    const payload = { task: s.task?.id }
    if (key === "confirm") payload.member = s.scenario.member
    if (key === "choose") payload.room = "room:master"
    if (key === "select") payload.node = el.dataset.node
    if (key === "speed") payload.value = s.speed ? 0 : Number($('[name="speed"]').value)
    if (key === "advance") payload.seconds = Number(el.dataset.seconds)
    if (["start", "confirm", "choose", "select", "execute"].includes(key)) payload.autoplay = true
    close()
    const ok = await send(key, payload)
    if (
      ok &&
      location.hash === "#bedroom/probe" &&
      s.task?.profile === "manual" &&
      s.task.phase === "tracking" &&
      ["start", "confirm", "choose", "select", "execute"].includes(key)
    )
      jumpToProbe()
    return ok
  }
  const listener = async (el) => {
    const d = el.dataset,
      c = s.scenario,
      t = s.task
    if (d.probeSetup !== undefined) {
      if (await configure({ response: "manual" })) $('[data-permission][aria-pressed="true"]')?.focus()
      return
    }
    if (d.arrival) return send("probe", { task: t.id, channel: $("#pairSource").value, pattern: d.arrival })
    if (d.fresh) {
      if (d.fresh === "meter") return send("meter", { task: t.id, value: 26 })
      if (d.fresh === "age") return send("advance", { task: t.id, seconds: 120 })
      return send(d.fresh, { task: t.id })
    }
    if (configuring && (d.detail === "settings" || d.command === "start"))
      return toast("正在保存场景，请在保存完成后操作。")
    if (d.command) return command(el)
    if (d.permission) return configure({ permission: d.permission })
    if (d.temperature)
      return configure({ temperature: Math.max(5, Math.min(c.temperature + Number(d.temperature), 40)) })
    if (d.fact) return sheet(factNames[d.fact], evidence(s, d.fact))
    if (d.proof) {
      const [_, k, v, at] = receipts(s)[+d.proof],
        raw = [t?.command, t?.gateway, t?.device, t?.ambient][+d.proof]
      const details = [
        "命令记录只能证明虚拟执行器已接收请求。没有硬件传输。",
        "网关输出电平和红外发射分开记录。发射成功也不能确认电器响应。",
        "只接受命令之后、绑定身份一致的模式和设定值联合回报。",
        "达标需要独立温度计的有效读数。室温变化不能证明空调执行了指令。",
      ]
      return sheet(
        k,
        `<h3>${v} ${at ? time(at) : ""}</h3><p>${details[+d.proof]}</p>${d.proof === "3" ? environmentDetail(s) : ""}${d.proof === "2" ? deviceDetail(s, read) : ""}${raw ? `<details><summary>${d.proof === "3" && s.environment?.status === "unknown" ? "历史测量记录" : d.proof === "2" && s.device_state?.status === "unknown" ? "历史设备回报" : "原始记录"}</summary>${jsonBlock(raw)}</details>` : ""}${info("log", "任务记录")}`,
      )
    }
    switch (d.detail) {
      case "probe":
        return jumpToProbe()
      case "settings":
        return sheet("更多条件", advanced(c, s.revision))
      case "change":
        return sheet("改变现场", changes(s))
      case "grant":
        return sheet(
          "本地授权",
          `<p>默认只观察。授权仅用于虚拟主卧空调的一次制热请求。预测模块没有控制权限。</p>${read("成员", "U")}${read("范围", "主卧 · 制热到 26 ℃")}${read("授权方式", powers[c.permission])}${jsonBlock(s.evidence.permission)}`,
        )
      case "log":
        return sheet("任务记录", timeline(t))
    }
  }
  const change = (el) => {
    if (el.name === "pairSource") {
      selectedSource = el.value
      return
    }
    if (el.name === "speed")
      return s.speed ? send("speed", { task: s.task.id, value: Number(el.value) }) : undefined
    if (el.closest("#control") && ["occupancy", "response", "temperature"].includes(el.name)) {
      if (!el.checkValidity() || !el.value) {
        el.value = s.scenario[el.name]
        return
      }
      return configure({ [el.name]: el.type === "number" ? Number(el.value) : el.value })
    }
  }
  const submit = async (form) => {
    const vals = {}
    for (const field of form.elements)
      if (field.name)
        vals[field.name] =
          field.type === "checkbox"
            ? field.checked
            : field.type === "number"
              ? Number(field.value)
              : field.value
    if (form.id === "sceneForm") {
      if (configuring || !form.closest("#sheet[open]")) return
      const revision = Number(form.dataset.revision)
      if (revision !== s.revision) {
        discardSheet()
        return toast("场景已改变，请重新核对条件。")
      }
      // A change to the tracking duration must not rewrite a grant or member.
      for (const key of Object.keys(vals)) if (vals[key] === s.scenario[key]) delete vals[key]
      if (!Object.keys(vals).length) return close()
      if ((await configure(vals, revision)) && form.isConnected) close()
    }
    if (form.id === "meterForm" && (await send("meter", { task: s.task.id, value: vals.value }))) close()
  }
  return { render, listener, change, submit, dispose: scene.dispose }
}
