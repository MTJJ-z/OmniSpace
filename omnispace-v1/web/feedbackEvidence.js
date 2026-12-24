import { esc, icon, jsonBlock, sheet } from "./common.js"

const instrument = {
  ir: ["红外网关", "sensor.omni_bed_ir", "signal"],
  unit: ["空调", "climate.omni_bed_unit", "air"],
  temp: ["温度计", "sensor.omni_bed_meter", "temp"],
}
export const conditions = {
  valid: "三路一致",
  late: "旧值迟到",
  collision: "同刻异值",
  fresh: "冲突后重测",
  echo: "同刻重传",
  cause: "来源冲突后重测",
  move: "移至次卧",
  return: "移出再移回",
  early_manual: "手动接管后又有回报",
  pause: "暂停后恢复",
  cancel: "这次不用",
  revoke: "撤销授权",
  revise: "修改授权",
  rebind: "更换绑定",
}
export function title(condition, channel) {
  return (channel ? instrument[channel][0] + " · " : "") + conditions[condition]
}

export const outcomes = {
  done: "执行与室温均已确认",
  response_unknown: "空调响应未知",
  room_unknown: "室温结果未知",
  binding_changed: "绑定变更，已停止",
  takeover: "已手动接管",
  pause: "本次因暂停结束",
  cancel: "本次已取消",
  revoke: "授权已撤销",
  revise: "授权已修改",
  rebind: "绑定已更换",
}
const why = {
  takeover: "手动操作终止了本次任务。后续自动回报不能重新启动它。",
  pause: "恢复只影响新任务。先前的制热请求仍被阻止。",
  cancel: "本次追踪已经停止。已送达的命令无法撤回，不再补发任何指令。",
  revoke: "撤销后不再提供读数或采样时间。后续操作也不能恢复本次授权。",
  revise: "当前授权与执行时不一致。停止沿用旧任务读取新状态。",
  rebind: "旧任务不能使用更新后的设备绑定。",
  room_unknown: "空调回报与授权一致，到期仍缺少有效的独立测温。",
  response_unknown: "缺少可归因于本次任务的模式和设定值。室温不能证明空调执行。",
}
export const stages = {
  decision: "规划",
  command: "发令",
  precursor: "先到的消息",
  after: "查看回报",
  new_sample: "重测",
  deadline: "到期",
  end: "结束",
}
const when = (a, start) => ((a - start) * 1000).toFixed(3)
export const elapsed = (a, start) =>
  a - start >= 1 ? (a - start).toFixed(3) + " 秒" : when(a, start) + " ms"

function view(r) {
  const event = r.events.at(-1)
  const seen = r.events.find((e) => e.at === event?.source_at)
  return { event, seen, status: event?.status || {} }
}

function reading(code, item) {
  if (!item) return "未读"
  if (code === "temp") return esc(item.state) + " ℃"
  if (code === "unit") {
    const mode = { heat: "制热", cool: "制冷", off: "关机" }[item.state]
    return mode + (item.state === "off" ? "" : " " + item.attributes.temperature + " ℃")
  }
  return { transmitted_only: "已发射", output_level_only: "仅电平", idle: "空闲" }[item.state]
}

export function ledger(r, active) {
  const { event, status: s } = view(r)
  const wire = r.commands[0]?.command
  const cells = [
    [
      "cmd",
      "发令",
      "send",
      wire ? "已发令" : "尚未发令",
      wire ? r.commands.length + " 条 · 制热 " + wire.setpoint + " ℃" : "待复核",
      !!wire,
    ],
    [
      "ir",
      "红外网关",
      "signal",
      s.ir === "transmitted_only" ? "报告已发射" : s.ir === "output_level_only" ? "仅输出电平" : "未知",
      "仅代表网关",
      s.ir === "transmitted_only",
    ],
    [
      "unit",
      "空调",
      "air",
      s.device ? "制热 " + s.device.setpoint + " ℃" : "未知",
      s.matched ? "模式和设定值匹配" : "需本次设备回报",
      !!s.matched,
    ],
    [
      "temp",
      "独立温度计",
      "temp",
      s.temperature != null ? s.temperature + " ℃" : "未知",
      s.reached == null ? "舒适区 25–27 ℃" : s.reached ? "已在舒适区" : "尚未达标",
      s.reached === true,
    ],
  ]
  return `<div class="fbLedger" role="group" aria-label="四项独立证据">${cells
    .map(
      ([key, name, ic, main, hint, ok]) =>
        `<button data-channel="${key}" aria-pressed="${key === active}" class="${ok ? "fbKnown" : ""}">
    <span>${icon(ic, 16)}${name}</span><strong>${event || key === "cmd" ? main : "待发令"}</strong>
    <small>${event || key === "cmd" ? hint : "没有回报"}</small></button>`,
    )
    .join("")}</div>`
}

function orderIssue(e) {
  return Object.entries(instrument).find(([, [, key]]) =>
    ["conflict", "late"].includes(e?.proof?.order?.[key]?.status),
  )
}

export function explain(r) {
  const { event, seen, status: s } = view(r)
  const result = r.result || s.stopped
  if (result === "binding_changed") {
    const a = r.grant.version,
      b = event.proof.live_binding
    return [
      outcomes[result],
      `绑定从 v${a} 变为 v${b}。${event.proof.identity_changed ? "当前房间或设备身份发生变化。" : "即使设备回到原位，旧授权也不能沿用。"}本次没有取得新读数。`,
      "unknown",
    ]
  }
  if (result && why[result]) return [outcomes[result], why[result], "unknown"]
  if (s.matched && s.reached) {
    const note = s.ir
      ? "空调回报和独立测温分别满足要求。不能由此推断实际升温速度。"
      : "空调与独立温度分别满足要求。网关没有可信的发射回执，红外一栏仍为未知。"
    return [result ? outcomes[result] : "两项结果证据已齐", note, ""]
  }
  if (r.kind === "deadline")
    return ["观察时间已到", r.notices[0]?.text || "按截止前已见证据结算。", "unknown"]
  const issue = orderIssue(seen)
  if (issue) {
    const [code, [name, key]] = issue,
      raw = reading(code, seen.states[key])
    const late = seen.proof.order[key].status === "late"
    return [
      name + "回报暂不采信",
      `面板显示“${raw}”。${late ? `它更晚到达，采样却比上一条早 ${((seen.proof.order[key].latest - seen.states[key].attributes.sampled) * 1e6).toFixed(1)} 微秒。` : "同一采样时刻有不同读数或来源。"}需要更新的采样才能确认。`,
      "unknown",
    ]
  }
  if (r.kind === "decision")
    return ["已明确开启洗澡模式", r.decision.reason + " 计划等待隔离 HA 复核。", "pending"]
  if (r.kind === "command")
    return [
      "只确认了命令送达",
      "虚拟空调收到了制热命令。网关、空调和独立温度计还没有有效的新回报。",
      "pending",
    ]
  return ["等待更多回报", "每项证据单独判断。空调需回报本次任务的模式和设定值，室温需独立测量。", "pending"]
}

function observed(r, code) {
  const key = instrument[code][1],
    first = r.commands[0]?.received
  const unique = new Map()
  for (const e of r.events) {
    const v = e.states[key],
      a = v?.attributes
    if (!a || a.sampled <= first) continue
    const cause = a.cause === "independent" ? "独立测量" : a.cause === r.task.id ? "本次任务" : "其他任务"
    if (!unique.has(a.serial))
      unique.set(a.serial, {
        value: reading(code, v),
        cause,
        at: e.at,
        sampled: a.sampled,
        reported: a.reported,
        order: e.proof.order[key].status,
      })
  }
  return [...unique.values()]
}

export function suggested(r) {
  const { seen } = view(r)
  const issue = orderIssue(seen)
  if (issue) return issue[0]
  if (!r.commands.length || !seen || !Object.keys(seen.states).length) return "cmd"
  return Object.keys(instrument).sort((a, b) => observed(r, b).length - observed(r, a).length)[0]
}

const verdict = { current: "顺序正常", late: "旧值迟到", conflict: "同刻冲突" }
function sequence(row, min, max) {
  const x = (t) => 4 + (92 * (t - min)) / (max - min || 1)
  return `<svg class="fbLine" aria-hidden="true" focusable="false" width="100%" height="18">
 <path d="M0 9H1000" stroke="#e1e9e6" stroke-width="2"/>
 <line x1="${x(row.sampled)}%" x2="${x(row.at)}%" y1="9" y2="9" stroke="currentColor" stroke-width="2"/>
 <circle cx="${x(row.sampled)}%" cy="9" r="4.5" fill="currentColor"/>
 <circle cx="${x(row.reported)}%" cy="9" r="3.5" fill="#fff" stroke="currentColor" stroke-width="2"/>
 <line x1="${x(row.at)}%" x2="${x(row.at)}%" y1="4" y2="14" stroke="currentColor" stroke-width="2"/></svg>`
}

export function evidence(r, active) {
  const { event, seen, status } = view(r)
  const section = (name, body) =>
    `<section class="fbTrace"><div class="ordTop"><h3>${name}</h3><button class="link" data-fb="raw">${icon("eye", 16)}查看记录</button></div>${body}</section>`
  if (active === "cmd") {
    const v = r.grant
    return section(
      "本次授权与命令",
      `<dl><div><dt>范围</dt><dd>主卧 · 制热到 ${r.snapshot.permission.setpoint} ℃</dd></div>
  <div><dt>授权 / 绑定</dt><dd>第 ${v.revision} 次 · v${v.version}</dd></div>
  <div><dt>接收记录</dt><dd>${r.commands.length ? "授权后 " + elapsed(r.commands[0].received, v.at) + " · 1 条" : "还未收到命令"}</dd></div></dl>
  <p>${r.closure ? "此任务已不能读取新回报。重复复核没有新增发令。" : "只允许隔离实验台的虚拟空调接收本次命令。"}</p>`,
    )
  }
  const rows = observed(r, active),
    name = instrument[active][0] + "的采样顺序"
  if (!rows.length)
    return section(
      name,
      `<p>${status.stopped ? "任务已停止。没有读取新状态。" : "当前没有发令后采到的新读数。发令前的状态不计入结果。"}</p>`,
    )
  const start = r.commands[0].received,
    end = Math.max(...rows.map((e) => e.at))
  const timed = event.at !== event.source_at
  return section(
    name,
    `<p class="fbCaption">相对命令送达时间，单位为毫秒。按可见次序排列。</p>
 <div class="fbRows"><div class="fbRow fbLabels"><span>回报</span><span>● 采样</span><span>○ HA 更新</span><span>┃ 可见</span></div>
 ${rows
   .map(
     (e) => `<div class="fbTrial ${e.order === "current" ? "" : "warn"}"><div class="fbRow"><b>${e.value}</b>
 <span>${when(e.sampled, start)}</span><span>${when(e.reported, start)}</span><span>${when(e.at, start)}</span></div>
 <div class="fbScale"><small>${e.cause}</small>${sequence(e, start, end)}<small>${verdict[e.order]}</small></div></div>`,
   )
   .join("")}</div>
 ${timed ? `<p>到期后不再读取新状态。判定使用送达后 ${elapsed(seen.at, start)} 可见的最后一帧。</p>` : ""}`,
  )
}

export function rawView(r) {
  return sheet(
    r.task.id + " · " + stages[r.kind],
    `<p>只展示当前时点及以前可见的记录。时间为 Unix 秒，绑定身份仅属于本次实验。</p>${jsonBlock(r)}`,
  )
}
