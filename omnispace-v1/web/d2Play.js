import { icon, jsonBlock } from "./common.js"
import {
  checks,
  delivery,
  end,
  gates,
  itemRow,
  labels,
  minuteText,
  names,
  pct,
  selected,
  signed,
} from "./d2Labels.js"
import { scene } from "./d2Scene.js"

const tokenText = (t) => (t === "remind" ? "尝试提醒" : t === "quiet" ? "保持安静" : t ? "现场受阻" : "待选择")
const rewind = `<button data-trial="undo" class="outline">${icon("reset", 16)}重新选择</button>`
const advance = `<button data-trial="advance" class="primary">下次机会 ${icon("next", 16)}</button>`
const again = `<button data-trial="random" class="primary">再抽一组 ${icon("stage", 16)}</button>`

function controls(c, total) {
  const items = Object.fromEntries(
    Array.from({ length: total }, (_, i) => [i + 1, "片段 " + String(i + 1).padStart(3, "0")]),
  )
  const now = c.prior.length
  const masked = ["known_member", "same_binding", "trial_consent"].includes(c.gate) && c.minute !== -5
  return `<div class="trialTools"><div class="trialGroup">
 ${selected("trialItem", "", items, c.item)}<button class="outline" data-trial="random" aria-label="换一组" title="换一组">${icon("stage", 16)}换一组</button>
 </div><div class="trialGroup"><button class="link" data-trial="reset" aria-label="重玩本组" title="重玩本组">${icon("reset", 15)}重玩本组</button>
 <button data-trial="gate" class="outline">${icon("tune", 16)}改变现场</button></div></div>
 <div class="trialRounds" aria-label="四次独立模拟机会">
 ${[0, 1, 2, 3]
   .map(
     (
       i,
     ) => `<button data-round="${i}" ${i > now ? "disabled" : ""} ${i === now ? 'aria-current="step"' : ""} title="${i < now ? "回到本次，清除之后的模拟选择" : i > now ? "前面还有未完成的选择" : "当前机会"}">
 <span>${i + 1}</span><b>第 ${i + 1} 次</b><small>${i < now ? (masked ? "已走过" : tokenText(c.prior[i])) : i > now ? "未到达" : c.gate !== "open" && c.minute !== -5 ? "已拦截" : tokenText(c.choice)}</small></button>`,
   )
   .join("")}
 </div>`
}

function decision(c, s) {
  const x = s.signals,
    opening = s.minute === -5,
    allowed = s.gate === "open",
    used = c.prior.includes("remind"),
    last = s.slot === 3
  const stopped = s.gate === "known_member" || s.gate === "same_binding" || s.gate === "trial_consent"
  const short = opening
    ? "洗完五分钟，电视刚开播"
    : !allowed
      ? gates[c.gate]
      : used
        ? "本组的提醒机会已用过"
        : "现在要提醒吗？"
  const detail = opening
    ? "20:55 洗浴结束，浴室还在取暖。先等五分钟，再核实现场。"
    : !allowed
      ? "现场已变化，不能提醒。原来的关停和答复也不能沿用。"
      : used
        ? `第 ${c.prior.indexOf("remind") + 1} 次已模拟尝试。即使当时没有送达，也不重复。`
        : "取暖还开着。浴室无人、没有用水或保温要求，成员已同意模拟。"
  const chips = x
    ? [
        x.long_film ? "正在看长片" : "正在看短片",
        x.watching_together ? "一起看电视" : "个人观影",
        x.interrupted ? "正被打断" : "未被打断",
        x.cool ? "偏冷" : "不冷",
        x.extra_guest ? "有访客" : "",
        x.weak_link ? "信号弱" : "",
      ].filter(Boolean)
    : []
  const budget = opening ? "先等 5 分钟" : !allowed ? "本次跳过" : used ? "剩余 0 次" : "剩余 1 次"
  return `<section class="trialPrompt card">
 <div class="trialContext">${scene(c.gate, opening)}
 <div class="trialWhen"><span><b>20:55</b> 洗完</span><i></i><span><b>21:00</b> 开播</span><i></i><span><b>21:05</b> 复查</span></div>
 </div>
 <div class="trialQuestion">
 <div class="trialTop"><b class="trialTime">${icon("clock", 20)}${opening ? "21:00" : "21:05"}</b><span class="trialTag">${budget}</span></div>
 <h2 id="trialQuestion" class="${!opening && allowed && !used ? "firstChoice" : ""}" tabindex="-1">${short}</h2>
 <p>${detail}</p>
 ${chips.length ? `<div class="trialChips">${chips.map((ch) => `<span>${ch}</span>`).join("")}<button class="link" data-trial="signals">全部依据 ${icon("right", 15)}</button></div>` : ""}
 <div class="trialActions">
 ${
   opening
     ? `<button data-trial="undo" class="primary">推进到 21:05 ${icon("next", 16)}</button>`
     : !allowed
       ? `<button data-trial="restore">恢复本次现场</button>${last ? (stopped ? again : '<button class="primary" data-trial="finishBlocked">查看本组结果</button>') : advance}`
       : `${used ? "" : `<button data-pick="remind" class="primary">${icon("wave", 18)}模拟提醒一次</button>`}
 <button data-pick="quiet" class="${used ? "primary" : "outline"}">${last || used ? "保持安静" : "这次不提醒"} ${icon("right", 16)}</button>`
 }
 </div>
 ${opening ? "" : `<button class="link" data-trial="opening">${icon("history", 15)}回到 21:00</button>`}
 </div></section>`
}

export function signals(s) {
  return `<p>只用本次复查及之前的模拟资料。计数是训练器生成的历史概况，和这一组四次机会分开。</p>
 ${Object.entries(s.signals)
   .map(([k, v]) => itemRow(labels[k], k.startsWith("prior_") ? v + " 次" : v ? "是" : "否"))
   .join("")}
 <p>确认希望关停不等于欢迎提醒，更不授予设备控制权。</p>`
}

export function conditions(c) {
  return `<p>只改变第 ${c.prior.length + 1} 次复查。修改后回到选择前，这一次的模拟结果随之清除。</p>
 <form id="trialConditions">
 ${selected("trialGate", "21:05 的现场", gates, c.gate)}
 <p>身份、授权、绑定或现场不符合条件时跳过。下一次是独立模拟，重新核对条件。</p>
 <button class="primary full" type="submit">应用现场</button>
 </form>`
}

function advice(s) {
  const card = (a, id) => {
    const rule = checks[a.arm]
    const score = a.arm === "appraisal" ? pct(a.score) : a.score?.toFixed(2)
    const threshold = a.arm === "appraisal" ? pct(a.cutoff) : a.cutoff?.toFixed(2)
    const note =
      a.reason === "spent"
        ? `已在第 ${a.selected + 1} 次用掉名额，本次保持安静。`
        : a.reason === "last"
          ? "最后一个允许的机会，用完相同的实验预算。"
          : a.reason === "no_model"
            ? "模型缺失或无效。只保留观测。"
            : rule
    const verdict = a.pick
      ? "本次尝试"
      : a.reason === "no_model"
        ? "无法判断"
        : a.reason === "spent"
          ? "已选择"
          : "继续等"
    return `<section class="trialStrategy"><div class="trialTop">${selected(id, id === "trialArm" ? "策略 A" : "策略 B", names, a.arm)}
  <strong class="${a.pick ? "warm" : ""}">${verdict}</strong></div>
  <p>${note}</p>
  ${a.minutes && a.arm !== "appraisal" ? itemRow("预计取暖 · 安静 / 尝试", a.minutes.quiet.toFixed(1) + " / " + a.minutes.remind.toFixed(1) + " 分钟") : ""}
  ${a.helpful_if_rated != null ? itemRow("明确答复者中预计认可", pct(a.helpful_if_rated)) : ""}
  ${a.cutoff != null ? itemRow("本次分值 / 等待门槛", score + " / " + threshold) : ""}
  </section>`
  }
  return `<div class="trialGrid">${card(s.advice[0], "trialArm")}${card(s.advice[1], "trialPeer")}</div>
 <p class="trialFine">有门槛时，分值达到门槛才选择。各策略独立计算自己的机会，此处不会发出提醒。</p>`
}

function status(r) {
  if (r.feedback) return r.feedback.rating === 1 ? "明确有用" : "明确打扰"
  return r.branch === "unanswered"
    ? "尚未回复"
    : r.branch === "quiet"
      ? "未尝试提醒"
      : r.branch === "not_sent"
        ? "复核已拦截"
        : "未送达"
}

function ribbon(t, label, secondary = false) {
  const parts = t.events
    .map((e, i) => {
      const stop = t.events[i + 1]?.minute ?? t.through
      return stop > e.minute
        ? `<b class="${e.on ? "on" : "off"}" style="left:${(100 * e.minute) / 120}%;width:${(100 * (stop - e.minute)) / 120}%"></b>`
        : ""
    })
    .join("")
  const text = t.events.map((e) => minuteText(e.minute) + (e.on ? " 开" : " 关")).join("，")
  return `<div class="trialTrace ${secondary ? "secondary" : ""}">
 <div><span>${label}</span><strong>${t.elapsed} 分钟</strong></div>
 <div class="trialTrack" aria-label="${text}">${parts}<i style="left:${(100 * t.through) / 120}%"></i></div>
 <div class="trialScale"><span>21:05</span><span>22:05</span><span>23:05</span></div></div>`
}

function proof(s) {
  const r = s.record,
    t = r.observed,
    active = t.current === null ? "两小时观察已结束" : t.current ? "取暖开启" : "取暖已关"
  const markers = [0, 5, 30, 120, 720, 2160, end]
  return `<div class="trialPlayback card" tabindex="-1">
 <div class="trialTop">
  <b class="trialTime" aria-live="polite">${icon("clock", 21)}${minuteText(s.minute)}</b><span>${active}</span>
 </div>
 <div class="trialScrub"><button data-inc="-1" aria-label="回放倒退一分钟" ${!s.minute ? "disabled" : ""}>${icon("left", 16)}</button>
 <input id="trialMinute" aria-label="回看取暖过程，前 120 分钟" aria-valuetext="${minuteText(Math.min(s.minute, 120))}" type="range" min="0" max="120" value="${Math.min(s.minute, 120)}">
 <button data-inc="1" aria-label="回放前进一分钟" ${s.minute === end ? "disabled" : ""}>${icon("right", 16)}</button></div>
 <div class="trialJumps">${markers.map((t) => `<button aria-pressed="${t === s.minute}" data-minute="${t}">${t === 0 ? "复查" : t >= 120 ? t / 60 + " 小时" : "+" + t + " 分"}</button>`).join("")}</div>
 <div class="trialGrid">
 <div class="trialEvents"><h3>历史抽到 · ${tokenText(r.choice)}</h3>
 ${ribbon(t, "已观测的取暖时长")}
 <div class="trialChips">${t.events.map((e, i) => `<span>${minuteText(e.minute)} ${e.on ? (i ? "重开" : "开启") : "关停"}</span>`).join("")}</div></div>
 <div class="trialReply"><h3 aria-live="polite">${status(r)}</h3>
 ${itemRow("历史选择的概率", pct(r.probability))}
 ${itemRow("模拟交互", delivery[r.delivery])}
 ${r.feedback ? itemRow("评价到达", r.feedback.hour === 0 ? "复查时" : r.feedback.hour + " 小时后") : ""}
 <p>${r.feedback ? "这份回答只评价这次提醒，没有改变长期偏好。" : r.branch === "unanswered" ? "开关变化和已读都不代表态度。没有答复就没有评价标签。" : r.branch === "quiet" ? "这次没有提醒。可以核对时长，不能据此判断提醒是否受欢迎。" : "未送达的分支没有评价。设备变化仍可用于核对时长。"}</p></div></div>
 <div class="trialBottom">
 <span>你选了${tokenText(s.choice)}。${r.matched ? "与抽到的分支一致。" : "与抽到的分支不同，先看原记录。"}</span>
 <button class="link" data-trial="evidence">查看记录 ${icon("right", 15)}</button></div></div>`
}

function paired(s) {
  const p = s.pair,
    d = p.reduction,
    quiet = tokenText("quiet"),
    remind = tokenText("remind")
  const why =
    p.delivery === "failed" || p.delivery === "not_sent"
      ? "尝试未送达，两条设备曲线保持一致。"
      : d < 0
        ? "这一次尝试后累计取暖更久。留意关后重开的时段。"
        : d === 0
          ? "即使时长相同，是否欢迎这次提醒也要看本人评价。"
          : "时长变短了。是否有用还需要单独的评价。"
  return `<section class="trialPair card" tabindex="-1">
 <div class="trialTop"><h2>${d === 0 ? "两条路径时长相同" : (d > 0 ? "少开 " : "多开 ") + Math.abs(d) + " 分钟"}</h2><span class="trialTag">模拟器对照 · 120 分钟</span></div>
 <p>${why}</p>
 ${ribbon(p.quiet, quiet + (s.choice === "quiet" ? " · 你的选择" : ""))}
 ${ribbon(p.remind, remind + (s.choice === "remind" ? " · 你的选择" : "") + " · " + delivery[p.delivery], true)}
 <p class="trialFine">深色为取暖开启。只有模拟器能同时走两条路径。另一条路径不生成答复，也不会覆盖上面的历史记录。</p>
 </section>`
}

function total(s) {
  const summary = s.summary
  return `<section class="card trialTotal" tabindex="-1">
 <h2>四次机会，分别怎么选？</h2>
 <p>与同一组全程安静相比，两小时内累计取暖变化如下。正数表示少开。</p>
 <div class="trialTotals">${summary.choices
   .map(
     (c) => `<div>
 <span>${c.arm === "you" ? "你" : names[c.arm]}</span>
 <b>${c.reduction === null ? "无法比较" : signed(c.reduction, 0) + " 分钟"}</b>
 <small>${c.selected == null ? "未尝试" : "选择第 " + (c.selected + 1) + " 次"}</small>
 </div>`,
   )
   .join("")}</div>
 ${summary.rows
   .map((row) =>
     itemRow(
       "第 " + (row.slot + 1) + " 次",
       row.gate === "open"
         ? "安静 " + row.quiet + " 分 · 尝试 " + row.remind + " 分"
         : gates[row.gate] + " · 不比较",
     ),
   )
   .join("")}
 <p class="trialFine">只是一人的四次模拟。对照全部合成家庭，才能比较不同策略。</p>
 <div class="trialActions">${s.record ? "" : `<button data-trial="undo">回到复查</button>`}<button data-trial-view="results" class="outline">全部家庭 ${icon("report", 16)}</button>${again}</div></section>`
}
export function evidence(s) {
  return `<p>原试验选择的概率由记录策略在尝试前给出，和消息是否送达、模型的把握程度分开。下方只含截至当前游标可见的资料。</p>
 ${jsonBlock(s.record)}`
}

export function play(c, s, report) {
  const locked = c.minute >= 0
  let body = !locked ? decision(c, s) : ""
  if (s.record) {
    body += proof(s)
    if (s.pair) body += paired(s)
    body += `<div class="trialTail">
  ${rewind}
  <div class="trialGroup">
  ${
    s.minute < end
      ? `<button data-minute="${end}" class="outline">跳到 72 小时</button>`
      : c.compare
        ? `<button data-trial="hide">收起模拟对照</button>`
        : `<button data-trial="compare" class="${s.slot < 3 ? "outline" : "primary"}">揭晓两条路径 ${icon("stage", 16)}</button>`
  }
  ${s.slot < 3 ? advance : s.minute === end || c.compare ? "" : '<button data-trial="compare" class="primary">跳到结局并对照</button>'}
  </div></div>`
  }
  if (s.summary) body += total(s)
  if (s.advice) {
    body += `<section class="trialAdvice card" tabindex="-1">
  <div class="trialTop"><h2>${icon("graph", 19)}对比两种策略</h2>
  <button data-trial="advice" aria-expanded="${c.hint}" class="link">${c.hint ? "隐藏建议" : "看它们怎么选"} ${icon(c.hint ? "up" : "down", 17)}</button></div>
  ${c.hint ? advice(s) : ""}</section>`
  }
  return (
    controls(c, report.examples) +
    body +
    `<p class="trialFine">每组四次独立机会，相隔约六周。未送达也会用掉一次机会。点击已走过的轮次可重选，之后的选择会清除。只在本页回放。</p>`
  )
}
