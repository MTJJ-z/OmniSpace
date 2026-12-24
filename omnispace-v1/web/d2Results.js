import { icon } from "./common.js"
import { fmt, pct, range, signed, itemRow, names, groups, selected } from "./d2Labels.js"

const measures = { effect: "校正估计", naive: "均值差", truth: "模拟留底", outage: "额外缺测" }
const order = ["linear", "agent", "first", "uniform", "usual", "quick", "appraisal", "trees", "dr", "aware"]
const interpretations = {
  effect: "按事前选择概率和两组时长预测校正。细线为按户的近似 95% 区间。",
  naive: "两组的原始均值差。容易受到选择时机和家庭差异影响。",
  truth: "模拟器同时走两条路径的结果。真实世界无法同时看到。",
  outage: "模拟丢失部分取暖读数，丢失概率与时长有关。横线为缺测上下界，按选中机会计。",
}

function point(row, hidden, key) {
  const e = row.estimates.effect
  switch (key) {
    case "effect":
      return [e.mean, ...e.household_95]
    case "truth":
      return [hidden.truth.mean]
    case "naive":
      return [row.naive]
    case "outage":
      return [null, ...row.outage.reduction]
  }
}

function plot(c, group, shadow) {
  const scores = order.map((k) => point(group.arms[k], shadow.arms[k], c.measure))
  const scale = [0, ...scores.flat().filter(Number.isFinite)]
  const min = Math.floor(Math.min(...scale)) - 1,
    max = Math.ceil(Math.max(...scale)) + 1
  const pos = (x) => ((x - min) / (max - min)) * 100
  const rows = order
    .map((k, i) => {
      const [v, l, h] = scores[i]
      const txt = v === null ? range([l, h], 1) : signed(v)
      const extent =
        h != null ? `<i class="trialCI" style="left:${pos(l)}%;width:${pos(h) - pos(l)}%"></i>` : ""
      const middle = v !== null ? `<i class="trialDot" style="left:${pos(v)}%"></i>` : ""
      const detail = h != null && v != null ? "，按户区间 " + range([l, h]) : ""
      return `<button class="trialBar" data-trial-choose="${k}" aria-label="${names[k]}，${txt} 分钟${detail}" aria-pressed="${c.arm === k}">
   <b>${names[k]}</b><span aria-hidden="true"><i class="trialZero" style="left:${pos(0)}%"></i>${extent}${middle}</span>
   <strong>${txt}</strong></button>`
    })
    .join("")
  return `<section class="card trialChart"><h2>少开多少分钟？</h2>
 <p>以全程安静为参照。正数表示少开，负数表示多开。</p>
 <div class="trialToggle" role="group" aria-label="比较口径">${Object.entries(measures)
   .map(([k, t]) => `<button data-trial-measure="${k}" aria-pressed="${c.measure === k}">${t}</button>`)
   .join("")}</div>
 <div class="trialBar trialAxis"><b>候选策略</b><span><i>${min}</i><i>+${max}</i></span><b>分钟</b></div>${rows}
 <p class="trialFine">${interpretations[c.measure]} 点击一行查看该策略的依据。</p></section>`
}

function highlight(c, group, shadow, report) {
  const arm = group.arms[c.arm],
    sim = shadow.arms[c.arm],
    a = arm.estimates.effect,
    ref = arm.vs_agent.effect,
    other = group.arms.agent
  const [v, l, h] = point(arm, sim, c.measure)
  const main = v === null ? range([l, h]) : signed(v)
  return `<section class="card trialFocus">
 <div class="trialTop"><h2>${names[c.arm]}</h2><span class="trialTag">${c.arm === report.selection.winner ? "验证入选" : "对照策略"}</span></div>
 <div class="trialNumber ${v === null ? "long" : ""}" aria-live="polite"><strong>${main}</strong><span>分钟 / ${v === null ? "选中机会" : "人"}</span></div>
 <p>${measures[c.measure]} · 累计 120 分钟，计入关后重开。</p>
 ${itemRow("校正估计 / 人", signed(a.mean) + " 分钟")}
 ${itemRow("估计的按户区间", range(a.household_95))}
 ${itemRow("估计的五种子区间", range(a.seed_t_95))}
 ${itemRow("模拟留底 / 人", signed(sim.truth.mean) + " 分钟")}
 ${itemRow("估计相对记忆规则", signed(ref.mean) + " 分钟")}
 ${c.arm !== "agent" ? itemRow("差值按户区间", range(ref.household_95)) + itemRow("差值五种子区间", range(ref.seed_t_95)) : ""}
 <div class="trialInset">
 <strong>${fmt(arm.planned)} 次尝试 · ${fmt(sim.longer)} 次反而更久</strong>
 <p>模拟器留底中有 ${fmt(sim.additional_reopens)} 次只在尝试后重开。两种情况可以重叠。</p>
 </div>
 ${c.group === "test_open" ? `<p class="trialWarn">现场拦截会改变尝试次数。记忆规则有 ${fmt(other.planned)} 次尝试，不能据此判断相同成本下的胜负。</p>` : ""}
 <div class="trialBottom"><button class="link" data-trial="help">更多指标 ${icon("right", 15)}</button>
 <button class="outline" data-trial-view="feedback">核对评价</button></div>
 </section>`
}

const percentRange = ([low, high]) => pct(low) + " 至 " + pct(high)
const pp = (value) => signed(100 * value, 1) + " 个百分点"
function fitRows(data, caption) {
  return `<h3>${caption}</h3>
 ${itemRow("机会数", fmt(data.n))}
 ${itemRow("误判欢迎 / 漏判欢迎", fmt(data.fp) + " / " + fmt(data.fn))}
 ${itemRow("Brier / 校准误差", data.brier.toFixed(3) + " / " + data.ece.toFixed(3))}`
}

function feedback(c, group, shadow) {
  const a = group.arms[c.arm],
    sim = shadow.arms[c.arm],
    rated = a.ratings.find((r) => r.hours === c.hours)
  const bars = [
    ["helpful", "明确有用"],
    ["bothered", "明确打扰"],
    ["unknown", "没有答复"],
  ]
  const r = a.complaints_per_receipt
  const answered = rated.rated ? pct(rated.helpful / rated.rated) : "未知"
  return `<div class="trialReports">
 <section class="card trialChart">
 <h2>收到之后，多少人回答了？</h2>
 <p>在所选机会里，原记录刚好也抽到尝试的有 ${fmt(a.assigned)} 次。复核拦下 ${fmt(a.not_sent)} 次，另有 ${fmt(a.failed)} 次未送达。</p>
 <div class="trialTop trialReached"><strong>送达 ${fmt(a.reached)} 次</strong><span>其中 ${fmt(a.read)} 次已读</span></div>
 <div class="trialToggle" role="group" aria-label="评价截止时间">${a.ratings.map((r) => `<button data-trial-hour="${r.hours}" aria-pressed="${r.hours === c.hours}">${r.hours ? r.hours + " 小时" : "当时"}</button>`).join("")}</div>
 <div class="trialStack" aria-hidden="true">${bars.map(([k]) => `<i class="${k}" style="width:${(100 * rated[k]) / a.reached}%"></i>`).join("")}</div>
 <div aria-live="polite" class="trialLegend">${bars.map(([k, l]) => `<div><i class="${k}"></i><span>${l}</span><strong>${fmt(rated[k])}</strong><b>${pct(rated[k] / a.reached)}</b></div>`).join("")}</div>
 <div class="trialInset">
 <strong>明确作答者中有 ${answered} 认为有用</strong>
 <p>${fmt(rated.rated)} 份答复。没有答复的 ${fmt(rated.unknown)} 次仍属未知。沉默不作标签，开关变化也不能代表意见。</p>
 </div>
 <p>${c.hours === 72 ? "已到评价截止时间。可核对同一批送达的模拟留底。" : "再往后看，迟到的答复会记到原来的机会。到 72 小时才核对最终的模拟留底。"}</p>
 </section>
 <section class="card trialFocus">
 <div class="trialTop"><h2>还有多少未知？</h2><span class="trialTag">${names[c.arm]}</span></div>
 <p>把未答全部算作欢迎或打扰，可以给出当前这批送达的负评比例范围。</p>
 <div class="trialRange">${percentRange([rated.bothered / a.reached, (rated.bothered + rated.unknown) / a.reached])}</div>
 <p>当前记录，按次数计。极端假设只用于说明范围。</p>
 ${
   c.hours === 72
     ? `<div class="trialFinal">
 ${itemRow("按选择概率加权的负评范围", percentRange([r.lower, r.upper]))}
 ${itemRow("明确作答者的好评率", pct(sim.explicit_rate))}
 ${itemRow("同批送达的模拟认可率", pct(sim.actual_delivery_rate))}
 <p>后两项都未加权。模拟器能核对同一批送达里没有作答的情况。实际环境无法从沉默直接得知态度。</p></div>`
     : ""
 }
 <div class="trialBottom">
 <button class="link" data-trial="help">查看依据 ${icon("right", 15)}</button>
 <button class="outline" data-trial-view="results">比较时长</button></div>
 </section></div>`
}

export function reportHelp(c, frame) {
  const group = frame.observed,
    shadow = frame.simulation,
    a = group.arms[c.arm],
    sim = shadow.arms[c.arm],
    s = a.support,
    fit = group.fits
  if (c.view === "feedback" && c.hours !== 72)
    return `<h3>${groups[c.group]} · ${names[c.arm]}</h3>
 <p>先固定选中的机会，再核对当时随机抽到的分支，把成功送达作为评价的分母。每次只收一份明确评价。已读和关停都不替代评价。页面只统计到当前所选时间。</p>
 ${itemRow("参与人数", fmt(a.people))}${itemRow("计划尝试", fmt(a.planned))}${itemRow("与记录中的尝试相符", fmt(a.assigned))}${itemRow("送达", fmt(a.reached))}
 <p>只有到 72 小时之后，再在模拟器里检查未作答者的整体影响。真实环境中这部分依然未知。</p>`
  return `<h3>${groups[c.group]} · ${names[c.arm]}</h3>
 <p>每位成员有四次机会。入组后即使没有尝试、没有送达，也留在分母里。按每人少开几分钟计。</p>
 ${itemRow("参与人数 / 计划尝试", fmt(a.people) + " / " + fmt(a.planned))}
 ${itemRow("所选时段的历史尝试概率", percentRange([s.minimum, s.maximum]))}
 ${itemRow("有效样本 · 安静 / 尝试", s.effective.quiet.toFixed(1) + " / " + s.effective.remind.toFixed(1))}
 ${itemRow("首个半小时 · 自归一化加权", signed(a.first_30))}
 ${itemRow("两小时 · 均值差", signed(a.naive))}
 ${itemRow("只用两组回归", signed(a.estimates.direct.mean))}
 ${itemRow("逆概率加权", signed(a.estimates.ips.mean))}
 ${itemRow("自归一化加权", signed(a.snips))}
 ${itemRow("双重稳健估计", signed(a.estimates.effect.mean))}
 ${itemRow("模拟留底", signed(sim.truth.mean))}
 <p>按户区间固定这批已拟合的模型。种子区间来自五批结果的波动，样本很少。两种区间都不能填补缺测。</p>
 <h3>如果缺少记录</h3>
 <p>以下范围按选中的机会计，分别将未知值取到两端，再做自归一化加权。没有包含抽样误差。</p>
 ${itemRow("额外丢读数 · 少开分钟", range(a.outage.reduction))}
 ${itemRow("问卷 · 不合意比例减少", a.survey.reduction.map(pp).join(" 至 "))}
 <p>问卷两组都能回答，询问取暖结果是否合意。提醒评价只有送达的人可以回答。</p>
 <h3>额外核对 · 仅限模拟</h3>
 <p>逐一重走策略所选路径，将认可且少开至少 ${shadow.diagnostic_minutes} 分钟作为诊断条件。错过的机会可以有多个，尝试最多一次。</p>
 ${itemRow("命中 / 错过", fmt(sim.benefit.on_schedule) + " / " + fmt(sim.benefit.missed))}
 ${itemRow("有访客时选中 / 送达", fmt(sim.rare.selected) + " / " + fmt(sim.rare.reached))}
 ${itemRow("有访客时打扰 / 错过", fmt(sim.rare.bothered) + " / " + fmt(sim.rare.missed))}
 <details><summary>评价模型的误报、漏报与校准</summary>
 <p>跨全部机会，固定 0.5 为分类线，独立核对评价预测。与选中哪一天分开。Brier 为概率的均方误差，校准误差按十个区间计。</p>
 ${["all", "guest"].map((k) => fitRows(fit[k].rated, (k === "guest" ? "有访客 · " : "") + "实际抽中且明确作答") + fitRows(shadow.population[k].appraisal, (k === "guest" ? "有访客 · " : "") + "模拟可送达的全部机会")).join("")}</details>
 <details><summary>何时不作比较</summary>
 <p>没有可选机会、缺少可信的事前概率、只有一个分支可选、任一分支概率低于 5%、任一组的有效样本不足 40 时不估计。此处记录的五种缺口均来自独立校验。</p>
 ${Object.entries(group.refusals)
   .map(([key, x]) =>
     itemRow(
       {
         no_opportunity: "无机会",
         omitted: "缺少概率",
         quiet_only: "只能安静",
         tiny: "概率过低",
         no_treated: "无尝试样本",
       }[key],
       x,
     ),
   )
   .join("")}</details>`
}

export function results(c, frame, report) {
  const group = frame.observed,
    shadow = frame.simulation
  const warning = {
    test_open: "各策略被拦截的次数不同，实际尝试预算也会变化。",
    test_null: "两条模拟取暖曲线完全相同。用这组检查估计是否偏离零。",
    test_shift: "此组改变了偏冷和来客比例，也改变了答复与评价的规律。",
  }
  return `<div class="trialTools">
 <div class="trialGroup">${selected("trialGroup", "家庭", groups, c.group)}
 ${selected("trialArm", "策略", names, c.arm)}</div>
 <span>${fmt(group.homes)} 户 · ${fmt(group.episodes)} 次机会</span></div>
 ${warning[c.group] ? `<p class="trialWarn">${warning[c.group]}</p>` : ""}
 ${
   c.view === "feedback"
     ? feedback(c, group, shadow)
     : `<div class="trialReports">${plot(c, group, shadow)}${highlight(c, group, shadow, report)}</div>`
 }
 <p class="trialFine">五批合成家庭，最终组未参与选型。仅研究 21:05 这一刻的选择，不能推算真实节电或用户满意度。</p>`
}
