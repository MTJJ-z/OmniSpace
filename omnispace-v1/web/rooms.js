import { $, close, esc, icon, request, sheet } from "./common.js"
import { pages, split, horizons, tabs, loads, cuts, title, number } from "./roomWords.js"
import { play } from "./roomPlay.js"
import { sourceInfo, weights, channelHistory } from "./roomFlow.js"
import {
  results,
  masks,
  metrics,
  maskGroups,
  subgroups,
  details,
  agreement,
  modelReport,
} from "./roomResults.js"

function initial(m) {
  const [, , page, i, b, c, d, e, f, g, h] = location.hash.split("/")
  const pick = (x, vals, v) => ((Array.isArray(vals) ? vals : Object.keys(vals)).includes(x) ? x : v)
  const scene = pick(b, m.cases, "main")
  const task = pick(c, horizons, "on10s")
  const validIndex = /^[1-9]\d?$/.test(i) && +i <= m.rows ? +i : 1
  return {
    page: pick(page, pages, "play"),
    item: validIndex,
    scene,
    task,
    arm: pick(d, m.graphs, m.graph),
    cut: pick(e, cuts, "meter"),
    edit: pick(f, m.mods, "full"),
    layer: pick(g, ["0", "1", "2"], "2"),
    zone: pick(h, ["0", "1", "2"], "0"),
    part: pick(i, split, "test_new"),
    load: pick(b, loads, "main"),
    focus: pick(c, m.arms, m.selected),
    metric: pick(d, metrics, "macro"),
    subgroup: pick(e, subgroups, "all"),
    target: pick(f, horizons, "on10s"),
    slice: pick(b, maskGroups, "all"),
    probe: pick(c, m.cuts, "meter"),
    audit: pick(d, [m.selected, m.graph, "trees"], m.selected),
    check: false,
  }
}
function sync(s) {
  const path =
    s.page === "play"
      ? [s.item, s.scene, s.task, s.arm, s.cut, s.edit, s.layer, s.zone]
      : s.page === "results"
        ? [s.part, s.load, s.focus, s.metric, s.subgroup, s.target]
        : [s.part, s.slice, s.probe, s.audit]
  history.replaceState(null, "", ["#study", "rooms", s.page, ...path].join("/"))
}

function normalize(m, s) {
  const state = { ...s }
  if (s.task === "typical" && m.masked.includes(m.mods[s.edit]?.[0])) state.edit = "full"
  if (s.item < 1 || s.item > m.rows) state.item = Math.min(Math.max(s.item, 1), m.rows)
  if (s.edit !== "full") state.check = false
  return state
}

function endpoint(s) {
  if (s.page === "results") return ["rooms/results", s.part, s.load].join("/")
  if (s.page === "masks") return ["rooms/masks", s.part].join("/")
  return ["rooms", s.check ? "check" : "play", s.item, s.scene, s.task, s.arm, s.cut, s.edit].join("/")
}
function matches(s, f) {
  if (s.page !== "play") return s.part === f.part && (s.page === "masks" || s.load === f.load)
  return (
    s.item === f.item &&
    f.case === s.scene &&
    f.task === s.task &&
    f.arm === s.arm &&
    f.cut === s.cut &&
    f.edit === s.edit &&
    s.check === Object.hasOwn(f, "observed")
  )
}

function how(m) {
  return `<h3>先看观测，再看推断</h3><p>这里只估计浴室 A 取暖开启的概率。默认保持安静，家人和设备定时仍可改变状态。没有设备命令，也不估计谁想关机。</p>
 <h3>两种时间问题</h3><p>典型状态用相似情境估计当前。两间浴室的取暖与功率会连同历史、年龄和状态标记一起遮住，再重新编码。其余四个时距可使用此刻已可见的取暖和功率。“两小时”指那个时点，可能中途关过又重开。</p>
 <h3>一个通道，还是一台设备</h3><p>Entity 把每种观测分开。Object 按已核实的设备关系合并部分通道。例如换气、取暖和干燥可能同属一台浴霸。两种图都保留相同的 23 路原始输入。</p>
 <h3>怎样看边权</h3><p>每个接收端根据连接类型分配权重。固定图按预设比例，学习权重图另有从训练数据学到的长期调整。动态门控还会根据当前上下文逐层变化。单边遮挡只阻断这个方向，两层都重新分配，信息仍可能经其他节点传来。成组遮挡可能移除整组节点。</p>
 <h3>示例和评估分开</h3><p>示例按可见读数选取，固定使用第一个训练种子 ${m.first_seed} 的参数。示例种子 ${m.gallery_seed} 独立于训练和测试。演示里的变化不能代表普遍效果，也不能授权自动化。</p>
 <button class="outline" data-r-act="method">查看正式实验方法</button>`
}
function method(m, p) {
  return `<h3>5 个任务，同一批观测</h3><p>每户在不同季节各有一段连续的夜晚。相同输入、标签、日期、家庭及预算下配对比较。训练期、校准期、验证期、最终期依次隔开。新户评估使用首次出现的合成家庭，同户评估使用训练家庭中未参与验证的一组。</p>
 <p>五项概率平方误差等权，先按常规回路 65%、低功率与共线回路 35% 加权，再对两种家庭划分与随机种子等权。间歇供电只在最终评估中出现，不参与选模。未知不作为关。同一家庭的多晚保留在一起重采样 2,000 次，区间未作多重比较校正。</p>
 <h3>现场演示的数值核对</h3><p>${m.rows} 个独立片段 × ${m.cases.length} 种条件。训练端与本地服务逐项比对 ${number(p.probabilities)} 个概率和 ${number(p.cells)} 个关系矩阵位置（含断开位置）。最大绝对偏差分别为 ${p.max_abs.toExponential(2)}、${p.weight_max_abs.toExponential(2)}。</p>
 <p>结果页的推断耗时为训练框架处理一个已编码样本的中位数。示例直接读取本地参数并用 Python 标准库重算。它们的耗时不可混用。</p>
 <h3>结果文件 SHA256</h3><code class="rrHash">${esc(m.scores)}</code><p>全部为合成数据。没有读取家庭记录、改变空间事实或下发任何控制。</p>`
}

export async function mountRooms(root) {
  root.classList.add("rrRoot")
  let m
  try {
    m = await request("rooms")
  } catch (e) {
    root.innerHTML = `<div class="title"><h1>两间浴室</h1><a href="#study">返回模型实测</a></div><p>${esc(e.message)}</p>`
    return { render() {} }
  }
  if (!root.isConnected) return {}
  let wanted = normalize(m, initial(m)),
    state,
    frame,
    seq = 0,
    disposed = false
  const live = (id) => seq === id && !disposed && root.isConnected
  function draw() {
    const active = document.activeElement
    const focus = root.contains(active) ? active : null
    const label =
      state.page === "play" ? "独立片段 · 单种子演示" : "留出评估 · " + frame.seeds.length + " 个种子"
    const board = { play, results, masks }[state.page](m, state, frame)
    root.innerHTML = `<div class="title"><div><h1>两间浴室，哪些信号有用？</h1>
    <p>取暖状态预测 · ${m.pilot ? "试跑 · " : ""}合成数据 · 不发令</p></div>
    <div class="studyActions"><a class="coreLink" href="#study">${icon("left", 15)}模型实测</a>
    <button class="outline" data-r-act="method">${icon("info", 16)}实验方法</button></div></div>
    <div class="rrNav">${tabs("page", pages, state.page, "查看两间浴室实验")}<small>${label}</small></div>${board}`
    const key = focus?.getAttributeNames().find((k) => k.startsWith("data-r-"))
    const el = focus?.id
      ? $("#" + CSS.escape(focus.id), root)
      : key
        ? $(`[${key}="${CSS.escape(focus.getAttribute(key))}"]`, root)
        : null
    el?.focus({ preventScroll: true })
  }
  async function show(next) {
    const s = normalize(m, next)
    const id = ++seq
    wanted = s
    root.setAttribute("aria-busy", "true")
    try {
      const f = state && endpoint(s) === endpoint(state) ? frame : await request(endpoint(s))
      if (!live(id)) return
      if (!matches(s, f)) throw Error("收到的实验记录与选择不符")
      state = s
      frame = f
      draw()
      sync(s)
      return true
    } catch (e) {
      if (!live(id)) return
      state = null
      frame = null
      sync(s)
      root.innerHTML = `<div class="title"><h1>无法核对这个片段</h1><a href="#study" class="coreLink">返回模型实测</a></div>
       <p>${esc(e.message)}。未保留上一片段的读数、预测或核验结果。</p>
       <button class="primary" data-r-act="retry">重试当前选择</button>`
    } finally {
      if (live(id)) root.setAttribute("aria-busy", "false")
    }
  }
  function update(patch) {
    return show({ ...wanted, check: false, ...patch })
  }
  async function reveal(patch, selector) {
    if (!(await update(patch))) return
    const region = $(selector, root)
    if (
      !region ||
      !root.isConnected ||
      (region.getBoundingClientRect().top >= 0 && region.getBoundingClientRect().top < innerHeight * 0.5)
    )
      return
    region.tabIndex = -1
    region.focus({ preventScroll: true })
    region.scrollIntoView({ block: "start" })
  }
  function change(el) {
    const field = {
      rrItem: "item",
      rrScene: "scene",
      rrChange: "edit",
      rrModel: "arm",
      rrCut: "cut",
      rrLoad: "load",
      rrSub: "subgroup",
      rrMetric: "metric",
      rrFocus: "focus",
      rrTarget: "target",
      rrSlice: "slice",
      rrProbe: "probe",
      rrAudit: "audit",
    }[el.id]
    if (!field) return
    if (field === "item") return update({ item: +el.value, edit: "full" })
    return update({ [field]: el.value })
  }
  async function listener(el) {
    const d = el.dataset
    if (d.rAct === "retry") return show(wanted)
    if (d.rPage) return update({ page: d.rPage })
    if (d.rStep) return update({ item: wanted.item + Number(d.rStep), edit: "full" })
    if (d.rTask) return update({ task: d.rTask })
    if (d.rZone) return show({ ...wanted, zone: d.rZone })
    if (d.rLayer) return show({ ...wanted, layer: d.rLayer })
    if (d.rCut) {
      close()
      return reveal({ cut: d.rCut }, ".rrForecast")
    }
    if (d.rArm) {
      return reveal({ arm: d.rArm }, ".rrForecast")
    }
    if (d.rPart) return update({ part: d.rPart })
    if (d.rMetric) return update({ metric: d.rMetric })
    if (d.rFocus) return reveal({ focus: d.rFocus }, ".rrRight")
    if (d.rProbe) return reveal({ probe: d.rProbe }, ".rrRight")
    if (d.rExample)
      return reveal(
        { page: "play", arm: m.graph, scene: "main", edit: "full", cut: wanted.probe },
        ".rrForecast",
      )
    if (d.rAct === "restore") return update({ edit: "full", scene: "main", cut: "base" })
    if (d.rAct === "undo") return update({ edit: "full" })
    if (d.rAct === "swap")
      return update({
        arm: wanted.arm.startsWith("object")
          ? wanted.arm.replace("object", "entity")
          : wanted.arm.replace("entity", "object"),
      })
    if (wanted !== state) return
    if (d.rNode != null) return sheet(...sourceInfo(m, state, frame, +d.rNode))
    if (d.rSignal != null) {
      const j = +d.rSignal
      return sheet(title(m, j), channelHistory(m, frame, [j]))
    }
    if (d.rTarget) return sheet(...sourceInfo(m, state, frame, null))
    if (d.rAll) return sheet("传入权重", weights(m, state, frame))
    switch (d.rAct) {
      case "check":
        return show({ ...state, check: true })
      case "hide":
        return update({})
      case "forecast":
        return sheet("从观测到概率", how(m))
      case "method": {
        const id = seq
        const parity = await request("rooms/parity")
        if (live(id)) sheet("怎样验证模型", method(m, parity))
        return
      }
      case "details":
        return sheet("指标和校准", details(m, state, frame))
      case "compare":
        return sheet("配对比较", agreement(m, state, frame))
      case "costs":
        return sheet("模型与计算量", modelReport(m, state, frame))
    }
  }
  try {
    await show(wanted)
  } catch (e) {
    root.innerHTML = `<div class="title"><a href="#study">返回模型实测</a></div><p>${esc(e.message)}</p><button data-global="reload">重试</button>`
  }
  return {
    listener,
    change,
    render() {},
    dispose() {
      disposed = true
      seq++
    },
  }
}
