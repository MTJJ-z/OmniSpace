import {
  $,
  icon,
  esc,
  tool,
  sheet,
  close,
  discardSheet,
  toast,
  dismissToast,
  request,
  time,
  jsonBlock,
} from "./common.js"
import { pairScene } from "./watchscene.js"
import { edges, metric, names, prob, row, options, jump, tasks, whyStatus } from "./learning.js"
import * as log from "./casebook.js"
import { recap, review } from "./checks.js"

const thermals = {
  playing: ["tv", "电视", "播放中", "未播放"],
  heating: ["flame", "浴霸", "取暖中", "取暖关"],
  occupied: ["user", "浴室", "有人", "无人"],
  water: ["droplet", "用水", "用水中", "没有用水"],
  drying: ["wave", "干燥", "干燥中", "未干燥"],
  vent: ["air", "换气", "换气开", "换气关"],
  living: ["user", "客厅", "有人", "无人"],
  humidity: ["hum", "湿度"],
  temperature: ["temp", "温度"],
  meter: ["signal", "独立电表"],
}
const policies = { quiet: "保持安静", wait: "等待复查", clarify: "询问偏好", suggest: "记录影子建议" }
const points = { unknown: "仍然未知", model: "模型估计", memory: "确认记忆", behavior: "历史行为" }
const choices = {
  remind10: "洗完就想关，十分钟后提醒一次",
  keep15: "我想多留十五分钟",
  quiet: "观影时不要提醒我",
  off: "洗完就想关，提醒方式待定",
}
const defaults = { quiet: "保持安静", remind: "假设提醒一次", heat_only: "假设只关取暖" }
const readings = { on: "开", off: "关", missing: "缺测", stale: "已过期", conflict: "信号冲突" }
const instruments = { on: "有人", off: "无人", missing: "未知", stale: "已过期", conflict: "信号冲突" }
const failures = {
  none: "不额外遮挡",
  heating: "取暖读数",
  related: "取暖、功率和关停史",
  bath: "浴室情况",
  climate: "室内外环境",
}
const headTypes = { none: "不使用", compact: "轻量预测头", frozen: "冻结图预测头" }
const preset = (value) => (value ? "checked" : "")
const detailButton = (action, title, ico) =>
  `<button class="outline" data-detail="${action}">${icon(ico, 16)}${title}</button>`
const label = (s, k) => {
  const f = s.facts[k],
    [, n, on, off] = thermals[k]
  if (f.validity !== "valid") return "未知 · " + (whyStatus[f.validity] || "缺测")
  if (typeof f.value === "boolean") return f.value ? on : off
  return String(f.value) + (f.unit || n)
}
const fmt = (n) =>
  n < 60 ? n + " 秒" : n % 60 === 0 ? n / 60 + " 分钟" : Math.floor(n / 60) + " 分 " + (n % 60) + " 秒"
const field = (name, attr, content) =>
  `<label class="field"><span>${name}</span><select ${attr}>${content}</select></label>`
const toggle = (k, text, v) =>
  `<label class="watchCheck"><input type="checkbox" name="${k}" ${preset(v)}/>${text}</label>`
const status = (word, cls = "") => `<span class="mLabel ${cls}">${word}</span>`
const nav = (day, t, text, extra = "") => `<button data-day="${day}" data-seek="${t}" ${extra}>${text}</button>`

function shell() {
  return `<div class="title"><div><h1>七晚观影回放</h1><p>开播时浴室还在取暖。家人是忘了关，还是有意留着？</p></div>
 <div class="objTools"><button class="outline" data-global="objects" title="空间对象" aria-label="空间对象">${icon("graph", 17)}<span>空间对象</span></button>
 <button data-caseid="helpful" data-cut="0" class="outline">${icon("history", 17)}H-07 证据</button></div></div>
 <div class="watchBar" id="watchBar"></div>
 <div class="split watchGrid">
 <section class="card watchCard">
   <span id="seekStatus" role="status" hidden></span>
   <div id="pairScene" data-scene="loading"><canvas aria-label="客厅和主卫三维示意，左右拖动调整视角" role="img" tabindex="0"></canvas><div class="fallback" hidden></div>
      <div id="readings"></div>
      <div class="watchHint">空间分开展示 · 可拖动视角</div>
   </div>
   <div id="fastFacts"></div>
   <div class="scrub">
     <div id="playclock"></div>
     <div class="barTime">
       <input type="range" min="0" max="7200" step="1" value="0" id="cursor" aria-label="回放时间">
       <div class="markTimes"></div>
     </div>
     <div id="steps"></div>
   </div>
 </section>
 <aside class="card consult" id="consult" aria-live="polite"></aside>
 </div>
 <div id="future"></div><div id="archive"></div>`
}

function days(s) {
  const current = s.clock.day
  const later = current >= 7
  const seq = later ? [7, 8, 9, 10, 11] : [0, 1, 2, 3, 4, 5, 6]
  return `<div class="tabs" aria-label="切换周">${nav(0, 0, "第一周", `aria-pressed="${!later}"`)}${nav(7, 0, "第二周", `aria-pressed="${later}"`)}</div>
 <div class="dateTabs" aria-label="选择回放日">${seq.map((n) => nav(n, 0, s.days[n].replace("下", "") + (later ? `<small>${["打开应用", "补答", "等四分钟", "换个时间", "合成测试"][n - 7]}</small>` : ""), `aria-pressed="${n === current}"`)).join("")}</div>
 ${later ? nav(6, 7200, icon("left", 15) + "回看一周", 'class="link reviewWeek"') : nav(6, 7200, "看完七晚" + icon("right", 15), 'class="link reviewWeek"')}`
}

function badges(s) {
  const pin = (k, text) => {
    const [ico] = thermals[k]
    return `<button data-observe="${k}" class="watchPin ${k} ${s.observed[k] === true ? "live" : ""}">${icon(ico, 17)}<b>${text}</b><span>${label(s, k)}</span>${icon("right", 14)}</button>`
  }
  return pin("playing", "客厅") + pin("heating", "主卫")
}
function quick(s) {
  return `<div>${["occupied", "water", "drying", "vent"].map((k) => `<button class="quickFact" data-observe="${k}">${icon(thermals[k][0], 15)}${k === "occupied" ? "浴室" : ""}${label(s, k)}</button>`).join("")}</div>
 <button class="link" data-detail="edit">${icon("tune", 16)}改变现场</button>`
}

function agent(s) {
  const { day, offset, at, member } = s.clock
  const counts = s.diary
  const active = s.memory.preference
  const question = s.memory.questions.find((q) => q.open)
  const reason = s.advice.choice
  const actual = s.actual
  const prompt = question && day >= 7
  const when = s.observed.bath_end
  const cues = []
  if (when != null) cues.push(["洗浴结束", time(when, false)])
  else cues.push(["洗浴结束", "没有可靠时刻"])
  cues.push([
    "适用偏好",
    active
      ? { remind10: "十分钟后提醒", quiet: "不打扰", keep15: "多留十五分钟", off: "洗完希望关" }[active.value]
      : "尚未确认",
  ])
  if (day === 11) cues.push(["额外对照夜", "仅测试，不计入七晚小结"])
  else if (day > 6) cues.push(["上周自行关闭", counts.self + " 次"])
  else cues.push(["本周开播时取暖", counts.on + " / " + counts.known + " 晚"])
  const hint =
    actual.action === "request"
      ? "本次确认忘关并请求关闭。它不能代表长期偏好。"
      : prompt
        ? "上次的问题还可以补答。不再催问，静默也不会写成偏好。"
        : question
          ? null
          : day === 8 && active
            ? "已核对本人并保存。只从答复时刻开始生效，不补发过去的提醒。"
            : reason === "wait"
              ? `还需等 ${fmt(s.advice.due - at)}。到 ${time(s.advice.due, false)} 再看取暖、占用、用水和干燥。`
              : day < 7 &&
                  s.observed.heating === true &&
                  reason === "quiet" &&
                  !active &&
                  s.control.risk.length === 0
                ? "浴室暂时无人。仅凭开着的取暖，无法分辨家人是忘关还是想多暖一会儿。"
                : s.advice.why
  const heading = prompt ? "等待本人回答" : day === 8 && active ? "已保存偏好" : policies[reason]
  const nextCheckpoint = (offset) => [10, 300, 1800, 2400, 3600, 7200].find((t) => t > offset)
  let action
  if (reason === "clarify")
    action = `<button class="primary full" data-detail="ask">${icon("user", 17)}模拟询问一次</button>`
  else if (prompt && day === 7)
    action = nav(8, 0, "暂不回答，去次日补答" + icon("next", 17), 'class="primary full"')
  else if (prompt)
    action = `<button class="primary full" data-detail="answer">回到原问题补答 ${icon("next", 17)}</button>`
  else if (day === 8 && active) action = nav(9, 0, "到周三验证偏好" + icon("next", 17), 'class="primary full"')
  else if (reason === "wait")
    action = nav(
      day,
      s.advice.due - s.start,
      "到 " + time(s.advice.due, false) + " 复查" + icon("next", 18),
      'class="primary full"',
    )
  else if (day === 6 && offset === 7200)
    action = nav(7, 0, "下一周，了解意图" + icon("next", 17), 'class="primary full"')
  else if (day >= 7 && day < 9)
    action = `<button class="primary full" data-detail="memory">查看和设置偏好 ${icon("right", 17)}</button>`
  else if (day === 11) {
    if (offset === 0 && !s.saved.some((v) => v.day === 11 && v.offset === 0))
      action = `<button data-detail="saveCut" class="primary full">保存对照夜的开播预测</button>`
    else if (offset < 7200)
      action = nav(day, nextCheckpoint(offset), "继续对照回放" + icon("next", 18), 'class="primary full"')
    else if (s.saved.some((v) => v.day === day))
      action = `<button class="primary full" data-detail="bookmarks">核对本晚预测</button>`
    else action = nav(day, 0, "回到开播，先保存判断", 'class="primary full"')
  } else if (day >= 9 && !active)
    action = `<button class="primary full" data-detail="memory">设置本人的偏好</button>`
  else if (day < 7 && offset < 1800)
    action = nav(day, 1800, "回放到开播后 30 分钟" + icon("next", 18), 'class="primary full"')
  else if (day < 7 && offset < 7200)
    action = nav(day, 7200, "查看本晚结果" + icon("next", 18), 'class="primary full"')
  else if (day < 11)
    action = nav(
      day + 1,
      0,
      (day === 10 ? "试试对照夜" : "去下一晚") + icon("next", 18),
      'class="primary full"',
    )
  else action = nav(0, 0, "返回第一晚", 'class="primary full"')
  return `<div class="row"><h2>Agent 判断</h2><button class="scopeSwitch" data-detail="memory">${icon("user", 15)}${member === "unknown" ? "身份未知" : "成员 " + member} ${icon("down", 13)}</button></div>
 <div class="choiceReport ${reason}"><div>${icon(reason === "wait" ? "clock" : reason === "quiet" ? "moon" : "eye", 23)}<strong>${heading}</strong>${status("仅观察")}</div><p>${esc(hint || s.advice.why)}</p></div>
 <div>${cues.map((v) => row(...v)).join("")}</div>
 <div class="row consultLinks">${jump("对比策略", "data-detail=policy")}${jump("记忆与撤销", "data-detail=memory")}</div>
 <div class="actionStack"><div class="consultActions">${action}${reason === "wait" ? '<button data-run="cancel">这次不用</button>' : ""}</div>
 <div class="consultFine">${icon("shield", 15)}已记录 ${s.recommendations.length} 次影子建议 · 未发提醒或指令</div>
 </div>`
}

function forecast(s, branch) {
  const f = s.forecast
  const btn = `<button class="link" data-detail="models">${esc(names[s.model] || "未知模型")} · 调整 ${icon("tune", 16)}</button>`
  if (!f.available)
    return `<section class="card future"><div class="row"><h2>状态预测已降级</h2>${btn}</div><p class="note">${esc(f.reason)}</p><button data-option="restore">重新启用默认模型</button></section>`
  const path = f.future[branch] || f.future.quiet
  const signals = [
    ["通常", "遮住取暖相关输入，估计现在是否在取暖", "typical", f.typical],
    ["10 秒", "取暖仍开启", "on10s", path.on10s],
    ["5 分钟", "浴室有人", "bath5m", path.bath5m],
    ["30 分钟", "用户自行关闭", "self30m", path.self30m],
    ["2 小时", "累计取暖", "duration2h", path.duration2h],
  ]
  return `<section class="card future">
 <div class="row"><div class="flex"><h2>从现在推演</h2>${status("合成模型")}</div>${btn}</div>
 <div class="branchOptions"><div class="tabs">${Object.entries(defaults)
   .map(
     ([k, text]) =>
       `<button data-branch="${k}" aria-pressed="${k === branch}">${text}${!s.branches.includes(k) ? icon("info", 14) : ""}</button>`,
   )
   .join("")}</div>
 ${jump("全部预测与依据", 'data-detail="future"')}</div>
 <div class="forecasts">${signals
   .map(
     ([title, desc, k, v]) => `<button class="metric" title="${desc}" data-detail="future">
 <span>${title}</span><b>${metric(k, v)}</b><div><i style="width:${v == null ? 0 : v * 100}%"></i></div>
 <small>${k === "typical" ? "通常取暖 · 遮挡估计" : desc}</small></button>`,
   )
   .join("")}</div>
 <p class="fNote">${icon("info", 15)} ${branch === "quiet" ? "安静分支仍允许家人和定时器改变状态。" : "这是条件推演。没有观察到未选分支的结果。"}${!s.observed.heating || branch !== "quiet" ? "仅在明确开着且无干预时估计自行关停。" : ""}${s.mask !== "none" || s.edges.length ? "已应用额外遮挡。" : ""}
 <a href="#study">模型实测 ${icon("right", 14)}</a></p></section>`
}
function archive(s) {
  const a = s.diary
  const halfHour = () => {
    if (s.clock.member !== "U") return "不能代入其他成员"
    if (s.actual.within != null) return s.actual.within ? "半小时内自行关闭" : "超过半小时才自行关"
    if (s.actual.prompted || s.actual.action === "remind") return "提示已介入"
    if (s.actual.self) return "缺少关停时刻"
    if (s.actual.action === "fork") return "现场已改变"
    if (s.actual.on !== true) return s.actual.on == null ? "开播读数未知" : "开播时已关"
    return s.clock.offset === 7200 ? "缺少可核对的操作" : "待确认"
  }
  const results = [
    ["开播仍在取暖", a.on, a.known],
    ["自行关闭", a.self, a.on],
    ["半小时内关闭", a.within, a.timed],
  ]
  const rowHistory = (d) => {
    const text = d.self
      ? d.timed !== null
        ? fmt(d.timed) + "后自行关"
        : "睡前自行关 · 时刻未知"
      : d.prompted
        ? "提示后请求关闭"
        : d.action === "remind"
          ? "已提示"
          : d.action === "fork"
            ? "独立分支"
            : d.on == null
              ? "取暖未知"
              : d.on
                ? "未见自行关停"
                : "开播已关"
    return `<button class="historyNight" data-day="${d.day}" data-seek="0"><b>${s.days[d.day]}</b><span>${time(d.opening, false)}</span>
   <i class="nightLine"><i style="width:${d.timed ? (d.timed * 100) / 3600 : 0}%"></i></i><small>${text}</small></button>`
  }
  return `<div class="watchBottom">
  <section class="card watchBox"><div class="row"><h2>七晚小结</h2>${nav(6, 7200, "看完整周" + icon("right", 14), 'class="link"')}</div>
  <div class="countGrid">${results.map(([text, n, total]) => `<div><b>${total ? n : "—"} <span>/ ${total || "—"}</span></b><small>${text}</small></div>`).join("")}</div>
  ${a.rows.map(rowHistory).join("")}
  <p class="note">只统计已到达的记录。${s.clock.member === "U" ? "" : "故事中的操作人是 U，不用于当前成员的个人判断。"}第三项仅含可核实耗时的自行关闭，含第 30 分钟。${a.prompted ? "提示后请求不计入自行关闭。" : ""}</p></section>
  <section class="card watchBox"><div class="row"><h2>当晚记录</h2>${jump("保存的判断", "data-detail=bookmarks")}</div>
  <ol class="nightEvents">${s.events.map((v) => `<li><b>${v.kind === "untimed" ? "事后补记" : time(s.start + v.time)}</b><span>${esc(v.text)}${v.version ? `<small>绑定 v${v.version}</small>` : ""}${v.illustration && !v.version ? "<small>演示补充</small>" : ""}</span></li>`).join("")}
  ${s.recommendations.map((v) => `<li><b>${time(v.at)}</b>记录一次影子建议，未对外发送。</li>`).join("")}</ol>
  ${recap(s)}
  <div class="chosenState">${row("开播重算 · 半小时内自行关", metric("self30m", s.opening.future.quiet?.self30m))}
  ${row("可核对的结果", halfHour())}</div>
  <div class="dialogBtns">${detailButton("saveCut", "保存当前判断", "history")}${detailButton("reset", "重置回放", "reset")}</div></section>
 </div>`
}
function present(s, title, body) {
  sheet(title, body)
  $("#sheet .sheetContent").dataset.replayRevision = String(s.revision)
}
function showEvidence(s, k) {
  const obj = s.facts[k]
  const [, name] = thermals[k]
  const q = obj.evidence[0]
  const header = `<div class="row"><b>${name} · ${label(s, k)}</b>${status(whyStatus[obj.validity] || "缺测")}</div>`
  present(
    s,
    "查看观测",
    `${header}<p class="note">本晚的电表、温湿度和传感器细节使用合成读数。当前时刻 ${time(s.clock.at)}，拓扑 v${s.clock.version}。</p>
 ${q ? `<code>${esc(q.entity)}</code>${row("实际采样", time(q.observed_at))}${row("到达", time(q.received_at))}${row("可见", time(q.available_at))}${row("时效上限", q.ttl + " 秒")}${row("来源链", q.lineage)}<button class="link" data-room-id="${esc(q.object_id)}">查看空间对象 ${icon("right", 15)}</button>` : "没有通过绑定检查的读数。"}
 <h3>同一时刻</h3><div class="otherObs">${Object.keys(thermals)
   .map(
     (i) =>
       `<button data-observe="${i}" aria-pressed="${k === i}">${thermals[i][1]}<b>${label(s, i)}</b></button>`,
   )
   .join("")}</div>
 <details><summary>原始观测记录</summary>${jsonBlock(obj)}</details>`,
  )
}
function showEdit(s) {
  const cfg = s.settings
  const fields = ["heating", "occupied", "water", "drying", "vent", "playing"]
    .map((k) =>
      field(thermals[k][1], `name="${k}"`, options(k === "occupied" ? instruments : readings, cfg[k])),
    )
    .join("")
  const switches =
    toggle("exception", "这次留着，不打扰", cfg.exception) + toggle("paused", "本次已手动接管", cfg.paused)
  const wiring = field(
    "取暖分路",
    'name="shared"',
    options(
      { unknown: "未核实", separate: "已核实可单独关闭", shared: "与照明共用电源" },
      cfg.shared == null ? "unknown" : cfg.shared ? "shared" : "separate",
    ),
  )
  present(
    s,
    "改变当前现场",
    `<p class="note">从 ${time(s.clock.at)} 分叉。之前的观测保留，之后不再沿用故事中的关停和答复。</p>
 <form id="changeNight">${fields}${wiring}
 <label class="field">开播前几分钟洗完<input type="number" name="end_age" min="0" max="120" step="1" placeholder="未知" value="${cfg.end_age ?? ""}"></label>
 <div class="checks">${switches}</div><button class="primary full">应用到本晚</button></form>
 <div class="dialogBtns">${s.modified ? `<button data-run="restore">还原本段修改</button>` : ""}<button data-run="replace">模拟更换设备</button></div>
 <p class="note">当前浴霸绑定 v${s.clock.version}。换机从此刻生效，旧偏好与请求仅在原绑定下可查。新设备当晚无初始回报，分路待核实。还原修改会保留换机记录。</p>`,
  )
}
function showModels(s) {
  let labels = Object.fromEntries(s.models.map((k) => [k, names[k]]))
  present(
    s,
    "调整预测",
    `<p class="note">状态模型只读观测。切换模型或关系不会修改事实、授权或偏好。确定性基线使用一次拟合，神经模型展示种子 37。</p>
 <form id="adjustModels">${field("状态预测", 'name="model"', options(labels, s.model))}
 ${field("偏好对照", 'name="head"', options(headTypes, s.head))}
 ${field("额外遮挡", 'name="mask"', options(failures, s.mask))}
 <div id="relations" ${!Object.keys(s.forecast.gates).length ? "hidden" : ""}><h3>暂时断开图关系</h3>
 <p class="note">右侧倍数为此刻相对固定边的平均调制强度，不能据此推断因果。</p>
 <div class="edgeChecks">${edges.map((label, i) => `<label><input type="checkbox" name="edge" value="${i}" ${preset(s.edges.includes(i))}>${label}<small>${s.forecast.gates[i] != null ? s.forecast.gates[i].toFixed(2) + "×" : ""}</small></label>`).join("")}</div></div>
 ${toggle("fail", "模拟预测失效", s.fail)}
 <button class="primary full">用当前现场重新计算</button></form>
 <button data-option="restore">恢复默认模型</button> <a class="learnMore" href="#study">比较实验 ${icon("right", 15)}</a>`,
  )
}

function showMemory(s, withQuestion = false) {
  const m = s.memory,
    p = m.preference,
    q = m.questions.find((v) => v.open)
  const who = s.clock.member
  const status = `<p class="note">仅适用于当前成员观影时的浴室取暖 · 绑定 v${s.clock.version}。偏好可撤销，不包含设备控制权。</p>`
  const save = `<details ${withQuestion ? "" : "open"}><summary>${p ? "修改设置" : "直接保存偏好"}</summary>
 <form id="preferenceForm">${field("长期选择", 'name="value"', options(choices, p?.value || "remind10"))}
 ${toggle("explicit", "本人确认，在这个情境保存 90 天", false)}
 <button class="primary full">保存到当前成员</button></form></details>`
  const answer = `<form id="answerForm"><h3>${esc(q?.id)} · 回答原问题</h3>
 <p class="note">通常希望取暖开到什么时候？提醒和关停权限各自单独确认。</p>
 <input type="hidden" name="id" value="${esc(q?.id)}">
 ${field("想法", 'name="value"', options(choices, "remind10"))}
 ${toggle("save", "本人确认，也保存为今后 90 天的偏好", false)}
 <button class="primary full">提交这次回答</button>
 <small>不勾选只回应当次。选择保留或不打扰会取消本晚后续建议。</small></form>`
  const permissions =
    who === "unknown"
      ? '<p class="note">身份待核实，无法检索或改写个人记忆。</p>'
      : !m.editable
        ? '<p class="note">当前是历史回看。请前往最近一次修改之后再编辑。</p>'
        : (q ? answer : "") + save
  present(
    s,
    "成员与记忆",
    `${field("当前成员", 'id="who"', options({ U: "成员 U", V: "成员 V", unknown: "身份未知" }, who))}
 ${status}
 <div class="prefBadge">${
   p
     ? `<b>${choices[p.value]}</b><small>明确保存 · 来源 ${p.origin === "settings" ? "主动设置" : esc(p.origin)} · ${p.remind === true ? "最多一次，仅作影子记录" : "不包含提醒许可"}</small>
 ${m.editable ? '<button class="danger" data-run="revoke">撤销偏好</button>' : ""}`
     : "<b>没有适用的确认偏好</b>"
 }</div>
 ${field("七天询问预算", `id="questionLimit" ${who === "unknown" ? "disabled" : ""}`, options({ 0: "不主动询问", 1: "每人一次" }, m.budget))}
 ${row("剩余次数", m.remaining)}
 ${m.budget_from != null ? row("预算生效", new Date((m.budget_from + 8 * 3600) * 1000).toISOString().slice(5, 10) + " " + time(m.budget_from)) : ""}
 <button class="link" data-global="export">${icon("download", 16)}核对并导出回放</button>
 ${m.questions.map((v) => row(v.id + " · " + time(v.at, false), v.answered ? "已回答" : v.open ? "未回复，可补答" : "已失效")).join("")}
 ${permissions}
 ${who !== "unknown" ? '<button class="danger" data-detail="forget">清除本人的记忆与判断</button>' : ""}`,
  )
}
function showPolicy(s) {
  const p = s.hypotheses
  const preference = s.memory.preference
  const table = Object.entries({ agent: "只看行为", memory: "加上确认记忆", head: "记忆与预测头" })
    .map(([k, title]) => {
      const data = p[k]
      if (!data) return ""
      return `<section class="caseEvent"><h3>${title}</h3>${["goal", "value", "delay10"]
        .map((task, idx) => {
          const source = points[data[["goal_basis", "value_basis", "timing_basis"][idx]]]
          const known = data.decided[task]
          const text =
            source === "仍然未知"
              ? "未知"
              : (known ? (data[task] > 0.5 ? "倾向是" : "倾向否") : "未确定") +
                " · " +
                prob(data[task]) +
                " · " +
                source
          return row(tasks[task], text)
        })
        .join("")}${row("内部复核候选", data.review ? "列入" : "不列入")}</section>`
    })
    .join("")
  present(
    s,
    "对比 Agent 判断",
    `<p>${s.clock.member === "unknown" ? "成员尚未核实，不套用个人偏好。" : `成员 ${s.clock.member} 在观影时，过去七晚可核实 ${s.history.n} 次静默关停耗时，其中 ${s.history.yes} 次在半小时内。`}</p>
 <p class="note">百分比是本地策略的估计。已确认设置用 90% 或 10% 表示评分倾向，保持原意不变。未回答不提供任何标签。</p>
 ${table}
 <h3>实际依据</h3><p>${preference ? choices[preference.value] : "没有明确偏好。"} ${esc(s.advice.why)}</p>
 <p class="note">内部复核不触发提醒。判断目标、提醒价值和等待时长相互独立。受邀人未回复时仍保留未知。</p>
 <div class="dialogBtns">${detailButton("memory", "管理记忆", "user")}${detailButton("models", "调整模型", "tune")}</div>`,
  )
}
function showFuture(s, branch) {
  const f = s.forecast,
    p = f.future[branch]
  if (!p) return toast("缺少可推演的观测或模型")
  present(
    s,
    "全部预测与依据",
    `<h3>通常状态</h3>
 ${row("此时取暖通常开启", prob(f.typical, 1))}
 <p class="note">从所有时刻遮掉取暖、功率和历史关停，排除同源面板副本。此项不能作为实际开关读数。</p>
 <h3>${defaults[branch]} · 从 ${time(s.clock.at)} 算起</h3>
 ${Object.entries(p)
   .map(([k, v]) => row(tasks[k], metric(k, v)))
   .join("")}
 <p class="note">自行关闭仅在已确认取暖开、成员明确且保持安静时估计。耗时只在后续能核验本人关停时有意义。控制分支只作推演，不能证明介入引起变化。</p>
 <h3>支撑与未知</h3>
 ${["heating", "occupied", "water", "drying", "meter"].map((k) => row(thermals[k][1], label(s, k))).join("")}
 ${row("预测器", names[f.model])}
 ${row("附加遮挡", failures[s.mask])}
 <div class="dialogBtns">${detailButton("models", "设置模型", "tune")}${detailButton("policy", "判断意图", "user")}</div>`,
  )
}
function branchDetail(s, k) {
  if (k === "heat_only") {
    present(
      s,
      "推演只关取暖",
      `<p>只比较虚拟轨迹，不调用设备。观影意图、提醒偏好和关停请求互相独立。</p>
     <h3>当前校验</h3><ul>${s.control.blocked.map((v) => `<li>${esc(v)}</li>`).join("")}</ul>
     <p class="note">保留照明、换气和保护功能。模拟请求仅在本晚本成员有效。60 秒后、换机或现场与对话变化后都需重新核对。</p>
     <button class="primary full" data-run="request" ${s.clock.member === "unknown" ? "disabled" : ""}>模拟本人请求只关取暖</button>
     ${detailButton("edit", "修改现场", "tune")}`,
    )
  } else
    present(
      s,
      "暂不推演提醒",
      `<p>${esc(s.control.risk.join("、") || "本人已保存观影时不打扰。")}</p>${detailButton("edit", "改变现场", "tune")}${detailButton("memory", " 我的偏好", "user")}`,
    )
}
function askDetail(s) {
  present(
    s,
    "模拟询问",
    `<p>上周有几次你开始看电视后，又手动关了浴室取暖。洗完澡后，你通常希望取暖开到什么时候？每次不同也可以。</p>
 <p class="note">仅在应用内模拟。未回答时不催问，原问题保留 14 天。七天预算剩余 ${s.memory.remaining} 次。</p>
 <div class="dialogBtns"><button data-close>暂时不问</button><button class="primary" data-run="ask">向虚拟成员询问一次</button></div>`,
  )
}
export async function mount(root, initial, send) {
  root.classList.add("watchRoot")
  root.innerHTML = shell()
  let s = initial,
    branch = "quiet",
    timer,
    playing = false,
    disposed = false,
    clockToken = 0,
    reviewingStep = false
  const scene = pairScene($("#pairScene", root), await request("model"), s)
  const abort = new AbortController()
  const slider = $("#cursor", root)
  const set = (query, text) => {
    $(query, root).innerHTML = text
  }
  function playback() {
    set(
      "#steps",
      `<div class="steps">${tool("left", "上一时点", "data-move=-1")}${tool(playing ? "pause" : "play", playing ? "暂停回放" : "按时点播放", 'data-move="toggle"')}${tool("right", "下一时点", "data-move=1")}</div>`,
    )
  }
  function stop() {
    clockToken++
    clearTimeout(timer)
    if (!playing) return
    playing = false
    if (!disposed) playback()
  }
  function showTime(t) {
    const d = s.clock.day
    const virtual = t + s.start
    slider.style.setProperty("--cursor", (t * 100) / 7200 + "%")
    slider.setAttribute("aria-valuetext", time(virtual))
    set("#playclock", `<small>${s.days[d]} · ${s.modified ? "分支" : "回放"}</small><b>${time(virtual)}</b>`)
  }
  let moving = 0,
    preview = false,
    switching = null,
    declined = false
  const notice = $("#seekStatus", root)
  function activity() {
    const waiting = moving > 0 || preview
    root.toggleAttribute("data-seeking", waiting)
    root.setAttribute("aria-busy", String(waiting || !!switching))
    notice.hidden = !waiting
    notice.textContent = waiting ? (preview ? "松开后读取这个时刻" : "正在读取所选时刻…") : ""
  }
  function stale(el) {
    const source = el.closest("[data-replay-revision]")
    if (source && (+source.dataset.replayRevision !== s.revision || !$("#sheet").open)) {
      discardSheet()
      toast("记录已变化，请重新打开。")
      return true
    }
    if (moving || preview || switching) {
      if (switching) declined = true
      toast("场景或成员正在切换，本次操作没有提交。")
      return true
    }
    return false
  }
  function display(state) {
    if (disposed) return
    if (s.clock.at !== state.clock.at || s.clock.member !== state.clock.member) dismissToast()
    if (s.revision !== state.revision) {
      const source = $("#sheet [data-replay-revision]")
      if ((source && !source.contains(switching)) || ($("#sheet .verification") && !reviewingStep))
        discardSheet()
    }
    s = state
    if (!s.branches.includes(branch)) branch = "quiet"
    scene.update(s)
    set("#watchBar", days(s))
    set("#readings", badges(s))
    set("#fastFacts", quick(s))
    slider.value = s.clock.offset
    showTime(s.clock.offset)
    set(
      ".markTimes",
      [0, 1800, 3600, 5400, 7200].map((t) => nav(s.clock.day, t, time(s.start + t, false))).join(""),
    )
    playback()
    set("#consult", agent(s))
    set("#future", forecast(s, branch))
    set("#archive", archive(s))
  }
  async function seek(day, offset) {
    preview = false
    moving++
    activity()
    try {
      return await send("seek", { day, offset })
    } finally {
      moving--
      if (!disposed) activity()
    }
  }
  const next = (direction) => {
    const { offset } = s.clock,
      marks = direction > 0 ? s.ticks : s.ticks.slice().reverse()
    return marks.find((x) => (x - offset) * direction > 0) ?? (direction > 0 ? 7200 : 0)
  }
  async function go() {
    if (!playing || disposed) return
    let token = clockToken
    const ok = await seek(s.clock.day, s.clock.offset >= 7200 ? 0 : next(1))
    if (token !== clockToken || disposed) return
    if (!ok || s.clock.offset >= 7200) stop()
    else timer = setTimeout(() => go().catch(stop), 1450)
  }
  slider.addEventListener(
    "input",
    () => {
      stop()
      dismissToast()
      preview = +slider.value !== s.clock.offset
      activity()
      showTime(+slider.value)
    },
    { signal: abort.signal },
  )
  slider.addEventListener(
    "pointercancel",
    () => {
      if (preview) {
        preview = false
        slider.value = s.clock.offset
        showTime(s.clock.offset)
        activity()
      }
    },
    { signal: abort.signal },
  )
  const update = async (action, payload = {}, message) => {
    if (await send(action, payload)) {
      close()
      if (message) toast(message)
      return true
    }
    return false
  }
  async function listener(el) {
    const d = el.dataset
    if (d.day == null && !d.move && stale(el)) return
    if (d.review != null) {
      stop()
      if (reviewingStep) return
      const i = Number(d.review),
        previous = s.saved[i]
      const panel = el.closest(".verification")
      if (!previous || +panel.dataset.view !== s.revision) {
        close()
        toast("回放已更新，请重新打开判断")
        return
      }
      if (d.tab) return review(s, failures, policies, i, d.tab, `[data-tab="${d.tab}"]`)
      const offset = Number(d.step)
      const wanted = previous.at + offset - previous.offset
      reviewingStep = true
      const chooser = $("#reviewChoice")
      chooser.disabled = true
      let ok
      try {
        ok = await seek(previous.day, offset)
      } finally {
        reviewingStep = false
        chooser.disabled = false
      }
      if (!ok && panel.isConnected && +panel.dataset.view !== s.revision) close()
      if (ok && panel.isConnected && $("#sheet").open) {
        if (s.clock.at !== wanted || s.saved[i]?.at !== previous.at || s.clock.version !== previous.version) {
          close()
          toast("当前绑定无法查看原判断")
        } else review(s, failures, policies, i, "one", "#reviewChoice")
      }
      return
    }
    if (d.move === "toggle") {
      if (playing) return stop()
      playing = true
      playback()
      return go()
    }
    stop()
    if (d.move) return seek(s.clock.day, next(+d.move))
    if (d.observe) return showEvidence(s, d.observe)
    if (d.caseid) return log.inspect(d.caseid, +d.cut)
    if (d.day != null) {
      if (+d.day !== s.clock.day) branch = "quiet"
      return seek(+d.day, +d.seek)
    }
    if (d.option === "restore")
      return update("options", {
        model: s.study_default,
        fail: false,
        edges: [],
        mask: "none",
        head: "compact",
      })
    if (d.branch) {
      if (!s.branches.includes(d.branch)) return branchDetail(s, d.branch)
      branch = d.branch
      set("#future", forecast(s, branch))
      return
    }
    if (d.run === "request") {
      if (await update("request")) {
        if (s.branches.includes("heat_only")) {
          branch = "heat_only"
          set("#future", forecast(s, branch))
          toast("仅推演只关取暖，不会发送命令")
        } else branchDetail(s, "heat_only")
      }
      return
    }
    if (d.run) {
      const text = {
        restore: "已还原当前绑定下的本晚修改",
        ask: "已问一次，可以稍后补答",
        revoke: "偏好已撤销",
        replace: "已换机，请核实新回报和分路能力",
        reset: "七晚回放已重置",
        forget: "已清除本人记忆与判断",
        cancel: "当次建议已取消，保存的设置不变",
      }
      return update(d.run, {}, text[d.run])
    }
    switch (d.detail) {
      case "memory":
        return showMemory(s)
      case "answer":
        return showMemory(s, true)
      case "policy":
        return showPolicy(s)
      case "edit":
        return showEdit(s)
      case "models":
        return showModels(s)
      case "ask":
        return askDetail(s)
      case "future":
        return showFuture(s, branch)
      case "saveCut":
        return update("bookmark", {}, "已保存，可在当晚记录中查看")
      case "bookmarks":
        return review(s, failures, policies)
      case "forget":
        return present(
          s,
          "清除本人记忆",
          '<p>删除该成员在本次回放中所有绑定的提问、确认偏好和保存的判断。已导出的副本不受影响。</p><div class="dialogBtns"><button data-close>返回</button><button class="danger" data-run="forget">确认清除</button></div>',
        )
      case "reset":
        return present(
          s,
          "重置七晚回放",
          '<p>将删除这次回放的修改、问题和个人偏好。卧室任务不受影响。</p><div class="dialogBtns"><button data-close>返回</button><button class="danger" data-run="reset">重置回放</button></div>',
        )
    }
  }
  async function change(el) {
    stop()
    if (el === slider) return seek(s.clock.day, +slider.value)
    if (stale(el)) return
    if (el.id === "reviewChoice") return review(s, failures, policies, +el.value, "one", "#reviewChoice")
    if (el.id === "caseChoice") return log.inspect(el.value, +el.dataset.index)
    if (el.id === "who" || el.id === "questionLimit") {
      const switched = el.id === "who"
      const change = switched ? { member: el.value } : { limit: +el.value }
      switching = el
      // Keep the displayed owner aligned with the still-visible form until acknowledged.
      el.value = switched ? s.clock.member : String(s.memory.budget)
      el.disabled = true
      activity()
      try {
        const ok = await send(switched ? "focus" : "budget", change)
        if (ok && !disposed && el.isConnected && $("#sheet").open) showMemory(s)
      } finally {
        switching = null
        if (declined && !disposed) toast("场景或成员已改变，本次操作没有提交。")
        declined = false
        el.disabled = false
        if (!disposed) activity()
      }
    }
    if (el.name === "model") {
      $("#relations")
        .querySelectorAll("small")
        .forEach((v) => {
          v.hidden = s.model !== el.value
        })
      $("#relations").hidden = ![
        "entity_gate",
        "entity_static",
        "object_gate",
        "object_static",
        "object_weight",
      ].includes(el.value)
    }
  }
  async function submit(form) {
    if (stale(form)) return
    const data = new FormData(form),
      values = Object.fromEntries(data)
    switch (form.getAttribute("id")) {
      case "changeNight": {
        const edit = { ...values, end_age: values.end_age === "" ? null : Number(values.end_age) }
        edit.shared = values.shared === "unknown" ? null : values.shared === "shared"
        for (const key of ["paused", "exception"]) edit[key] = data.has(key)
        for (const k in edit) if (s.settings[k] === edit[k]) delete edit[k]
        if (!Object.keys(edit).length) return close()
        return update("edit", edit, "已进入本晚的独立分支")
      }
      case "adjustModels":
        return update(
          "options",
          {
            model: values.model,
            head: values.head,
            mask: values.mask,
            fail: data.has("fail"),
            edges: $("#relations").hidden ? [] : data.getAll("edge").map(Number),
          },
          "已重新计算",
        )
      case "preferenceForm":
        if (!data.has("explicit")) {
          form.elements.explicit.required = true
          form.reportValidity()
          return
        }
        return update("save", { value: values.value, explicit: true }, "偏好已明确保存，未授予设备控制权")
      case "answerForm":
        return update(
          "answer",
          { id: values.id, value: values.value, save: data.has("save") },
          data.has("save") ? "已归到原问题，从此刻生效" : "只用于当次回答，没有保存偏好",
        )
    }
  }
  $("#sheet").addEventListener("close", () => log.stop(), { signal: abort.signal })
  document.addEventListener(
    "visibilitychange",
    () => {
      if (document.hidden) stop()
    },
    { signal: abort.signal },
  )
  document.addEventListener(
    "click",
    (e) => {
      if (e.target.closest("[data-global], [data-room-id],nav")) stop()
    },
    { signal: abort.signal, capture: true },
  )
  display(initial)
  return {
    render: display,
    listener,
    change,
    submit,
    dispose() {
      disposed = true
      dismissToast()
      stop()
      scene.dispose()
      log.stop()
      abort.abort()
    },
  }
}
