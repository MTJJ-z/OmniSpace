import { esc, icon, sheet, jsonBlock } from "./common.js"
import { options, prob } from "./learning.js"

const labels = {
  mean: "训练集比例",
  persist: "沿用当前状态",
  bins: "按状态和分支分组",
  linear: "全特征回归",
  trees: "原树模型结构",
  weighted: "正例加权树",
  compact: "精简特征回归",
  compact_tree: "精简特征树",
  path: "分路径回归",
  path_tree: "分路径树",
}
const methods = {
  mean: "每晚都取训练集中的正例比例，用于检验有无排序能力。",
  persist: "直接沿用当前取暖状态。当前读数缺失时，退回训练集比例。",
  bins: "按当前取暖状态和已选分支分组，用全局比例平滑小样本。",
  linear: "用全部可见截面与本户七晚摘要拟合逻辑回归。",
  trees: "沿用主实验的二分类树结构，在新批次从头训练。",
  weighted: "提高训练时正例的权重，再用独立校准段把得分还原为概率。",
  compact: "保留取暖、功率、用水、气候等少量特征，拟合逻辑回归。",
  compact_tree: "使用相同的精简输入，换为小型梯度提升树。",
  path: "分别估计是否重新开启，以及在两条路径上的取暖概率，再加权合并。",
  path_tree: "分路径估计，三个模型共用 56 轮树提升预算。",
}
const pct = (v, n = 1) => (v == null ? "—" : prob(v, n))
const num = (v) => v.toLocaleString("zh-CN")
const dec = (v, n = 4) => (v == null ? "—" : v.toFixed(n))
const rate = (top, base) => (base ? pct(top / base) : "—")
const arms = { review: "每七晚复核一次", half: "按 0.5 分类", raw_half: "校准前按 0.5" }
const maskNames = {
  none: "无",
  heating: "取暖读数",
  related: "取暖、功率与历史关停",
  bath: "浴室活动",
  climate: "气候",
}
const stat = (k, v, n = "") => `<div><small>${k}</small><strong>${v}</strong><small>${n}</small></div>`
const signed = (v) => (v > 0 ? "+" : "") + dec(v * 100, 2)
const grid = (head, rows) =>
  `<div class="studyTable"><table><thead><tr>${head.map((x) => `<th scope="col">${esc(x)}</th>`).join("")}</tr></thead><tbody>${rows.map(([k, ...items]) => `<tr><th scope="row">${esc(k)}</th>${items.map((v) => `<td>${esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`

export function rareProtocol(r) {
  if (!r?.available) return sheet("两小时复核", "<p>本地专题资料无法核验。</p>")
  const a = r.choice
  return sheet(
    "两小时复核 · 实验方法",
    `<h3>独立的合成家庭</h3>
 <p>五批新数据，合成机制与主实验相同。每批有 ${num(r.households.test_time / r.seeds.length)} 户用于训练及后续日期检验，另有两批各 ${num(r.households.test_unseen / r.seeds.length)} 户分别用于跨家庭验证与测试。每户只读本户过去，没有使用原实验的测试记录。</p>
 <h3>先锁定选择，再评估</h3>
 <p>同户和新户的验证结果等权。Brier 分数是概率与实际结果的均方误差，越低越好。先保留与最优差距在 ${a.tolerance} 以内的候选，再比较每个复核名额能得到多少个已核实的正例。下表按验证时的顺序列出。</p>
 ${grid(
   ["候选", "Brier", "复核命中率", "入围"],
   a.ranked.map((x) => [labels[x.name], dec(x.brier, 6), pct(x.hits, 2), x.eligible ? "是" : "否"]),
 )}
 <p>验证选中「${labels[a.selected]}」。最低 Brier 来自「${labels[a.lowest_brier]}」。两小时专题不改变主实验的默认模型。</p>
 <h3>同一额度，逐晚做决定</h3>
 <p>以校准段的分数估算剩余几晚继续等待的价值。只看当晚分数，到达门槛就用掉本周唯一的名额。最后一晚仍有名额时必须用完。缺少反馈也计入额度。这里的复核是离线检验预测的一种抽样方法，不会触发提醒。</p>
 <p>比较区间按批次、再按家庭配对重采样 ${num(r.draws)} 次，保留同一户所有天数。只有五个模拟人群，区间用于探索，未校正多重比较。</p>
 <h3>复验信息</h3>${jsonBlock({ seeds: r.seeds, ...r.locked })}`,
  )
}
function details(r, c) {
  const key = c.rareModel,
    rows = r.results[c.split].cohorts.map((g) => g[key]),
    cost = r.costs[key],
    field = c.rareMode
  const ci = r.results[c.split].paired
  return sheet(
    labels[key] + " · 逐批证据",
    `<p>${methods[key]}</p>
 <h3>${arms[field]}</h3>${grid(
   ["批次", "有答案", "正例", "命中", "误报", "漏报", "缺证"],
   rows.map((m, i) => {
     const u = m[field]
     return [String(i + 1), m.known, m.positives, u.tp, u.fp, u.fn, u.missed_evidence]
   }),
 )}
 <h3>命中的正例来自哪条路径</h3>${grid(
   ["批次", "持续开启", "曾经重开", "Brier", "平均精确率"],
   rows.map((m, i) => [
     String(i + 1),
     m[field].uninterrupted_hits + " / " + m.uninterrupted,
     m[field].reopened_hits + " / " + m.reopened,
     dec(m.brier),
     dec(m.ap),
   ]),
 )}
 <p>分子是命中数，分母是对应轨迹中的全部正例。表中概率指标使用最终校准方式。</p>
 <h3>耗时与体积</h3><p>每批拟合及校准平均 ${dec(cost.seconds, 2)} 秒，压缩参数约 ${dec(cost.bytes / 1024, 1)} KiB。已加载模型单条推理的中位数和第 95 百分位数分别为 ${dec(cost.p50_ms, 3)} 和 ${dec(cost.p95_ms, 3)} 毫秒，取五批平均。仅供本机参考。</p>
 <h3>入选模型的配对差异</h3><p>按同额度复核，将「${labels[r.choice.selected]}」的复核命中率减去各对照。单位为百分点。</p>
 ${grid(
   ["对照", "差值", "95% 区间"],
   Object.entries(ci).map(([k, v]) => [
     labels[k],
     signed(v.verified_per_slot.delta),
     signed(v.verified_per_slot.low) + " 至 " + signed(v.verified_per_slot.high),
   ]),
 )}`,
  )
}

function live(r, c) {
  const l = r.current
  if (!l)
    return `<article class="card studyCard rareLive"><h2>当前模拟无法预测</h2><p class="note">归档评估仍可查看。模型恢复前保留未知，不补算当前分数。</p><a href="#replay">返回七晚回放</a></article>`
  const value = l.rows[c.rareModel],
    nights = l.nights,
    offset = l.cursor.offset
  const chosen = value.openings.findIndex((a) => a.review)
  const at = offset === 0 ? "开播时" : "开播后 " + Math.floor(offset / 60) + " 分 " + (offset % 60) + " 秒"
  const cells = value.openings.map(
    (entry, i) =>
      `<li class="${entry.review ? "picked" : ""}"><b>${nights[i]}</b><strong>${pct(entry.p, 2)}</strong><small>门槛 ${pct(entry.price)}</small><span>${entry.review ? "占用名额" : chosen >= 0 && i > chosen ? "本周已用" : "继续等"}</span></li>`,
  )
  for (let i = nights.length; i < 7; i++)
    cells.push(`<li class="pending"><b>第 ${i + 1} 晚</b><span>尚未回放</span></li>`)
  return `<article class="card studyCard rareLive">
 <div class="studyLine"><div class="studyHeading"><h2>带到我的七晚</h2><span>${labels[c.rareModel]} · 第一批参数</span></div><a href="#replay">去改场景 ${icon("next", 16)}</a></div>
 <div class="rareCurrent"><div><small>${nights.at(-1)} · ${at}</small><strong>${pct(value.now, 2)}</strong></div>
 <div><b>从当前时点再过两小时仍在取暖的估计概率</b><p class="note">按静默分支推演。成员 ${l.cursor.member === "unknown" ? "未知" : esc(l.cursor.member)}，遮挡项为${maskNames[l.mask]}。分数不代表意图或提醒价值。</p></div></div>
 <h3>每晚只在开播时打分</h3>
 <ol class="rareNights">${cells.join("")}</ol>
 <p class="note">${chosen >= 0 ? "模拟复核已选 " + nights[chosen] + "。" : "目前还没有选中哪一晚。"}开播后的改动只影响当时起可见的观测，回到较早时间可重新查看。演示故事没有完整的两小时答案，不计入模型评估。</p>
 </article>`
}

const overall = (r, c) => r.results[c.split].overall
const fmt = (k, v) => (k === "brier" ? dec(v, 5) : pct(v, 2))
function stats(v, n, total) {
  const time = v === "review"
  return `<div class="rareSummary">${stat(time ? "复核次数" : "判为开启", num(n.slots), time ? "按户逐晚取样" : "含缺少答案的样本")}${stat("已核实命中", num(n.tp), "漏报 " + num(n.fn) + " 次")}${stat("误报", num(n.fp), "正例检出率 " + rate(n.tp, total.positives))}${stat("结果未知", num(n.missed_evidence), "不作为误报或命中")}</div>`
}
function strip(b) {
  if (b.slots === 0) return `<div class="rareEmpty">没有判为开启的样本</div>`
  const parts = [
    ["tp", "命中"],
    ["fp", "误报"],
    ["missed_evidence", "未知"],
  ]
  return `<div class="rareStack" aria-hidden="true">${parts.map(([k]) => `<i class="${k}" style="width:${(100 * b[k]) / b.slots}%"></i>`).join("")}</div>
  <div class="rareLegend">${parts.map(([k, s]) => `<span><i class="${k}"></i>${s} ${rate(b[k], b.slots)}</span>`).join("")}</div>`
}
function gap(r, c) {
  const ci = r.results[c.split].paired.trees?.verified_per_slot
  if (!ci) return ""
  const clear = ci.low > 0 || ci.high < 0
  return `<p class="note">与原树模型结构相比，验证入选的「${labels[r.choice.selected]}」每次复核的命中率相差 ${signed(ci.delta)} 个百分点。配对 95% 区间为 ${signed(ci.low)} 至 ${signed(ci.high)} 个百分点${clear ? "。" : "，包含零，无法确认优劣。"}</p>`
}
export function rareBoard(r, c) {
  if (!r?.available)
    return `<article class="card studyCard"><h2>专题资料暂时不可用</h2><p>请核对运行包的 data/rare 文件。没有用其他研究结果填补。</p></article>`
  const rows = overall(r, c),
    active = rows[c.rareModel],
    key = c.rareMode,
    u = active[key]
  const metric = c.rareMetric
  const title = { review: "固定复核额度", half: "按 0.5 分类", raw_half: "校准前按 0.5" }
  const values = r.order.map((k) =>
    metric === "brier" ? rows[k].brier : metric === "hit" ? rows[k].review.verified_per_slot : rows[k].ap,
  )
  const bound = Math.max(...values)
  return `<div class="studyStack rareGrid"><article class="card studyCard rareData"><div class="studyLine">
 <div class="studyHeading"><h2>两小时后仍在取暖吗</h2></div>
 <label class="filter"><span>模型</span><select id="rareModel">${options(labels, c.rareModel)}</select></label></div>
 <p>${num(active.known)} 个有答案的时点里，${num(active.positives)} 个仍在取暖。其中 ${num(active.reopened)} 个中途关过又重开。</p>
 <label class="filter rareMode"><span>评估方式</span><select id="rareMode">${options(arms, key)}</select></label>
 <div class="rareMeasure" aria-live="polite"><small>${title[key]} · ${labels[c.rareModel]}</small>
 ${stats(key, u, active)}${strip(u)}</div>
 <p class="note">${key === "review" ? "每户每七晚恰好复核一次。即使缺少答案也会占用名额，只做离线比较。" : key === "half" ? "估计概率至少为 50% 才判为开启。正例少时，几乎不报也可能得到很高的准确率。" : "先移除校准步骤，再用同样门槛检查。正例加权模型尤其容易出现概率偏高。"}</p>
 <div class="rareMethod"><h3>${labels[c.rareModel]}</h3><p class="note">${methods[c.rareModel]}</p>
 <div class="rareFit">${stat("Brier 误差", dec(key === "raw_half" ? active.raw_brier : active.brier, 5), "越低越好")}${stat("最终模型 ECE", pct(active.ece, 2), "10 个等宽区间")}${stat("精确率", rate(u.tp, u.tp + u.fp), "排除缺少答案者")}</div></div>
 <button class="outline" data-study="rare-detail">${icon("report", 16)}逐批结果与成本</button></article>
 <article class="card studyCard rareModels"><div class="studyLine"><h2>10 个候选</h2>
 <label class="filter"><span>指标</span><select id="rareMetric">${options({ hit: "复核命中率", ap: "平均精确率", brier: "Brier 误差" }, metric)}</select></label></div>
 <p class="note">${metric === "hit" ? "每个名额命中已核实正例的比例，越高越好。" : metric === "ap" ? "平均精确率综合不同门槛的排序效果，越高越好。" : "概率与二元结果的均方误差，越低越好。"}按验证选择顺序列出，点击查看。</p>
 <div class="rareRank">${r.order.map((k, i) => `<button data-rare="${k}" aria-pressed="${c.rareModel === k}"><span>${labels[k]}${k === r.choice.selected ? " <em>入选</em>" : ""}</span><i><i style="width:${(100 * values[i]) / bound}%"></i></i><b>${fmt(metric, values[i])}</b></button>`).join("")}</div>
 ${gap(r, c)}</article></div>${live(r, c)}`
}
export function rareListener(r, c) {
  return details(r, c)
}
