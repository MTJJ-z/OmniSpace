import { icon } from "./common.js"
import {
  value,
  mods,
  clipped,
  title,
  surfaces,
  scenarios,
  opts,
  names,
  horizons,
  pct,
  tabs,
  select,
  cutSelect,
} from "./roomWords.js"
import { ago, flow } from "./roomFlow.js"

function controls(m, s, f) {
  const allowed = Object.keys(m.mods).filter(
    (k) => s.task !== "typical" || !m.masked.includes(m.mods[k]?.[0]),
  )
  const step = (dir, edge) =>
    `<button aria-label="${dir < 0 ? "上" : "下"}一段" data-r-step="${dir}" ${edge ? "disabled" : ""}>${icon(dir < 0 ? "left" : "right", 16)}</button>`
  const items = Object.fromEntries(
    Array.from({ length: m.rows }, (_, i) => [i + 1, `片段 ${String(i + 1).padStart(2, "0")} / ${m.rows}`]),
  )
  return `<div class="rrToolbar">
    <div class="rrPages">${step(-1, s.item <= 1)}<select id="rrItem" aria-label="选片段">${opts(items, s.item)}</select>${step(1, s.item >= m.rows)}</div>
    ${select("Scene", "观测条件", clipped(surfaces, m.cases), s.scene)}
    ${select("Change", "试改一项", clipped(mods, allowed), s.edit)}
    <button data-r-act="restore" class="outline">${icon("reset", 16)}还原</button>
 </div>`
}

function figure(p, label, digits, key = "") {
  return `<div class="rrFigure ${key}"><small>${label}</small><b>${pct(p, digits)}</b></div>`
}
function outcome(s, f, full, masked) {
  const seen = Object.hasOwn(f, "observed")
  const edited = s.edit !== "full"
  let text = "只核对本片段所选时刻的独立模拟记录。"
  if (edited) text = "你改了一个读数。这个假设没有对应的实况，暂不打分。"
  if (seen) {
    if (f.observed == null) text = "<b>无法核实</b> · 该时刻缺少经核实的结果，不计为关。"
    else {
      const loss = (v) => (v == null ? "—" : ((v - f.observed) ** 2).toFixed(4))
      text = `<b>核验为${f.observed ? "开" : "关"}</b> · 概率平方误差 ${loss(full)}${s.cut === "base" ? "" : " → " + loss(masked)}，越低越好。`
    }
  }
  const key = edited ? "undo" : seen ? "hide" : "check"
  return `<div class="rrOutcome ${seen ? "rrSeen" : ""}"><div role="status">${text}</div><button class="${seen || edited ? "outline" : "primary"}" data-r-act="${key}">${edited ? "撤销修改" : seen ? "收起核验" : "核对实况"}${icon(seen ? "up" : "right", 15)}</button></div>`
}
function predict(m, s, f) {
  const full = f.scores[s.arm]?.[s.task],
    masked = f.masked?.[s.task]
  const plain = s.cut === "base"
  const delta = full != null && masked != null ? 100 * (masked - full) : null
  const digits =
    delta === null || Math.abs(delta) >= 0.25
      ? 1
      : pct(full, 2) === pct(masked, 2) && Math.abs(delta) >= 0.005
        ? 3
        : 2
  const subtitle = plain
    ? "选择一条边或一组信号，查看遮挡后的变化。"
    : delta == null
      ? "这次无法完成遮挡比较。"
      : Math.abs(delta) < 0.005
        ? "遮挡前后相差不到 0.005 个百分点。"
        : `遮挡后${delta > 0 ? "上升" : "下降"} <b>${Math.abs(delta).toFixed(2)}</b> 个百分点。`
  const typical = s.task === "typical"
  const moment = s.task === "on5m" ? "5 分钟" : s.task === "on30m" ? "30 分钟" : horizons[s.task]
  const q = typical ? "此刻通常会开着取暖吗？" : `${moment}后取暖会开着吗？`
  return `<section class="card rrCard rrForecast">
    <div class="rrHead"><span class="rrCaption">${icon("flame", 16)}浴室 A · 取暖概率</span><button class="link" data-r-act="forecast">${icon("info", 15)}怎样读</button></div>
    <h2>${q}</h2>
    ${tabs("task", horizons, s.task, "选择预测时刻")}
    <div class="rrAnswer ${digits > 1 ? "rrFine" : ""}">
      ${figure(full, "完整图", digits)}
      <span>${icon("next", 20)}</span>
      ${figure(masked, plain ? "待选遮挡" : "遮挡后", digits, "rrSecondary")}
    </div>
    <div class="rrMeters"><span style="width:${(full ?? 0) * 100}%"></span><span style="width:${(masked ?? 0) * 100}%"></span></div>
    <p class="rrDiff">${subtitle}</p>
    <div class="rrPair">
      ${select("Model", "关系模型", clipped(names, m.graphs), s.arm)}
      ${cutSelect("Cut", m, s.cut)}
    </div>
    <div class="rrShortcuts"><button class="link" data-r-act="swap">换成${s.arm.startsWith("object") ? " Entity" : " Object"} 粒度 ${icon("right", 15)}</button>
       <button class="link" data-r-cut="${plain ? "meter" : "base"}">${plain ? "试切功率边" : "恢复所有连接"}</button>
    </div>
    ${outcome(s, f, full, masked)}
  </section>`
}

function inputs(m, s, f) {
  const row = (j) => {
    const values = f.rows[j]
    const changed = m.mods[s.edit]?.[0] === j
    return `<button data-r-signal="${j}" class="rrHistoryRow ${changed ? "rrEdited" : ""}"><b>${title(m, j)}</b>
    ${values ? values.map((sample, k) => `<span class="${sample[2] ? "rrNoRead" : ""} ${k === 3 ? "rrLatest" : ""}">${value(m, j, sample)}</span>`).join("") : '<span class="rrHidden">四帧均已遮住</span>'}${icon("right", 13)}</button>`
  }
  const list = m.roles.map((_, j) => j).filter((j) => m.zones[j] === Number(s.zone))
  const n = f.rows.filter((a) => a?.[3]?.[2] === 0).length
  const seen = f.rows.filter(Boolean).length
  const count = `${n} / ${seen} 路有效`
  const timeline = `<div class="rrHistoryRow rrHistoryHead"><span>通道</span>${m.frames.map((t) => `<span>${ago(t)}</span>`).join("")}<span></span></div>`
  return `<section class="card rrCard">
  <div class="rrHead"><h2>当时能看到什么</h2><small>${count}</small></div>
  <p class="rrNote">${scenarios[s.scene]}${["main", "shifted"].includes(s.scene) ? " 本段情境为「" + surfaces[f.original] + "」。" : ""}${s.edit !== "full" ? "仅改最后一帧。" : ""}</p>
  ${s.task === "typical" ? '<p class="rrAlert">典型任务已遮住两间浴室的取暖和功率，包括历史与缺测标记。</p>' : ""}
  <div class="rrSpaceTabs">${tabs("zone", { 0: "浴室 A", 1: "浴室 B", 2: "公共信息" }, s.zone, "查看信号来源")}</div>
  <div class="rrTimes">${timeline}${list.map(row).join("")}</div>
  <p class="rrNote">点一行查看采样时间与可用性。计算仅使用当时已到且可见的观测。</p>
 </section>`
}

function lineup(m, s, f) {
  const bars = m.arms.map((k) => {
    const v = f.scores[k]?.[s.task]
    const label = k === m.selected ? "验证优选" : k === s.arm ? "当前图" : ""
    const content = `<span>${names[k]}${label ? `<small>${label}</small>` : ""}</span><i><span style="width:${(v ?? 0) * 100}%"></span></i><b>${pct(v)}</b>`
    return m.graphs.includes(k)
      ? `<button data-r-arm="${k}" aria-pressed="${k === s.arm}">${content}</button>`
      : `<div>${content}</div>`
  })
  return `<section class="card rrCard">
   <div class="rrHead"><h2>同一刻的 ${m.arms.length} 种估计</h2><small>${horizons[s.task]}</small></div>
   <p class="rrNote">都使用当前读数，保留各自完整连接。每个模型固定展示第一个种子。点图模型可切换上方实验。</p>
   <div class="rrLineup">${bars.join("")}</div>
 </section>`
}
export function play(m, s, f) {
  return `${controls(m, s, f)}
 <div class="rrBody">${predict(m, s, f)}
 <section class="card rrCard rrDiagram">${flow(m, s, f)}</section>
 </div>
 <div class="rrBody rrDetails">${inputs(m, s, f)}${lineup(m, s, f)}</div>`
}
