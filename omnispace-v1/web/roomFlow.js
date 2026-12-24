import { icon } from "./common.js"
import { node, title, value, pct, roleNames, tabs } from "./roomWords.js"

const stages = { 0: "长期权重", 1: "第 1 层", 2: "第 2 层" }
const rels = ["同一设备", "同一空间", "另一间浴室", "公共情境"]
const groupOf = (graph, j) => graph?.nodes.findIndex((group) => group.includes(j)) ?? -1

function branches(m, s, f) {
  const before = f.graph,
    after = f.graph_after
  const [focus, dest] = m.singles[s.cut] ?? [null, 0]
  const recv = groupOf(before, dest),
    next = groupOf(after, dest)
  const layer = Number(s.layer)
  const rows = []
  if (!before) return null
  for (const [index, slots] of before.nodes.entries()) {
    if (index === recv) continue
    const col = groupOf(after, slots[0])
    const removed = !!after && (col < 0 || next < 0 || after.links[next][col] === -1)
    const beforeWeights = before.weights.map((mat) => mat[recv][index])
    const afterWeights = after?.weights.map((mat) => (removed ? 0 : mat[next][col]))
    const match = Object.keys(m.singles).find(
      (key) => slots.includes(m.singles[key][0]) && before.nodes[recv].includes(m.singles[key][1]),
    )
    rows.push({
      index,
      slots,
      name: node(m, slots),
      selected: slots.includes(focus),
      title: rels[before.links[recv][index]],
      removed,
      match,
      beforeWeights,
      afterWeights,
      weight: beforeWeights[layer],
      changed: afterWeights?.[layer],
    })
  }
  return { target: before.nodes[recv], rows, layer }
}

function curve(i, active, w) {
  const y = 26 + 54 * i
  const ty = 91 + 22 * i
  const width = 1 + Math.sqrt(w) * 9
  const stroke = active ? "#ab5529" : "#328771"
  return `<path d="M0 ${y} C 54 ${y} 60 ${ty} 124 ${ty}" vector-effect="non-scaling-stroke" stroke="${stroke}" stroke-width="${width}" ${active ? 'stroke-dasharray="5 5"' : ""} fill="none" opacity="${active ? 0.86 : Math.min(1, 0.49 + w * 5)}"/><path fill="${stroke}" d="M 120 ${ty - 5} l10 5 -10 5Z" />`
}

export function flow(m, s, f) {
  const data = branches(m, s, f)
  if (!data) return `<p class="rrAlert">关系模型不可用。可继续查看传感读数和其余模型的预测。</p>`
  const { target, rows } = data
  // Reserve the first port for the edge under test. Keep the other four
  // slots stable when moving between the prior and the two message layers.
  const order = [...rows].sort((a, b) => b.beforeWeights[2] - a.beforeWeights[2] || a.index - b.index)
  const focus = order.find((x) => x.selected) || order.find((x) => x.removed)
  const shown = (focus ? [focus, ...order.filter((x) => x.index !== focus.index)] : order).slice(0, 5)
  const paths = shown.map((x, i) => curve(i, x.removed, x.weight)).join("")
  const labels = shown
    .map(
      (row) =>
        `<button data-r-node="${row.index}" class="${row.removed ? "rrRemoved" : ""}" aria-label="查看${row.name}到${node(m, target)}的权重，遮挡前${pct(row.weight, 2)}${row.removed ? "，已遮挡" : ""}"><span>${row.name}${row.removed ? "<i>断</i>" : ""}</span><b>${pct(row.weight)}</b></button>`,
    )
    .join("")
  const masked = f.graph_after
  const explain = focus?.selected ? `选中${focus.name} → ${node(m, target)}。` : ""
  return `<div class="rrLinksHead"><h2>哪些信号传入？</h2>${tabs("layer", stages, s.layer, "查看传递层")}</div>
 <div class="rrFlow">
   <div>${labels}</div>
   <svg aria-hidden="true" focusable="false" preserveAspectRatio="none" viewBox="0 0 130 268">${paths}</svg>
   <button class="rrSink" data-r-target="show">${icon(target[0] === 0 ? "flame" : "graph", 22)}<span>${node(m, target)}</span><small>${target.length} 个通道</small></button>
 </div>
 <div class="rrGraphFoot"><span>${f.graph.nodes.length} 节点 · ${f.graph.edges} 条边${masked ? ` → ${masked.nodes.length} 节点 · ${masked.edges} 条边` : ""}</span><button class="link" data-r-all="show">全部 ${rows.length} 路 ${icon("right", 14)}</button></div>
 <p class="rrNote">${explain}显示完整图的输入权重，${focus ? "选中或断开的连接置顶，" : ""}其余按第 2 层权重排列。权重不能说明因果。</p>`
}

export function weights(m, s, f) {
  const { target, rows, layer } = branches(m, s, f)
  return `<p>按${stages[layer]}排列 · 接收端为${node(m, target)}。同一轮由所有允许传入的边分配权重。全部切断时总和为 0。</p>
 <div class="rrSheetList">${[...rows]
   .sort((a, b) => b.weight - a.weight)
   .map(
     (x) =>
       `<button data-r-node="${x.index}"><span>${x.name}<small>${x.title}</small></span><span>${pct(x.weight, 2)} ${x.changed == null ? "" : `→ ${x.removed ? "断开" : pct(x.changed, 2)}`}</span>${icon("right", 14)}</button>`,
   )
   .join("")}</div>`
}
export function channelHistory(m, f, slots) {
  return `<div class="rrHistory">${slots
    .map((j) => {
      const row = f.rows[j]
      return `<div><b>${title(m, j)}</b>${row ? row.map((item, k) => `<div><small>${ago(m.frames[k])}</small><span>${value(m, j, item)}</span><small>${item[1] != null ? "采样距该帧 " + item[1] + " 秒" : "无可用数值"}</small></div>`).join("") : "<p>这个通道的四帧数值、时间与质量标记均已遮住。</p>"}</div>`
    })
    .join("")}</div>`
}
export function ago(t) {
  return t === 0 ? "当前" : `前${Math.floor(-t / 60)}${t % 60 ? "分30秒" : "分钟"}`
}
export function sourceInfo(m, s, f, i) {
  const { target, rows } = branches(m, s, f)
  if (i == null)
    return [
      node(m, target),
      `<p>接收端将${target.map((j) => roleNames[m.roles[j]]).join("、")}编码为同一节点。自身信息由独立路径保留。</p>${channelHistory(m, f, target)}`,
    ]
  const r = rows.find((x) => x.index === i)
  const label = `${r.name} → ${node(m, target)}`
  const adjust = r.match
    ? s.cut === r.match
      ? `<button data-r-cut="base" class="primary">恢复完整图</button>`
      : `<button data-r-cut="${r.match}" class="primary">遮挡这条边</button>`
    : ""
  return [
    label,
    `<p>${r.title} · ${r.slots.map((j) => roleNames[m.roles[j]]).join("、")}。列出完整图的权重${f.graph_after ? "及当前遮挡后的权重" : ""}。</p>
 <div class="rrSheetList">${Object.entries(stages)
   .map(
     ([k, label]) =>
       `<div><span>${label}</span><b>${pct(r.beforeWeights[k], 3)}</b><span>${!r.afterWeights ? "" : r.removed ? "已断开" : `→ ${pct(r.afterWeights[k], 3)}`}</span></div>`,
   )
   .join("")}</div>
 ${adjust}${channelHistory(m, f, r.slots)}`,
  ]
}
