import { icon } from "./common.js"
import {
  horizons,
  split,
  loads,
  cuts,
  names,
  surfaces,
  select,
  tabs,
  number,
  pct,
  sign,
  dec,
  clipped,
  cutSelect,
} from "./roomWords.js"

export const metrics = {
  macro: "五项平均误差",
  loss: "所选时刻的误差",
  fp: "误报数",
  fn: "漏报数",
  ece: "校准偏差",
  hit: "等额复核命中",
  latency: "框架推断耗时",
  portable: "页面模型耗时",
}
export const subgroups = {
  all: "全部",
  guest: "有访客",
  meter_only: "取暖缺报，电表可读",
  shared: "原回路共线",
}
export const maskGroups = {
  ...subgroups,
  winter: "冬季",
  spring: "春季",
  summer: "夏季",
  autumn: "秋季",
  move: "原观测 · 换房间",
  replacement: "原观测 · 换设备",
  blackout: "原观测 · 断联",
}

const interval = (pair, d = 5) => (pair ? `[${sign(pair[0], d)}, ${sign(pair[1], d)}]` : "—")
const datum = (label, value, foot = "") =>
  `<div><small>${label}</small><b>${value}</b>${foot ? `<span>${foot}</span>` : ""}</div>`
function top(s, f) {
  return `<div class="rrResultsTop">${tabs("part", split, s.part, "家庭留出方式")}
 <span>${number(f.homes)} 户 · ${number(f.nights)} 晚 · 各方法使用相同样本</span></div>`
}
function numberFor(f, s, k) {
  const item = f.results[k][s.subgroup]
  const task = item.tasks?.[s.target]
  if (s.metric === "latency") return f.cost.arms[k].latency.median_us / 1000
  if (s.metric === "portable") {
    const r = f.timings?.arms[k].both
    return r ? r.median_us / 1000 : null
  }
  if (s.metric === "macro") return item.macro
  if (s.metric === "hit") return task?.review?.hit
  return task?.[s.metric]
}
function formatted(metric, v) {
  if (v == null) return "—"
  switch (metric) {
    case "hit":
      return number(v, 1)
    case "fp":
    case "fn":
      return number(v)
    case "latency":
    case "portable":
      return dec(v, v < 0.1 ? 3 : 2) + " ms"
    case "ece":
      return pct(v, 2)
    default:
      return dec(v, 5)
  }
}
function ranking(f, s) {
  const order = Object.keys(f.results).sort(
    (a, b) => f.selection.ranking[a].score - f.selection.ranking[b].score || a.localeCompare(b),
  )
  const data = order.map((k) => numberFor(f, s, k))
  const span = Math.max(...data.filter(Number.isFinite), 0.00001)
  const title = metrics[s.metric]
  return `<div class="rrHead"><h2>${title}</h2><small>${s.metric === "hit" ? "同预算，越高越好" : "越低越好"}</small></div>
  <p class="rrNote">按锁定的验证成绩排列。点一行看分母和成本。${s.metric === "latency" ? "验证期框架逐条推断，切换分组不改变耗时。" : s.metric === "portable" ? "本地计算五项预测，不含读取、编码或页面开销。" : ""}</p>
  <div class="rrLineup rrOrder">${order
    .map(
      (k, i) => `<button data-r-focus="${k}" aria-pressed="${k === s.focus}">
     <span>${names[k]}${k === f.selection.choice ? "<small>优选</small>" : ""}</span><i><span style="width:${((data[i] ?? 0) / span) * 100}%"></span></i>
     <b>${formatted(s.metric, data[i])}</b></button>`,
    )
    .join("")}</div>`
}
function five(s, x) {
  return `<div class="rrHorizon">${Object.entries(horizons)
    .map(
      ([key, label], j) =>
        `<div class="${s.target === key ? "rrSelected" : ""}"><small>${label}</small><strong>${dec(x.brier[j], 4)}</strong></div>`,
    )
    .join("")}</div>`
}
function selected(f, s) {
  const x = f.results[s.focus][s.subgroup],
    t = x.tasks?.[s.target]
  const budget = t?.review
  const cost = f.cost.arms[s.focus]
  const ranking = f.selection.ranking[s.focus]
  const times = f.timings?.arms[s.focus]
  const line = `<div class="rrHead"><h2>${names[s.focus]}</h2><span class="rrCaption">${loads[s.load]}</span></div>
 <p class="rrNote">验证综合 ${dec(ranking.score, 5)} · 当前留出组五项平均 ${dec(x.macro, 5)}</p>
 ${five(s, x)}`
  if (!t?.n) return line + "<p>这个分组缺乏可核验的目标。</p>"
  return `${line}
 <div class="rrHead"><h3>${horizons[s.target]} · 状态核验</h3><button class="link" data-r-act="details">看校准 ${icon("right", 14)}</button></div>
 <div class="rrStats">${datum("误报 / 实际关", number(t.fp), `共 ${number(t.fp + t.tn)} 次关`)}
 ${datum("漏报 / 实际开", number(t.fn), `共 ${number(t.fn + t.tp)} 次开`)}
 ${datum("十箱校准偏差", pct(t.ece, 2), `${number(t.n)} 次已核实`)}</div>
 <div class="rrFacts"><span>未核验，不参与打分</span><b>${number(t.missing)} / ${number(x.rows)}</b></div>
 <div class="rrFacts"><span>分到复核 / 其中核实为开</span><b>${number(budget.slots)} / ${number(budget.hit, 1)}</b></div>
 <div class="rrFacts"><span>占用名额但结果未知</span><b>${number(budget.unknown, 1)}</b></div>
 <p class="rrNote">误报和漏报按 50% 门槛。单独的复核比较先依分数分配约 10% 名额，末位同分平分。没有向家庭发送提醒。</p>
 <div class="rrHead rrBreak"><h3>单个样本的成本</h3><button class="link" data-r-act="costs">展开 ${icon("right", 14)}</button></div>
 <div class="rrStats">${datum("训练框架", formatted("latency", cost.latency.median_us / 1000))}
 ${times ? datum("页面模型", formatted("portable", times.both.median_us / 1000)) : datum("框架 P95", formatted("latency", cost.latency.p95_us / 1000))}
 ${datum("压缩参数", dec(cost.bytes / 1024, 1) + " KiB")}</div>
 <p class="rrNote">同一模型的五项预测，逐条计时取中位数。点“展开”查看相同样本交错计时和 P95。</p>
 <div class="rrHead"><h3>跨模型差异</h3><button class="outline" data-r-act="compare">查看配对区间</button></div>`
}

export function results(m, s, f) {
  return `${top(s, f)}
 <div class="rrToolbar rrFilters">
 ${select("Load", "电路", loads, s.load)}${select("Sub", "人群与缺测", subgroups, s.subgroup)}
 ${select("Metric", "横向比较", metrics, s.metric)}${select("Target", "核验时刻", horizons, s.target)}
 </div>
 <div class="rrBody rrDetails">
 <section class="card rrCard">${ranking(f, s)}</section>
 <section class="card rrCard rrRight">${selected(f, s)}
 <p class="rrNote">${loads[s.load]} · ${subgroups[s.subgroup]}。留出分数只报告这次表现。访客、回路和缺测分组按原片段定义，可相互重叠。</p></section>
 </div>`
}

export function details(m, s, f) {
  const x = f.results[s.focus][s.subgroup].tasks[s.target]
  const bins = x.bins.map(
    (r, i) =>
      `<div><span>${i * 10}–${(i + 1) * 10}%</span><span>${number(r.n)}</span><span>${pct(r.p)}</span><span>${pct(r.frequency)}</span></div>`,
  )
  return `<h3>${names[s.focus]} · ${horizons[s.target]}</h3><p>${split[s.part]}，${loads[s.load]}，${subgroups[s.subgroup]}。概率平方误差为 ${dec(x.loss, 5)}。把概率分成十段，按各段样本数加权计算预测均值和实际频率之差的绝对值，得到校准偏差 ${pct(x.ece, 2)}。</p>
 <div class="rrSheetList rrBins"><div><b>概率段</b><b>样本</b><b>预测</b><b>实开</b></div>${bins.join("")}</div>
 <p>整体平均预测 ${pct(x.avg_probability, 2)}，核实为开 ${pct(x.prevalence, 2)}。缺失的 ${number(x.missing)} 个结果不参与计算。</p>
 <p>分时刻误差、分箱和次数合并所有可核验样本。五项综合先在每个种子内独立计算再等权平均，区间按整户重采样。</p>`
}
export function agreement(m, s, f) {
  return `<p>${split[s.part]} · ${loads[s.load]} · 全部样本。每一行是左侧模型减右侧模型的五项平均误差。负数表示左侧误差更低。区间跨零时方向不稳。</p>
 <div class="rrStack">${Object.entries(f.contrasts)
   .map(([key, stats]) => {
     const [a, b] = key.split("-")
     return `<article><h3>${names[a]} − ${names[b]}</h3><b>${sign(stats.delta, 6)}</b><p>整户 95% ${interval(stats.home95)}<br>种子 95% ${interval(stats.seed95)}</p></article>`
   })
   .join("")}</div>`
}
export function modelReport(m, s, f) {
  const r = f.cost.arms[s.focus]
  const t = f.timings?.arms[s.focus]
  const pair = t
    ? `<h3>相同样本交错计时</h3>
  <p>每个种子预热 ${f.timings.warmup} 次，再抽 ${f.timings.samples_per_seed} 个新户验证片段。使用相同输入轮换运行顺序，排除读取文件、特征编码、请求和绘图时间。</p>
  <div class="rrSheetList"><div><b>推断方式</b><b>中位 / P95 毫秒</b></div>
  ${Object.entries({
    framework: "框架 · 五项",
    both: "页面 · 五项",
    typical: "页面 · 仅典型",
    future: "页面 · 四个时距",
  })
    .map(
      ([key, label]) =>
        `<div><span>${label}</span><b>${dec(t[key].median_us / 1000, 3)} / ${dec(t[key].p95_us / 1000, 3)}</b></div>`,
    )
    .join("")}
  </div><p>两种计算的概率最大绝对偏差为 ${t.max_abs.toExponential(2)}。框架支持批量输入，这里只测单个片段。处理器负载会影响绝对时间。</p>`
    : ""
  return `<h3>${names[s.focus]}</h3>
 <div class="rrSheetList">${[
   ["训练和校准", dec(r.total_s, 2) + " 秒"],
   ["仅训练", dec(r.train_s, 2) + " 秒"],
   ["模型文件", number(r.bytes) + " 字节"],
   [r.tree_nodes ? "树节点" : "参数", number(r.tree_nodes ?? r.parameters)],
   ["神经网络更新次数", r.updates],
   ["训练抽样数", r.examples],
   ["平均节点", r.nodes == null ? null : dec(r.nodes, 2)],
   ["平均有向边", r.edges == null ? null : dec(r.edges, 2)],
   ["批量补齐到节点数", r.padded_nodes],
   ["逐条推断中位数", dec(r.latency.median_us, 1) + " 微秒"],
   ["逐条推断 P95", dec(r.latency.p95_us, 1) + " 微秒"],
 ]
   .filter(([, v]) => v != null)
   .map(([a, b]) => `<div><span>${a}</span><b>${b}</b></div>`)
   .join("")}</div>
 <p>时间为本机验证期各随机种子中位数。每个种子先预热，再对 ${r.latency.samples} 个已编码的样本逐条运行训练框架和校准。页面上的单片段推断另用 Python 标准库。</p>${pair}`
}

const delta = (x, y) => (x == null || y == null ? null : x - y)
const gates = {
  support: "分组样本不足",
  positives: "已知开启样本不足",
  pooled: "总体误差",
  subgroup: "分组误差",
  per_task: "单项误差",
  per_seed: "单种子误差",
  max_miss: "漏报增幅",
  min_edges_saved: "减少边数",
  min_nodes_saved: "减少节点",
  min_speed: "推断提速",
}
function screening(s, f) {
  const a = f.shadow.audits[s.probe]
  const cost = f.cost[s.probe]
  const r = f.shadow.thresholds
  const chosen = f.shadow.disabled
  const latency =
    f.timing && chosen === s.probe
      ? `<p class="rrNote">另外一次配对复测，框架提速 ${pct(f.timing.framework.median_gain)}，页面模型提速 ${pct(f.timing.both.median_gain)}。负值表示变慢，复测不改变选择。</p>`
      : ""
  let message = chosen
    ? `验证期仅将「${cuts[chosen]}」列入影子对照。`
    : "没有整组遮挡通过全部门槛，保留完整图。"
  return `<div class="rrHead rrBreak"><h3>能否长期停用</h3></div><p class="rrNote">${message}这里的试切不改变空间事实、绑定或控制。</p>
 ${
   a
     ? `<div class="rrStats">${datum("节点减少", pct(a.nodes_saved), `要求 ≥ ${pct(r.min_nodes_saved, 0)}`)}
 ${datum("边减少", pct(a.edges_saved), `要求 ≥ ${pct(r.min_edges_saved, 0)}`)}
 ${datum("中位提速", pct(a.latency_saved), `要求 ≥ ${pct(r.min_speed, 0)}`)}</div>
 <div class="rrFacts"><span>完整 / 遮挡后的耗时</span><b>${dec(f.cost.base.median_us / 1000, 2)} / ${dec(cost.median_us / 1000, 2)} ms</b></div>
 <p class="rrNote">${a.rejected.length ? "未通过项为" + a.rejected.map((k) => gates[k]).join("、") + "。" : "本组通过验证门槛。"}提速按种子内配对后取中位数。</p>`
     : `<p class="rrNote">本项只用于诊断。选「B 浴室全组」或「B 的四路探头」可查看精简图的验证门槛。</p>`
 }
 ${latency}<details class="rrOpen"><summary>复核全部精简方案</summary>
  <p class="rrNote">每个验证分组至少 ${r.min_rows} 个时点，检查漏报时需 ${r.min_positive} 个开机样本。平均误差增幅上限 ${r.pooled}，分组 ${r.subgroup}，单任务 ${r.per_task}，单种子 ${r.per_seed}，漏报率增加最多 ${pct(r.max_miss)}。</p>
  ${Object.entries(f.shadow.audits)
    .map(
      ([key, check]) =>
        `<button data-r-probe="${key}"><b>${cuts[key]}</b><span>${check.rejected.map((k) => gates[k]).join("、") || "通过"}</span></button>`,
    )
    .join("")}
 </details>`
}

function shifts(m, s, f) {
  const x = f.diagnostics[s.audit]
  const paired = f.interventions[s.audit]
  return `<section class="card rrCard">
 <div class="rrHead"><h2>同一晚，换一套观测</h2>${select("Audit", "对比模型", clipped(names, Object.keys(f.interventions)), s.audit)}</div>
 <p class="rrNote">${split[s.part]} · 全部 ${number(f.nights)} 晚。分别更改观测，保持状态标签相同。差值为左减右，展示整户重采样 95% 区间。沿用旧房间归属仅作为离线反例。</p>
 <div class="rrInterventions">${Object.entries(paired)
   .map(([key, p]) => {
     const [a, b] = key.split("-")
     return `<div><span>${surfaces[a]} − ${surfaces[b]}</span><small>${dec(x[a].macro, 5)} − ${dec(x[b].macro, 5)}</small><b>${sign(p.delta, 5)}</b><span>${interval(p.home95)}</span></div>`
   })
   .join("")}</div>
 <div class="rrHead rrBreak"><h3>只改变输入字段</h3><small>相对原始观测的误差变化</small></div>
 <div class="rrFieldDrops">${["no_meter", "no_age", "no_history", "no_quality"].map((k) => datum(surfaces[k], sign(delta(x[k].macro, x.main.macro), 5))).join("")}</div>
 </section>`
}

export function masks(m, s, f) {
  const list = f.ablations
  const ref = list.base[s.slice]
  const cur = list[s.probe][s.slice]
  const series = m.cuts.map((key) => ({ key, v: delta(list[key][s.slice].macro, ref.macro) }))
  const paired = s.slice === "all" ? list[s.probe].paired : null
  function group(single) {
    const part = series.filter((x) => Object.hasOwn(m.singles, x.key) === single)
    const max = Math.max(...part.map((x) => Math.abs(x.v ?? 0)), 1e-6)
    const rows = part
      .map(({ key, v }) => {
        const w = (48 * Math.abs(v ?? 0)) / max
        return `<button data-r-probe="${key}" aria-pressed="${key === s.probe}"><span>${cuts[key]}</span><i><span class="${v > 0 ? "rrRaise" : "rrLower"}" style="width:${w}%;left:${v < 0 ? 50 - w : 50}%"></span></i><b>${sign(v, 5)}</b></button>`
      })
      .join("")
    return `<div class="rrHead"><h3>${single ? "切断一条边" : "成组遮挡"}</h3><small>刻度 ±${dec(max, 6)}</small></div><div class="rrLineup rrDiverge">${rows}</div>`
  }
  return `${top(s, f)}
 <div class="rrToolbar rrMaskFilters">
 ${select("Slice", "家庭与情境", maskGroups, s.slice)}${cutSelect("Probe", m, s.probe, false)}
 <button class="outline" data-r-example="show">去片段试切 ${icon("right", 16)}</button>
 </div>
 <div class="rrBody rrDetails">
 <section class="card rrCard"><h2>遮住关系后的误差变化</h2>
 <p class="rrNote">${names[m.graph]} · 只看原回路。两组分开定标，右侧为误差增加，左侧为下降。点一项查看明细。</p>
 ${group(true)}${group(false)}</section>
 <section class="card rrCard rrRight">
  <div class="rrHead"><h2>${cuts[s.probe]}</h2><small>${maskGroups[s.slice]} · ${number(cur.rows)} 晚</small></div>
  <div class="rrStats">${datum("完整图", dec(ref.macro, 5))}${datum("遮挡后", dec(cur.macro, 5))}${datum("误差变化", sign(delta(cur.macro, ref.macro), 5))}</div>
  ${paired ? `<p class="rrNote">整户 95% ${interval(paired.home95)}<br>种子 95% ${interval(paired.seed95)}</p>` : "<p class='rrNote'>本项只展示样本估计，不能从小差值断言连接无用。</p>"}
  <div class="rrHead rrBreak"><h3>分任务误差变化</h3><small>合并可核验样本</small></div>
  ${Object.values(horizons)
    .map(
      (title, j) =>
        `<div class="rrFacts"><span>${title} · ${number(cur.known[j])} 晚</span><b>${sign(delta(cur.brier[j], ref.brier[j]), 5)}</b></div>`,
    )
    .join("")}
  ${screening(s, f)}
 </section></div>
 ${shifts(m, s, f)}`
}
