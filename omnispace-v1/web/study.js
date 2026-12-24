import { $, esc, icon, sheet, jsonBlock } from "./common.js"
import { duration, edges, names, options, policyNames, prob, row, tasks } from "./learning.js"

import { rareBoard, rareProtocol, rareListener } from "./rare.js"

const splits = { test_time: "同户 · 后续日期", test_unseen: "全新家庭" }
const tabs = { state: "状态预测", mask: "关系与遮挡", agent: "询问与记忆", rare: "两小时" }
const segments = {
  all: "全部时点",
  first_night: "首晚",
  guests: "有访客",
  rare: "罕见情况",
  winter: "冬季",
  replaced: "更换设备",
  offline: "离线",
  reminded: "提示分支",
  heating_only: "只关取暖",
  silent: "静默分支",
}
const indicators = { state: "九项综合", ...tasks }
const groups = {
  all: "所有关系",
  cross_room: "跨房间",
  heating: "取暖相关",
  spatial: "空间相关",
  usage: "使用与时间",
}
const inputs = {
  bath: "浴室信号",
  climate: "温湿度与室外",
  earlier_nights: "之前各晚",
  heater: "取暖读数",
  meter: "独立功率",
  observed: "主要读数",
  related: "取暖同源与历史",
  time: "时间特征",
}
const part = {
  fit: "拟合",
  cal: "校准",
  val_time: "同户验证",
  val_unseen: "新户验证",
  test_time: "同户最终",
  test_unseen: "新户最终",
}
const counts = {
  attempts: "实际询问",
  unique_confirmations: "获得确认",
  delayed: "延迟回答",
  silent: "静默",
  unresolved: "未解决",
  shadow_reminders: "影子建议",
}
const float = (x, n = 4) => (x == null ? "—" : x.toFixed(n))
const signed = (x, n = 5) =>
  x == null ? "—" : Math.abs(x) < 0.5 * 10 ** -n ? float(0, n) : (x > 0 ? "+" : "") + float(x, n)
const integer = (x) => (x == null ? "—" : x.toLocaleString("zh-CN", { maximumFractionDigits: 1 }))
const pct = (x) => (x == null ? "—" : prob(x, 1))
const stat = (label, value, caption = "") =>
  `<div><small>${esc(label)}</small><strong>${esc(value)}</strong>${caption ? `<p>${esc(caption)}</p>` : ""}</div>`
const select = (key, label, vals, v) =>
  `<label class="filter"><span>${label}</span><select id="${key}">${options(vals, v)}</select></label>`
const choice = (attr, vals, k) =>
  `<div class="tabs">${Object.entries(vals)
    .map(([id, label]) => `<button data-${attr}="${id}" aria-pressed="${id === k}">${esc(label)}</button>`)
    .join("")}</div>`
const grid = (heading, rows, cls = "") =>
  `<div class="studyTable ${cls}"><table><thead><tr>${heading.map((h) => `<th scope="col">${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map(([label, ...cols]) => `<tr><th scope="row">${esc(label)}</th>${cols.map((v) => `<td>${esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
const applyButton = (label = "用这个模型回放") =>
  `<button class="primary" data-study="apply">${label} ${icon("next", 16)}</button>`

function protocol(r) {
  const rows = Object.entries(part).map(([k, caption]) => {
    const m = r.partitions[k]
    return [caption, m.families, m.time_days.join("–"), integer(m.count)]
  })
  sheet(
    "实验方法与复验",
    `<h3>仅使用合成家庭</h3>
  <p>按户独立生成。已知家庭留出后续日期，新户验证与新户最终使用两批独立家庭。分区之间留出间隔。迟到的回答只在到达后可用。</p>
  ${grid(["分区", "家庭", "日期序号", "时点"], rows)}
  <h3>先选择，再开封</h3>
  <p>分类用均方概率误差（Brier），时长用平均绝对误差除以 120 分钟。九个状态任务等权。按两种验证分区等权择优，最终分区只用于报告。三项偏好任务单独评分。</p>
  <p>神经网络用相同的五个种子和每次 480 步更新。确定性方法训练一次。分时长阈值树在 24 个五分钟档学习超过该时长的概率，取单调曲线的中位数。绝对误差树有时退化为恒零，结果仍保留。</p>
  <p>表中为各次独立评价的均值。校准误差（ECE）按十个等宽箱计算。计时来自 Cloud CPU 上预加载的单样本推理，会受机器负载影响。演示使用确定性方法或种子 ${r.seed}，不含真实家居数据。</p>
  <h3>复验命令</h3><pre>python -m experiments.study all --root runs/reproduction</pre>
  <p class="note">使用已安装实验依赖的新目录。已运行的实验可将 all 改为 verify 校验产物。完整步骤见 experiments/README.md。</p>
  <h3>选择清单 SHA-256</h3><code>${r.selection}</code>
  <h3>最终报告 SHA-256</h3><code>${r.results}</code>
  <details><summary>查看分区摘要</summary>${jsonBlock(r.partitions)}</details>`,
  )
}

function cardTitle(name, note = "") {
  return `<div class="studyHeading"><h2>${name}</h2>${note ? `<span>${note}</span>` : ""}</div>`
}
function board(r, c) {
  const s = c.split
  const a = r.models[c.model]
  const m = a.splits[s]
  const criterion = {
    validation: "验证综合",
    state: "所选分区综合",
    rare: "罕见情况综合",
    runtime: "推理中位数",
    ...Object.fromEntries(r.ablations.axes.slice(1, 10).map((k) => [k, tasks[k]])),
  }
  const scores = r.order.map((k) => {
    const x = r.models[k],
      y = x.splits[s]
    const val =
      c.sort === "validation"
        ? x.validation
        : c.sort === "state"
          ? y.primary.mean
          : c.sort === "rare"
            ? y.slices.rare.loss
            : c.sort === "runtime"
              ? x.runtime.p50_ms
              : duration(c.sort)
                ? y.tasks[c.sort].mae_min
                : y.tasks[c.sort].loss
    return { k, val, x }
  })
  const unit = c.sort === "runtime" ? " ms" : duration(c.sort) ? " 分钟" : ""
  const top = Math.max(...scores.map((q) => q.val || 0), 1e-10)
  scores.sort((a, b) => (a.val ?? Infinity) - (b.val ?? Infinity))
  const line = ({ k, val, x }) =>
    `<button class="scoreRow" data-candidate="${k}" aria-pressed="${c.model === k}"><span>${esc(names[k])}${k === r.default ? `<em>默认</em>` : ""}</span><i><b style="width:${Math.max(0, (100 * val) / top)}%"></b></i><strong>${float(val, unit ? 2 : 4)}${unit}</strong><small>${float(x.splits[s].primary.mean)}</small></button>`
  const cost = `<div class="studyStats cost">${stat("推理 P50", float(a.runtime.p50_ms, 2) + " ms") + stat("推理 P95", float(a.runtime.p95_ms, 2) + " ms") + stat("训练用时", float(a.train_seconds, 2) + " 秒") + stat("压缩权重", float(a.weight_bytes / 1024, 1) + " KiB")}</div>`
  const recall = m.tasks.on2h
  return `<div class="studyStack">
    <section class="card studyCard scores">
      <div class="studyLine">${cardTitle("候选比较")}${select("sort", "排序", criterion, c.sort)}</div>
      <div class="colHeader"><span>模型 · 点选查看</span><span>${c.sort === "validation" ? "两组验证等权" : splits[s]}</span><b>${c.sort === "runtime" ? "用时" : "误差"} ↓</b><span>分区综合</span></div>
      ${scores.map(line).join("")}
      <p class="note">条长从零开始，越短越好。分类按 Brier，时长按分钟。默认模型已按验证综合选定。切换排序不改变选择。</p>
    </section>
    <section class="card studyCard modelDetail">
      <div class="studyLine">${cardTitle(names[c.model])}<span class="mLabel">${a.n === 1 ? "确定性模型" : "五次训练"}</span></div>
      <div class="studyStats keyScores">${stat("验证综合", float(a.validation, 5), a.calibration === "raw" ? "使用原始输出" : "校准后") + stat("最终综合", float(a.test, 5), "两组最终等权") + stat(splits[s], float(m.primary.mean, 5), a.n > 1 ? "标准差 " + float(m.primary.sd, 5) : "单次拟合")}</div>
      <div class="studyCallout">${icon("info", 18)}<p>在${splits[s]}中，2 小时后仍开占 ${pct(recall.prevalence)}。按 0.5 判定漏掉 ${pct(recall.fnr)} 的此类情况。低综合误差不能保证及时提醒。</p></div>
      ${cost}
      <div class="studyLine useModel"><button class="link" data-study="model">训练与分组 ${icon("right", 14)}</button>${applyButton()}</div>
      ${pairChart(r, c)}
    </section>
  </div>
  ${taskTable(r, c, m)}`
}
function pairChart(r, c) {
  const opts = Object.fromEntries(
    Object.keys(r.comparisons).map((k) => [
      k,
      k
        .split(" - ")
        .map((t) => names[t])
        .join(" − "),
    ]),
  )
  const d = r.comparisons[c.pair][c.split]
  const radius = Math.max(Math.abs(d.p025), Math.abs(d.p975), Math.abs(d.mean), 1e-8) * 1.1
  const pos = (value) => 50 + (50 * value) / radius
  const overlap = d.p025 <= 0 && d.p975 >= 0
  return `<section class="pairCompare"><h3>配对差值 · 95% 区间</h3>
  ${select("pair", "比较", opts, c.pair)}
  <div class="diffGraphic" aria-hidden="true"><i></i><b style="left:${pos(d.p025)}%;width:${pos(d.p975) - pos(d.p025)}%"></b><span style="left:${pos(d.mean)}%"></span></div>
  <div class="rangeLegend"><span>前者误差小</span><span>0</span><span>后者误差小</span></div>
  <p>差值 <strong>${signed(d.mean)}</strong>　区间 [${signed(d.p025)}, ${signed(d.p975)}]</p>
  <p class="note">${d.homes} 户成对重采样 ${integer(d.resamples)} 次。${overlap ? "区间覆盖零，无法分出稳定优劣。" : "区间未覆盖零。"}多组探索比较未校正。</p></section>`
}
function taskTable(r, c, m) {
  const keys = r.ablations.axes.slice(1, 10)
  const body = keys.map((k) => {
    const v = m.tasks[k]
    const ratio = v.budget?.positives ? v.budget.tp / v.budget.positives : null
    return [
      tasks[k],
      integer(v.n),
      duration(k) ? float(v.mae_min, 2) + " 分" : float(v.loss),
      pct(v.prevalence),
      pct(v.fpr),
      pct(v.fnr),
      pct(v.ece),
      pct(ratio),
    ]
  })
  return `<section class="card studyCard taskScores">
  <div class="studyLine">${cardTitle("九项状态任务", names[c.model] + " · " + splits[c.split])}${select("task", "查看明细", Object.fromEntries(keys.map((k) => [k, tasks[k]])), c.task)}</div>
  ${grid(["预测任务", "可评分", "误差", "正例率", "误报率", "漏报率", "校准误差", "前 10% 召回"], body, "wideTable")}
  ${taskDetail(c, m.tasks[c.task])}
  <p class="note">仅计可核验样本。误报与漏报按 0.5 分类。前 10% 召回表示若只复核高分的一成样本，能找到多少正例，限离线比较。时长显示平均绝对误差。</p>
 </section>`
}
function taskDetail(c, t) {
  const info = duration(c.task)
    ? stat("平均绝对误差", float(t.mae_min, 2) + " 分钟") + stat("标准化误差", float(t.loss))
    : stat("误报", integer(t.fp)) +
      stat("漏报", integer(t.fn)) +
      stat("正例数", integer(t.tp + t.fn)) +
      stat("平均预测", pct(t.avg_probability)) +
      stat("实际比例", pct(t.prevalence))
  return `<div class="studyStats taskStats">${stat(tasks[c.task], "明细") + stat("缺标签 / 可评分", integer(t.missing) + " / " + integer(t.n)) + info}</div>`
}
function modelSheet(r, c) {
  const m = r.models[c.model]
  const list = m.splits[c.split].slices
  sheet(
    names[c.model],
    `<p>${splits[c.split]} · ${m.n} 次独立评价</p>
    ${row("原始输出 · 验证", float(m.raw, 6))}${row("校准输出 · 验证", float(m.calibrated, 6))}${row("最终使用", m.calibration === "raw" ? "原始输出" : "校准输出")}
    ${row("参数或树节点与截距", integer(m.parameters))}
    <p class="note">图网络使用可训练标量数。不同模型的参数计数口径有差异，不能直接当作延迟或内存。</p>
    <h3>分组表现</h3>
    ${grid(
      ["分组", "时点", "综合损失"],
      Object.entries(segments).map(([k, n]) => [n, integer(list[k].n), float(list[k].loss, 5)]),
    )}
    <p class="note">分组会重叠。没有样本或缺少足够的可核验标签时，不填损失。</p>
    ${applyButton("去七晚回放试用")}`,
  )
}

function titleOf(a, key) {
  const [type, id] = key.split(":")
  return type === "input" ? inputs[id] : type === "group" ? groups[id] : edges[a.edge_sets[key][0]]
}
const classes = { group: "成组关系", edge: "逐条关系", input: "输入信号" }
function probe(r, c) {
  const a = r.ablations
  const isInput = c.kind === "input"
  const alg = isInput ? c.algorithm : a.graph
  const sample = a.models[alg][c.split]
  const axis = a.axes.indexOf(c.axis)
  const items = Object.entries(sample.trials)
    .filter(([k]) => (c.kind === "edge" ? !k.includes(":") : k.startsWith(c.kind + ":")))
    .map(([key, d]) => ({ key, val: d.delta[axis], label: titleOf(a, key) }))
    .sort((p, q) => Math.abs(q.val) - Math.abs(p.val))
  const width = Math.max(1e-9, ...items.map((d) => Math.abs(d.val)))
  const item = items.find((d) => d.key === c.drop) || items[0]
  c.drop = item.key
  const lines = items
    .map(({ key, val, label }) => {
      const n = (48 * Math.abs(val)) / width
      return `<button class="maskLine" data-drop="${esc(key)}" aria-pressed="${key === c.drop}">
   <span>${esc(label)}</span><i aria-hidden="true"><b class="${val > 0 ? "worse" : "better"}" style="left:${val > 0 ? 50 : 50 - n}%;width:${n}%"></b></i><strong>${signed(val, 6)}</strong></button>`
    })
    .join("")
  const detail = sample.trials[c.drop]
  const gate = sample.modulation?.[c.drop]
  const cut = a.edge_sets[c.drop] || []
  const canAdjust =
    !isInput || ["input:heater", "input:related", "input:bath", "input:climate"].includes(c.drop)
  return `<div class="studyStack">
  <section class="card studyCard maskBoard">
   <div class="studyLine">${cardTitle("移除后误差的变化")}${select("axis", "任务", indicators, c.axis)}</div>
   <div class="studyLine masks">${choice("kind", classes, c.kind)}
   ${isInput ? select("algorithm", "模型", Object.fromEntries(Object.keys(a.models).map((k) => [k, names[k]])), alg) : `<small>${names[alg]}</small>`}</div>
   <div class="maskHeader"><span>遮挡对象</span><div><small>变好</small>0<small>变差</small></div><span>损失差</span></div>
   ${lines}
   <p class="note">正数代表遮挡后误差变大。每次只移除选定项，其余输入保持原样。关系归一化常数固定，去掉全部关系仍保留节点特征。时长按 120 分钟归一。</p>
  </section>
  <section class="card studyCard maskDetail">
   ${cardTitle(item.label, classes[c.kind])}
   <div class="studyStats">${stat(indicators[c.axis], signed(item.val, 6), item.val == null ? "缺少评分" : Math.abs(item.val) < 5e-7 ? "显示精度内无变化" : item.val > 0 ? "遮挡后误差增大" : "遮挡后误差减小") + (axis === 0 ? stat("误差上升次数", detail.individual.filter((v) => v > 0).length + " / " + detail.individual.length, names[alg]) : stat("九项综合", signed(detail.delta[0], 6), names[alg]))}</div>
   ${gate ? `<h3>动态调制强度</h3>${row("均值", float(gate.mean, 3) + "×")}${row("最小到最大", float(gate.min, 2) + "× – " + float(gate.max, 2) + "×")}${row("组内标准差均值", float(gate.mean_within_sd, 3))}` : ""}
   ${cut.length ? `<details open><summary>移除 ${cut.length} 条关系</summary><div class="chipList">${cut.map((i) => `<span>${edges[i]}</span>`).join("")}</div></details>` : `<p>${c.drop === "input:earlier_nights" ? "清空此前七夜记录，保留当晚观测。" : "只对模型隐藏这些输入。"}</p><code>${esc(a.signal_sets[c.drop.slice(6)].join(" · "))}</code>`}
   <div class="seedStrip">${detail.individual.map((v, i) => `<div><small>${sample.seeds.length === 1 ? "单次拟合" : "种子 " + sample.seeds[i]}</small><strong>${signed(v, 6)}</strong></div>`).join("")}</div>
   <p class="note">上面逐次列出九项综合变化。权重或单条关系的变化不能证明因果关系。预测不会写回观测或授予权限。</p>
   ${canAdjust ? applyButton("在回放中试试这组遮挡") : ""}
  </section></div>`
}
const armNames = { fixed: "较早询问", active: "择时再问" }
function policy(r, c) {
  const samples = r.policies[c.split]
  const active = samples[c.arm]
  const count = active.counts
  const subject = { goal: "希望关闭", value: "欢迎提醒", delay10: "等待十分钟" }
  const rows = Object.entries(policyNames).map(([k, name]) => {
    const q = active.methods[k][c.question]
    return [
      name,
      integer(q.n),
      float(q.loss),
      pct(q.coverage),
      pct(q.accuracy_on_decided),
      integer(q.fp),
      integer(q.fn),
      pct(q.ece),
    ]
  })
  const truth = Object.entries(policyNames).map(([k, name]) => {
    const m = active.methods[k],
      q = m[c.check]
    return [
      name,
      integer(q.n),
      integer(q.tp),
      integer(q.fp),
      integer(q.fn),
      integer(q.tn),
      integer(m.paired_n),
    ]
  })
  const info = (key) => {
    const sample = samples[key].counts
    return `<section class="card studyCard armBox ${c.arm === key ? "picked" : ""}">
  <div class="studyLine">${cardTitle(armNames[key], sample.attempts + " / " + sample.cap + " 预算")}<button class="link" data-arm="${key}" aria-pressed="${c.arm === key}">${c.arm === key ? icon("check", 15) + " 已选择" : "查看此组 " + icon("right", 15)}</button></div>
  <p class="note">${key === "fixed" ? "曾经或正在边观影边取暖，首次符合条件时询问。" : "有过类似经历后，另等一次打开应用且浴室门已关的机会。"}</p>
  <div class="ratioBar"><i style="width:${100 * sample.completion}%"></i></div>
  <div class="studyStats armStats">${stat("确认比例", pct(sample.completion))}${Object.entries(counts)
    .map(([k, text]) => stat(text, integer(sample[k])))
    .join("")}</div></section>`
  }
  return `<div class="studyArms">${info("fixed")}${info("active")}</div>
  <section class="card studyCard taskScores">
   <div class="studyLine">${cardTitle("明确回答", armNames[c.arm] + " · " + splits[c.split])}${select("question", "判断", subject, c.question)}</div>
   ${grid(["策略", "有标签", "Brier", "给出判断", "判断准确率", "误报", "漏报", "校准误差"], rows, "wideTable")}
   <p class="note">只对已有明确证据的标签打分。给出判断的比例与准确率单列，误报和漏报按 0.5 强制分类。静默不会被当成拒绝。相同预算下，获得回答的家庭可能不同，不能据此断定哪种时机普遍更好。</p>
  </section>
  <section class="card studyCard taskScores">
   <div class="studyLine">${cardTitle("模拟器压力测试", "潜在目标仅供评分")}${choice("check", { review: "内部复核", shadow: "影子建议" }, c.check)}</div>
   ${grid(["策略", "机会数", "正确识别", "误报", "漏报", "正确排除", "双项有反馈"], truth, "wideTable")}
   <p class="note">该表用模拟器保留的目标和提醒价值作为答案。判断时无法读取它们。双项有反馈表示同时明确回答过两个问题的样本数。模型只能改变内部复核，影子建议还需适用的明确记忆。小数为多次运行均值。</p>
   <div class="studyStats">${stat("每户每周最多", count.maximum_per_home_week + " 次") + stat("询问策略均耗时", float(count.ms_per_row, 3) + " ms") + stat("对外发送", count.sent) + stat("设备命令", count.commands)}</div>
  </section>`
}
export async function mount(root, initial, send) {
  if (location.hash.split("/")[1] === "d2") {
    const { mountTrial } = await import("./d2.js")
    return mountTrial(root)
  }
  if (location.hash.split("/")[1] === "rooms") {
    const { mountRooms } = await import("./rooms.js")
    return root.isConnected ? mountRooms(root) : {}
  }
  if (location.hash.split("/")[1] === "asking") {
    const { mountAsking } = await import("./asking.js")
    return root.isConnected ? mountAsking(root) : {}
  }
  let r = initial
  const c = {
    view: location.hash === "#study/rare" ? "rare" : "state",
    rareMode: "review",
    rareMetric: "hit",
    rareModel: r.rare?.choice?.selected ?? "compact",
    split: "test_unseen",
    model: r.default,
    pair: "ordinal_trees - object_gate",
    sort: "validation",
    task: "on2h",
    axis: "state",
    kind: "group",
    algorithm: r.ablations.graph,
    drop: "group:all",
    arm: "fixed",
    check: "review",
    question: "goal",
  }
  root.classList.add("studyRoot")
  function draw() {
    const rare = c.view === "rare"
    const group = r.rare?.results?.[c.split]?.overall[c.rareModel]
    const subtitle = rare
      ? "两小时专题 · 独立合成家庭 · 仅做离线复核"
      : `${r.order.length} 种方法 · 合成时序 · 验证后锁定选择，最终测试只做评估`
    const partition = rare
      ? group
        ? { families: r.rare.households[c.split], count: group.known + group.missing }
        : null
      : r.partitions[c.split]
    const active = document.activeElement
    const focus = active instanceof HTMLElement && root.contains(active) ? active : null
    root.innerHTML = `<div class="title"><div><h1>模型实测</h1><p>${subtitle}</p></div>
   <div class="studyActions"><a class="coreLink" href="#study/d2">21:05 要提醒吗？ ${icon("right", 16)}</a><a class="coreLink" href="#study/rooms">两间浴室 ${icon("right", 16)}</a><a class="coreLink" href="#study/asking">问一次，选哪天？ ${icon("right", 16)}</a>
   <button class="outline" data-study="protocol">${icon("info", 16)}实验方法</button></div></div>
   <div class="reportBar">${choice("view", tabs, c.view)}<div><small>${partition ? integer(partition.families) + " 户 · " + integer(partition.count) + " 个时点" : ""}</small>${choice("split", splits, c.split)}</div></div>
   ${rare ? rareBoard(r.rare, c) : { state: board, mask: probe, agent: policy }[c.view](r, c)}`
    if (focus?.id) $("#" + focus.id, root)?.focus({ preventScroll: true })
    else if (focus?.dataset) {
      const attr = Object.keys(focus.dataset)[0]
      if (attr) $(`[data-${attr}="${CSS.escape(focus.dataset[attr])}"]`, root)?.focus({ preventScroll: true })
    }
  }
  async function listener(el) {
    const d = el.dataset
    if (d.study === "protocol") return c.view === "rare" ? rareProtocol(r.rare) : protocol(r)
    if (d.study === "rare-detail") return rareListener(r.rare, c)
    if (d.rare) {
      c.rareModel = d.rare
      draw()
      return
    }
    if (d.view) window.history.replaceState(null, "", d.view === "rare" ? "#study/rare" : "#study")
    if (d.study === "model") return modelSheet(r, c)
    if (d.study === "apply") {
      const mask = c.view === "mask"
      const model = mask ? (c.kind === "input" ? c.algorithm : r.ablations.graph) : c.model
      const edges = mask ? r.ablations.edge_sets[c.drop] || [] : []
      const block = mask && c.kind === "input" ? c.drop.slice(6) : "none"
      return send("options", { model, mask: block === "heater" ? "heating" : block, edges, fail: false })
    }
    for (const k of ["view", "split", "candidate", "kind", "drop", "arm", "check"])
      if (d[k]) {
        c[k === "candidate" ? "model" : k] = d[k]
        draw()
        if (d.candidate && matchMedia("(max-width: 960px)").matches) modelSheet(r, c)
        return
      }
  }
  function change(el) {
    if (
      [
        "sort",
        "pair",
        "task",
        "axis",
        "algorithm",
        "question",
        "rareMode",
        "rareModel",
        "rareMetric",
      ].includes(el.id)
    ) {
      c[el.id] = el.value
      draw()
    }
  }
  draw()
  return {
    listener,
    change,
    render(data) {
      r = data
    },
  }
}
