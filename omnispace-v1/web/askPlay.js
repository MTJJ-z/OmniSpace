import { esc, icon, jsonBlock } from "./common.js"
import { prob, row } from "./learning.js"
import { names, gates, replies, receipt, memories, pick, hour, day } from "./askLabels.js"

export const slots = [0, 72, 144]
const reasons = {
  first: "在本周第一次条件允许时询问。",
  middle: "从第 4 天起，等到一次可用机会。",
  last: "到第 7 天，使用最后一次可用机会。",
  uniform: "按事前随机选定的时段询问，如遇阻碍则顺延。",
  door: "第 4 天后优先等到门已关，第 7 天保留一次机会。",
  dialogue: "优先等到本人主动对话且未被打断，第 7 天保留一次机会。",
  observe: "保持观察，没有发出模拟询问。",
  used: "本周已经问过一次，不再追问。",
  unavailable: "模型不可用，停止本次模拟。",
  hidden: "个人记录已隐藏。",
  ...gates,
}
const finalState = {
  open: "洗浴结束满十分钟，取暖仍开且现场允许",
  unknown: "身份不明",
  water: "有人用水",
  occupied: "浴室有人",
  off: "取暖已关",
  paused: "暂停中",
  exception: "当次例外",
  revoked: "已撤销",
  binding: "已换绑",
  no_consent: "不再询问",
}
export const steps = [0, 1, 24, 48, 72, 73, 96, 120, 144, 145, 168, 192, 216, 240, 264]

function ruler(t) {
  return `<div class="card askClock">
    <div class="askClockRow">
      <b aria-live="polite" id="askTime">${day(t)}<small> · ${hour(t)}</small></b>
      <div class="askSteps">
        <button data-tick="-1" aria-label="回退一小时" ${t === 0 ? "disabled" : ""}>${icon("left", 16)} 1 h</button>
        <button data-tick="1" aria-label="推进一小时" ${t === 264 ? "disabled" : ""}>1 h ${icon("right", 16)}</button>
        <button data-tick="next" class="primary" ${t === 264 ? "disabled" : ""}>下一节点 ${icon("next", 16)}</button>
      </div>
    </div>
    <div class="askRail">
      <input id="askSlider" type="range" min="0" max="264" step="1" value="${t}" aria-label="回放小时数" aria-valuetext="${day(t)} ${hour(t)}">
      <div>${[...slots, 264].map((h, i) => `<button data-t="${h}" aria-pressed="${t === h}" style="left:${(100 * h) / 264}%">${day(h)}<span>${i === 3 ? "后续核对" : "机会 " + (i + 1)}</span></button>`).join("")}</div>
    </div>
  </div>`
}

function context(frame) {
  const last = frame.paths[0].openings.at(-1)
  const x = last.values
  if (frame.member == null) return "未核实成员，隐藏个人记录，暂停套用偏好。"
  if (frame.paths[0].blocked) return gates[frame.paths[0].blocked] + "。不沿用此范围的个人设置。"
  if (frame.hour === 264) return "当晚的独立评价从此刻起可见。系统只记录影子建议。"
  if (!x) return day(last.at) + " · " + gates[last.gate] + "，本次机会跳过。"
  const marks = [
    `上周 ${x[0]} 次手动折返`,
    x[5] < 0 ? "停留时长未知" : `在应用停留 ${x[5]} 分钟`,
    x[6] === 1 ? "主动对话" : "未主动对话",
    x[8] === 1 ? "刚被打断" : x[8] === 0 ? "未被打断" : "打断情况未知",
  ]
  return `${day(last.at)}所见 · ${marks.join(" · ")}`
}

function forecast(choice) {
  const c = choice
  if (c.threshold == null)
    return `<p>${esc(reasons[c.why])}${c.confirmed == null ? "" : "本次没有等待门槛。"}</p>`
  const adjusted = Math.abs(c.value - c.confirmed) > 1e-8
  const scale = adjusted ? (v) => (v + 0.4) / 1.4 : (v) => v
  const left = 100 * scale(c.value),
    right = 100 * scale(c.threshold)
  const value = adjusted ? c.value.toFixed(3) : prob(c.value, 1)
  const boundary = adjusted ? c.threshold.toFixed(3) : prob(c.threshold, 1)
  return `<div class="askForecast">
    <div><span>${adjusted ? "扣除风险后得分" : "72 小时有效确认概率"} <b>${value}</b></span><span>等待门槛 <b>${boundary}</b></span></div>
    <div class="askMeter" aria-hidden="true"><i style="width:${left}%"></i><em style="left:${right}%"></em></div>
    <p>${adjusted ? "确认概率减去有评价样本中负评概率的 0.4 倍。" : ""}${c.take ? "达到门槛，可以用掉本周名额。" : "当前估计低于门槛，等下一次机会。"}</p>
  </div>`
}

function heading(path, now) {
  if (path.hidden) return ["无法确认成员", "user"]
  if (path.blocked) return [gates[path.blocked], "stop"]
  if (path.follow)
    return path.follow.advice === "suggest" ? ["记录一次影子建议", "check"] : ["保持安静", "moon"]
  if (path.question) {
    const q = path.question
    return [q.response ? replies[q.response.status] : receipt[q.delivery], q.response ? "check" : "clock"]
  }
  const last = path.openings.at(-1)
  if (path.arm === "observe") return ["只观察", "eye"]
  if (last.pending && last.choice.take) return ["此刻可以问", "history"]
  if (now >= 144) return ["本周未问", "moon"]
  return [last.gate === "open" ? "等待下次机会" : "当次跳过", "clock"]
}

function explanation(p) {
  if (p.hidden) return "<p>再次确认身份前，不能读取或套用个人记忆。</p>"
  if (p.blocked) return "<p>这条分支已经停止。不会继续询问，也不会沿用之前的回复。</p>"
  if (p.follow) return `<p>${esc(finalState[p.follow.condition])}。${esc(p.follow.reason)}</p>`
  const q = p.question
  if (!q) return forecast(p.openings.at(-1).choice)
  if (p.memory) return `<p>${esc(memories[p.memory.value])}</p>`
  if (q.response) {
    const why = {
      exception: "保留当次例外，不推断长期偏好。",
      unconfirmed: "未获本人同意，不保存为长期设置。",
      other_member: "回复人不符，不能把他人的答复记在本人名下。",
      other_object: "答复所指对象已经不同，未写入记忆。",
    }
    return `<p>${esc(why[q.response.status] || "当前没有适用的个人设置。")}</p>`
  }
  return `<p>${q.delivery === "failed" ? "送达失败也消耗机会。不能推断用户的意愿。" : "没有可用的答复。沉默不会被记成拒绝，不会再次追问。"}</p>`
}

function branch(p, index, t) {
  const [title, symbol] = heading(p, t)
  const id = index ? "askPeer" : "askArm"
  const q = p.question
  const tone = p.blocked || p.hidden ? "dim" : index ? "second" : "first"
  const quota = p.used == null ? "已隐藏" : p.used ? "已问 1 次" : "尚未询问"
  const diagnosis = q?.confirmed72 == null ? (q ? "尚未到期" : "—") : q.confirmed72 ? "当时有效" : "无有效确认"
  return `<section class="card askPath ${tone}" data-path="${index}">
    <div class="askPathTop">${pick(id, index ? "B" : "A", names, p.arm)}<b>${quota}</b></div>
    <h2>${icon(symbol, 23)}${title}</h2>
    <div class="askExplanation">${explanation(p)}</div>
    <div class="askReadings">
      ${row("模拟询问", q ? day(q.at) : "—")}
      ${row("答复可见", q?.response ? hour(q.response.at) : "—")}
      ${row("询问后 72 h", diagnosis)}
      ${row("适用记忆", p.hidden ? "已隐藏" : p.memory ? { remind10: "10 分钟提醒", keep15: "保温 15 分钟", off: "洗完想关", quiet: "观影时静默" }[p.memory.value] : "无")}
    </div>
    <button class="link" data-ask-log="${index}">核对这条分支 ${icon("right", 15)}</button>
  </section>`
}

export function playBoard(cfg, frame, total) {
  const labels = Object.fromEntries(
    Array.from({ length: total }, (_, i) => [i + 1, `片段 ${String(i + 1).padStart(2, "0")}`]),
  )
  return `<div class="askSelectRow">
  ${pick("askItem", "场景", labels, frame.item)}
  <button data-ask="conditions">${icon("tune", 17)}改现场</button>
  <button data-ask="cancel" ${frame.paths[0].blocked || !frame.member ? "disabled" : ""}>${icon("stop", 16)}此刻撤销</button>
  <button data-ask="reset" class="plain">重置片段</button>
 </div>
 ${ruler(cfg.hour)}
 <div class="askContext"><b>${icon("user", 17)} ${frame.member ? "成员 " + esc(frame.member) : "身份未知"}</b><span>${context(frame)}</span></div>
 <div class="askCompare">${frame.paths.map((p, k) => branch(p, k, cfg.hour)).join("")}</div>
 <p class="askNote">每个分支最多模拟问一次。到达机会时先看判断，往前推进才消耗名额。回拖会按当时可见的证据重算。改条件和撤销只作用于本片段。${cfg.stop !== null ? "已设置在" + hour(cfg.stop) + "撤销。重置片段可清除。" : ""}</p>`
}
export function conditions(cfg) {
  return `<p>不改原始样本。更换任一条件会从第 1 天重新推演两条分支。未打开、暂停或当次例外只跳过本次机会。不再询问、换绑或撤销会影响之后的机会。</p>
 <form id="askConditions">${slots.map((t, k) => pick("askGate" + k, day(t), gates, cfg.blocks[k])).join("")}
 <div class="row"><button type="button" data-close>取消</button><button type="submit" class="primary">按新条件推演</button></div></form>`
}

function evidence(x) {
  const binary = (i) => (x[i] < 0 ? "未知" : x[i] === 1 ? "是" : "否")
  return `<details><summary>当时可见的输入</summary>
    ${row("上周手动折返", x[0] + " 次")}
    ${row("较早 / 较晚", x[1] + " / " + x[2] + " 次")}
    ${row("上周重开", x[3] + " 次")}
    ${row("门已关", binary(4))}
    ${row("应用停留", x[5] < 0 ? "未知" : x[5] + " 分钟")}
    ${["主动对话", "专注一件事", "刚被打断", "即将离开", "环境嘈杂", "周末"].map((v, i) => row(v, binary(i + 6))).join("")}
    ${row("本周第几次机会", x[12] + 1)}
   </details>`
}

export function pathLog(frame, index) {
  const p = frame.paths[index]
  const q = p.question
  const entries = p.openings
    .map((r) => {
      const c = r.choice
      const label = p.hidden
        ? "记录隐藏"
        : r.at === q?.at
          ? "已模拟询问"
          : r.pending && c.take
            ? "可在此刻询问"
            : r.gate !== "open"
              ? gates[r.gate]
              : c.why === "used"
                ? "名额已用"
                : "未询问"
      return `<div class="askLog"><b>${day(r.at)} · ${label}</b>
      ${forecast(c)}
      ${r.values ? evidence(r.values) : ""}
      ${c.confirmed === undefined ? "" : row("有效确认概率", prob(c.confirmed, 2)) + row("有评价时的负评概率", prob(c.disrupted, 2))}
    </div>`
    })
    .join("")
  const survey = p.follow?.survey
  return `<p>只显示截至${hour(frame.hour)}可见的记录。概率来自独立合成数据，与真实家人的意愿无关。</p>
 ${entries}
 ${
   q
     ? `<h3>原问题 · ${day(q.at)}</h3><p>洗完澡后，你通常希望浴室取暖开到什么时候？每次不同也可以。</p>
 ${row("送达情况", q.response ? "已读" : receipt[q.delivery])}
 ${q.response ? row("答复", hour(q.response.at) + " · " + replies[q.response.status]) : ""}`
     : ""
 }
 ${p.memory ? `<p>${esc(memories[p.memory.value])}</p>` : ""}
 ${
   survey
     ? `<h3>第 12 天 · 另一次合成表态</h3><p>模拟当晚的回答可能与早前保存的设置不同，不会改写偏好。</p>
 ${["洗完想关", "欢迎提醒", "偏好十分钟", "当晚确认忘关"].map((k, i) => row(k, survey[i] === null ? "未表态" : survey[i] ? "是" : "否")).join("")}`
     : ""
 }
 <details><summary>本时刻的结构化证据</summary>${jsonBlock(p)}</details>`
}
