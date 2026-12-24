import { $, esc, icon, sheet, time, jsonBlock } from "./common.js"
import { duration, names, prob, row, tasks, edges } from "./learning.js"

const why = {
  no_prediction: "未估计",
  pending: "等待观测",
  short: "超出本晚",
  actor: "操作人不符",
  intervention: "已介入",
  fork: "现场已分叉",
  binding: "设备已变更",
  untimed: "无确切时刻",
  unconfirmed: "归因未确认",
  await_actor: "待核实关停",
  timer: "定时关闭",
  invalid: "读数不足",
  changed: "路径已改变",
  legacy: "缺少依据",
}
const sources = {
  heating: "取暖开关",
  occupied: "占用与用水",
  playing: "播放状态",
  cycle: "完整开关记录",
  self: "本人操作",
  timer: "设备定时",
}
const order = [
  "typical",
  "on10s",
  "bath5m",
  "play5m",
  "self30m",
  "self_minutes",
  "on2h",
  "reopen2h",
  "duration2h",
]
const waiting = (v) => v.status === "pending" || v.status === "await_actor"
const isDone = (v) => v.status === "verified"
const mins = (v) => Number(v.toFixed(1)) + " 分钟"
const asValue = (v, n) =>
  v.unit === "minutes" ? mins(n) : typeof n === "boolean" ? (n ? "是" : "否") : prob(n, 1)
const progress = (data) => {
  const rows = Object.values(data)
  const n = rows.filter(isDone).length
  const wait = rows.filter(waiting).length
  return `<span class="vCount"><b>已核对 ${n} 项</b><span>待核对 ${wait} · 跳过 ${rows.length - n - wait}</span></span>
 <span class="vProgress" aria-hidden="true">${order.map((k) => `<i class="${isDone(data[k]) ? "done" : waiting(data[k]) ? "wait" : "excluded"}"></i>`).join("")}</span>`
}

export function recap(s) {
  const mark = s.saved.at(-1)
  if (!mark || !s.checks?.length) return ""
  return `<button class="checkLink" data-detail="bookmarks">
  <span>${icon("report", 18)}<span><strong>核对预测</strong> · ${s.days[mark.day]} ${time(mark.at)}</span>${icon("right", 16)}</span>
  ${progress(s.checks.at(-1))}</button>`
}

function line(k, v, start) {
  const done = isDone(v)
  const at = v.offset == null ? "" : time(start + v.offset)
  const title = k === "typical" ? "当时取暖开着" : tasks[k]
  const result = done
    ? asValue(v, v.actual)
    : v.status === "intervention"
      ? v.source === "ask"
        ? "已询问"
        : "已提示"
      : why[v.status]
  const estimate = v.estimate == null ? "—" : asValue(v, v.estimate)
  const evidence = done ? sources[v.source] : waiting(v) ? "观察至" : ""
  const score = done ? (duration(k) ? "相差 " + mins(v.error) : "误差 " + v.error.toFixed(3)) : ""
  return `<tr data-verify="${k}" data-status="${v.status}">
 <th scope="row">${title}<small>${esc([evidence, at].filter(Boolean).join(" · "))}</small></th>
 <td>${estimate}</td><td>${esc(result)}<small>${score}</small></td></tr>`
}

function modelTitle(mark, masks) {
  const model = names[mark.model ?? mark.forecast.model] || "未知模型"
  const mask = mark.mask === "none" ? "" : masks[mark.mask]
  const changes = mark.edges.map((n) => edges[n])
  return [model, mask ? "遮挡" + mask : "", changes.length ? "断开 " + changes.join("、") : ""]
    .filter(Boolean)
    .join(" · ")
}
function scores(s, masks) {
  return `<p class="note">只汇总当前可见的合成回放。同一模型和遮挡设置下，每个时点每项任务只算一次。样本由你选择，不用于模型选优。</p>
 ${
   s.scores.length
     ? s.scores
         .map(
           (g) => `<div class="vGroup"><h3>${esc(modelTitle(g, masks))}</h3>
 <table class="vTable" aria-label="按任务汇总"><thead><tr><th>预测内容</th><th>样本</th><th>平均误差</th></tr></thead><tbody>
 ${order
   .filter((k) => g.metrics[k])
   .map(
     (k) =>
       `<tr data-mean="${k}"><th scope="row">${tasks[k]}</th><td>${g.metrics[k].n}</td><td>${duration(k) ? mins(g.metrics[k].mean) : g.metrics[k].mean.toFixed(3)}</td></tr>`,
   )
   .join("")}
 </tbody></table></div>`,
         )
         .join("")
     : "<p>还没有能核实的观测。</p>"
 }
 <a href="#study" class="learnMore">查看独立留出的模型实验 ${icon("right", 16)}</a>`
}

function inspect(s, index, masks, policies) {
  const mark = s.saved[index]
  const checks = s.checks[index]
  const base = mark.at - mark.offset
  const now = s.clock.at
  const next = Math.min(
    ...Object.values(checks)
      .filter(waiting)
      .map((v) => v.offset),
  )
  function step(offset, title, cls = "") {
    return `<button data-review="${index}" data-step="${offset}" class="${cls}">${title}</button>`
  }
  const buttons = [
    now > mark.at ? step(mark.offset, "回到判断时刻") : "",
    isFinite(next) && base + next > now ? step(next, "到 " + time(base + next) + " 核对", "primary") : "",
    next < 7200 && base + 7200 > now ? step(7200, "到本晚末尾") : "",
  ].join("")
  const choices = s.saved
    .map(
      (item, n) =>
        `<option value="${n}" ${index === n ? "selected" : ""}>${n + 1} · ${s.days[item.day]} ${time(item.at)} · ${esc(modelTitle(item, masks))}</option>`,
    )
    .reverse()
    .join("")
  return `<div class="vCurrent">
 <label for="reviewChoice">当时模型与保存时刻</label>
 <select id="reviewChoice">${choices}</select>
 <div class="vScope">成员 ${mark.member === "unknown" ? "待核实" : mark.member} · 绑定 v${mark.version} · ${policies[mark.advice.choice]} · 仅核对安静分支</div>
 <div class="vNow"><span>${icon("clock", 15)} 回放到 ${s.days[s.clock.day]} ${time(now)}</span>${progress(checks)}</div>
 ${buttons ? `<div class="vJourney">${buttons}</div>` : ""}
 </div>
 <table class="vTable" aria-label="本次预测核对"><thead><tr><th>预测内容</th><th>原预测</th><th>核对结果</th></tr></thead><tbody>
 ${order.map((k) => line(k, checks[k], base)).join("")}
 </tbody></table>
 <details><summary>当时的输入与预测</summary>
 ${row("预测设置", modelTitle(mark, masks))}${row("当时判断", policies[mark.advice.choice])}
 ${jsonBlock(mark)}</details>
 <p class="note">只列本成员、本绑定在回放时刻及以前的记录。每人最多保留 24 条，含修改前的自动记录。看不到其他分支的真实结果。</p>`
}

export function review(s, masks, policies, index = s.saved.length - 1, tab = "one", focus) {
  const has = !!s.saved[index] && s.checks?.[index]
  const tabs = `<div class="tabs vTabs">${[
    ["one", "逐项核对"],
    ["all", "累计误差"],
  ]
    .map(
      ([k, t]) => `<button data-tab="${k}" data-review="${index}" aria-pressed="${tab === k}">${t}</button>`,
    )
    .join("")}</div>`
  const body = has
    ? tabs +
      (tab === "all" ? scores(s, masks) : inspect(s, index, masks, policies)) +
      `<details><summary>误差怎么算</summary><p>概率用 Brier 分数。实际发生记 1，没发生记 0，计算预测概率与实际值之差的平方。时长用相差的分钟数。两者越小越准。</p>
 <p>“当时取暖开着”在遮挡相关信息后估计，再与合成开关读数核对。其他时点从保存时起算。只在模拟开关记录完整时计算两小时累计时长。系统已提示或询问后，安静分支随即中止。未回复不能作为偏好或提醒评价。</p></details>`
    : `<p>此刻还没有可核对的判断。先保存一次，再推进回放，观察哪些预测能够核实。</p>`
  sheet(
    "保存的判断",
    `<section class="verification" data-view="${s.revision}">${body}<button data-detail="saveCut" class="outline full">${icon("history", 16)}保存当前判断</button></section>`,
  )
  if (focus) $(focus)?.focus({ preventScroll: true })
}
