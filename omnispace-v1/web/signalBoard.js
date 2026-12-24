import { icon, esc } from "./common.js"
import { trials, features, display, clock, delta, conclusion, sourceFor } from "./signalReport.js"

const keys = Object.keys(features)
const modes = { bench: "实验台", room: "只读采集" }
const symbols = { occupied: "有", water: "开", light: "亮" }
const events = {
  check: "核对起点",
  baseline: "订阅基线",
  excluded: "范围外对照",
  explicit: "主动开启",
  disconnected: "订阅中断",
  resync: "重新订阅",
  moved: "探头移出",
  returned: "探头移回",
  sent: "收到命令",
  duplicate: "再次复核",
  takeover: "手动关机",
  repeat: "同次再触发",
}

export const groupOf = (meta, step) =>
  Object.keys(meta.sections).find((k) => {
    const s = meta.sections[k]
    return step >= s.start && step < s.start + s.size
  })

function name(data, row) {
  if (row.action) return events[row.action] ?? features[row.action][0] + "变化"
  const prev = data.rows.at(-2)
  if (!prev) return "订阅基线"
  if (prev.version !== row.version) return "新绑定"
  if (prev.count === row.count) return "没有新增观测"
  return (
    keys
      .filter((k) => row.facts[k].events.at(-1) !== prev.facts[k].events.at(-1))
      .map((k) => features[k][0])
      .join("、") + "变化"
  )
}

function bar(meta, data, group) {
  const items = Object.keys(meta.sections).map((k, i) => {
    const label = data.view === "bench" ? trials[k] : "第 " + (i + 1) + " 段"
    return `<option value="${data.view === "bench" ? k : meta.sections[k].start}" ${k === group ? "selected" : ""}>${data.view === "bench" ? String(i + 1).padStart(2, "0") + "　" : ""}${label}</option>`
  })
  const left = `<label class="sigChooser"><span>实验片段</span><select id="sigGroup">${items.join("")}</select></label>`
  return `<div class="sigTop">${left}
   <div class="tabs">${Object.entries(modes)
     .map(
       ([v, label]) =>
         `<button data-sig-mode="${v}" aria-pressed="${v === data.view}">${icon(v === "room" ? "eye" : "lab", 16)}${label}</button>`,
     )
     .join("")}</div>
   <button class="link" data-sig="withdrawal">${icon("shield", 16)} 撤权复验</button>
 </div>`
}

function transport(meta, data, playing) {
  const step = data.index
  const row = data.rows.at(-1)
  const end = step === meta.steps - 1
  return `<section class="sigTransport card">
   <div class="sigCurrent" role="status"><small>截点 ${step + 1} / ${meta.steps}</small><strong>${name(data, row)}</strong><span>+${delta(row.at - data.since)}</span></div>
   <input id="sigRange" aria-label="回放截点" aria-valuetext="截点 ${step + 1}，${name(data, row)}" type="range" min="1" max="${meta.steps}" step="1" value="${step + 1}">
   <div class="sigBtns">
   <button data-sig-step="-1" ${step === 0 ? "disabled" : ""} aria-label="前一截点">${icon("left", 17)}</button>
   <button data-sig="play" class="primary">${icon(playing ? "pause" : end ? "reset" : "play", 16)}${playing ? "暂停" : end ? "重播" : "播放"}</button>
   <button data-sig-step="1" ${end ? "disabled" : ""} aria-label="后一截点">${icon("right", 17)}</button></div>
 </section>`
}

function pill(k, f) {
  if (f.validity !== "valid") return '<i class="sigMissing">?</i>'
  if (k === "humidity")
    return `<i class="sigHum"><span style="height:${f.value}%"></span><b>${f.value}</b></i>`
  return f.value ? `<i class="sigOn">${symbols[k]}</i>` : '<i class="sigOff">–</i>'
}

function track(meta, data, group) {
  const { start, size } = meta.sections[group]
  const latest = data.rows.at(-1)
  const selected = data.index - start
  const label = data.view === "bench" ? trials[group] : "只读快照"
  const span = latest.at - data.rows[start].at
  const heading = keys
    .map((k) => {
      const f = latest.facts[k]
      const title = features[k][0] + " · " + display(k, f)
      return `<button data-sig-fact="${k}" aria-label="${title}，查看来源"><span>${icon(features[k][1], 15)}${features[k][0]}</span>
     <b>${display(k, f)} ${icon("right", 12)}</b></button>`
    })
    .join("")
  return `<section class="card sigPanel">
    <div class="sigPanelHeading"><h2>${label}</h2><span>本段已过 <strong>${delta(span)}</strong></span></div>
    <div class="sigGrid" style="--size:${size}">
       <div class="sigLabels"><small>信号</small>${heading}</div>
       ${Array.from({ length: size }, (_, i) => {
         const j = start + i
         const row = data.rows[j]
         const title = row
           ? keys.map((k) => features[k][0] + display(k, row.facts[k])).join("，")
           : "跳转至这个截点"
         return `<button data-sig-index="${j}" class="sigColumn ${row ? "" : "sigFuture"}" aria-label="截点 ${j + 1}，${title}" aria-pressed="${i === selected}">
          <small>${j + 1}</small>${keys.map((k) => (row ? pill(k, row.facts[k]) : "<i>·</i>")).join("")}</button>`
       }).join("")}
    </div>
    <div class="sigCaption"><small><i></i>激活</small><small><i></i>关闭或无人</small><small><i class="sigMissing"></i>未知</small><small>湿度单位 %</small></div>
    <p>每列是一个观察截点，间隔时长不同。点列号跳转，点左侧信号查来源。</p>
   </section>`
}

function stamp(data) {
  const r = data.rows.at(-1)
  const previous = data.rows.at(-2)?.count || 0
  const recent = data.events.slice(previous)
  const changed = keys.filter((k) => recent.includes(sourceFor(data, k).event))
  const latest = recent.at(-1)
  const origin = latest && changed.find((k) => sourceFor(data, k).event === latest)
  const reading = latest
    ? changed.map((k) => (k === "humidity" ? "湿度 " : "") + display(k, r.facts[k])).join(" · ")
    : "这一步没有新增观测"
  return `<section class="card sigTimes"><div>
    <b>${esc(reading)}</b>
    <span>v${r.version} · 截点 ${clock(r.at)} UTC</span></div>
    ${latest ? sectionTime(latest, changed.length > 1 && origin ? features[origin][0] + "采样" : "采样") : `<p>${data.gaps.length ? "已有 " + data.gaps.length + " 段采集缺口。" : "回放保持当前已知的状态。"}没有新记录不能证明现场没变。</p>`}
    <button class="link" data-sig="proof">查看证据 ${icon("right", 15)}</button>
 </section>`
}

function sectionTime(e, start) {
  return `<div class="sigChain">${[
    [start, e.observed],
    ["HA 变更", e.occurred],
    ["订阅收到", e.received],
    ["日志接收", e.accepted],
    ["提交", e.available],
  ]
    .map(([name, t], i) => `<span>${name}<b>${i ? "+" + delta(t - e.observed) : clock(t)}</b></span>`)
    .join("")}</div>`
}

export function board(meta, data, playing) {
  const group = groupOf(meta, data.index)
  return (
    bar(meta, data, group) +
    transport(meta, data, playing) +
    `<div class="sigBody">${track(meta, data, group)}${conclusion(data, group)}</div>` +
    stamp(data) +
    `<div class="sigBottom"><span>隔离 HA · 实验台使用虚拟开关，观察只读。播放不会重复发令。</span><a href="#bedroom" class="coreLink">去卧室亲手试 ${icon("right", 15)}</a></div>`
  )
}
