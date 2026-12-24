import { $, close, discardSheet, icon, request, sheet, esc } from "./common.js"
import { playBoard, pathLog, conditions, slots, steps } from "./askPlay.js"
import { results, heads, protocol, metrics, measures, tasks } from "./askResults.js"
import { groups, modes, names, gates, radio } from "./askLabels.js"

function initial(report) {
  const [, , mode, i, t, a, b, blocks, stop] = location.hash.split("/")
  const view = Object.hasOwn(modes, mode) ? mode : "play"
  const valid = (key, labels, other) => (Object.hasOwn(labels, key) ? key : other)
  const integer = (x, min, max, other) => (/^[0-9]{1,3}$/.test(x) && +x >= min && +x <= max ? +x : other)
  const limits = blocks?.split(",") || []
  return {
    view,
    item: view === "play" ? integer(i, 1, report.examples, 1) : 1,
    hour: view === "play" ? integer(t, 0, 264, 0) : 0,
    arm: valid(a, names, report.selection.winner),
    peer: valid(b, names, "first"),
    blocks:
      limits.length === 3 && limits.every((x) => Object.hasOwn(gates, x)) ? limits : ["open", "open", "open"],
    stop: integer(stop, 0, 264, null),
    group: valid(i, groups, "test_new"),
    focus: valid(t, report.groups[valid(i, groups, "test_new")].arms, report.selection.winner),
    metric: view === "results" ? valid(a, measures, "usable") : "usable",
    target: view === "heads" ? valid(a, tasks, "goal") : "goal",
  }
}

function replace(c) {
  const parts =
    c.view === "play"
      ? [c.view, c.item, c.hour, c.arm, c.peer, c.blocks.join(","), c.stop ?? "-"]
      : [c.view, c.group, c.focus, c.view === "results" ? c.metric : c.target]
  history.replaceState(null, "", "#study/asking/" + parts.join("/"))
}

export async function mountAsking(root) {
  root.classList.add("askRoot")
  let report
  try {
    report = await request("asking")
  } catch (e) {
    root.innerHTML = `<div class="title"><h1>问一次，选哪天？</h1><a class="coreLink" href="#study">返回模型实测</a></div><p>${esc(e.message)}</p>`
    return { render() {} }
  }
  if (!root.isConnected) return {}
  let state,
    frame,
    wanted = initial(report),
    seq = 0,
    disposed = false
  const head = `<div class="title"><div><h1>问一次，选哪天？</h1><p>浴室取暖偏好 · 合成数据 · 不发送询问或提醒</p></div>
   <div class="studyActions"><a href="#study" class="coreLink">${icon("left", 15)}模型实测</a>
   <button class="outline" data-ask="protocol">${icon("info", 16)}实验方法</button></div></div>`
  function draw() {
    const before = document.activeElement
    const focus = root.contains(before) ? before : null
    const view = state.view
    const body =
      view === "play"
        ? playBoard(state, frame, report.examples)
        : view === "results"
          ? results(state, report)
          : heads(state, report)
    root.innerHTML =
      head +
      `<div class="askNav">${radio("ask-view", modes, view)}
        <span>${view === "play" ? "演示片段 · 独立于评估" : "最终留出 · " + report.seeds.length + " 个独立种子"}</span></div>` +
      body
    const data = focus?.getAttributeNames().find((k) => k.startsWith("data-"))
    const target = focus?.id
      ? $("#" + CSS.escape(focus.id), root)
      : data
        ? $(`[${data}="${CSS.escape(focus.getAttribute(data))}"]`, root)
        : null
    target?.focus({ preventScroll: true })
  }
  function alive(id) {
    return !disposed && root.isConnected && seq === id
  }
  async function show(c) {
    const id = ++seq
    const address = location.hash
    if ($("#sheet .askLog, #sheet #askConditions")) discardSheet()
    wanted = c
    root.setAttribute("aria-busy", "true")
    try {
      let latest = null
      if (c.view === "play") {
        const { item, arm, peer, hour, blocks, stop } = c
        latest = await request("asking/play", { item, arm, peer, hour, blocks, stop })
        if (!alive(id) || location.hash !== address) return
        if (
          latest.mode !== "synthetic" ||
          JSON.stringify(latest.applied?.blocks) !==
            JSON.stringify(blocks.slice(0, slots.filter((t) => t <= hour).length)) ||
          latest.applied.stop !== (stop !== null && stop <= hour ? stop : null) ||
          latest.paths.length !== 2 ||
          latest.paths.some(
            (path) =>
              path.question?.response?.at > hour ||
              path.memory?.at > hour ||
              path.openings.some((slot) => slot.at > hour) ||
              (path.hidden && (path.question || path.memory)),
          ) ||
          latest.item !== item ||
          latest.hour !== hour ||
          latest.paths[0].arm !== arm ||
          latest.paths[1].arm !== peer
        )
          throw Error("回放时段或策略与请求不一致")
      }
      if (!alive(id) || location.hash !== address) return
      state = c
      frame = latest
      draw()
      replace(c)
    } catch (e) {
      if (!alive(id) || location.hash !== address) return
      frame = null
      state = null
      replace(c)
      root.innerHTML =
        head +
        `<section class="card studyCard">
          <h2>这次选择无法核对</h2><p class="note">${esc(e.message)}。旧的答复和预测已经收起。</p>
          <button class="primary" data-ask="retry">重试当前选择</button>
        </section>`
    } finally {
      if (alive(id)) root.setAttribute("aria-busy", "false")
    }
  }
  function update(changes) {
    return show({ ...wanted, ...changes })
  }
  function listener(el) {
    const d = el.dataset
    if (d.ask === "retry") return show(wanted)
    if (d.askView) return update({ view: d.askView })
    if (d.t !== undefined) return update({ hour: Number(d.t) })
    if (d.tick !== undefined) {
      const t = wanted.hour
      return update({
        hour:
          d.tick === "next"
            ? (steps.find((h) => h > t) ?? 264)
            : Math.max(0, Math.min(264, t + Number(d.tick))),
      })
    }
    if (wanted !== state && (d.askLog != null || d.ask === "conditions")) return
    if (d.askLog !== undefined)
      return sheet(names[frame.paths[+d.askLog].arm] + " · 分支依据", pathLog(frame, +d.askLog))
    if (d.askMetric) return update({ metric: d.askMetric })
    if (d.askFocus) return update({ focus: d.askFocus })
    if (d.askTarget) return update({ target: d.askTarget })
    switch (d.ask) {
      case "protocol":
        return sheet("只问一次的合成实验", protocol(report))
      case "metrics":
        return sheet("分组明细", metrics(state, report))
      case "conditions":
        return sheet("改变三次机会的现场", conditions(state))
      case "reset":
        return update({ hour: 0, stop: null, blocks: ["open", "open", "open"] })
      case "cancel":
        return show({ ...state, stop: state.hour })
    }
  }
  function change(el) {
    switch (el.id) {
      case "askItem":
        return update({ item: +el.value, hour: 0, blocks: ["open", "open", "open"], stop: null })
      case "askArm":
        return update({ arm: el.value })
      case "askPeer":
        return update({ peer: el.value })
      case "askSlider":
        return update({ hour: +el.value })
      case "askGroup":
        return update({
          group: el.value,
          focus: report.groups[el.value].arms[wanted.focus] ? wanted.focus : report.selection.winner,
        })
      case "askFocus":
        return update({ focus: el.value })
    }
  }
  async function submit(form) {
    if (form?.id !== "askConditions") return
    const blocks = [0, 1, 2].map((j) => $("#askGate" + j, form).value)
    close()
    await update({ blocks })
  }
  await show(wanted)
  return {
    listener,
    change,
    submit,
    render() {},
    dispose() {
      disposed = true
      seq++
    },
  }
}
