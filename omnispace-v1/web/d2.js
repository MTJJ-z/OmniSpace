import { $, close, esc, icon, request, sheet } from "./common.js"
import { method, groups, end, gates, modes, names } from "./d2Labels.js"
import { play, evidence, conditions, signals } from "./d2Play.js"
import { results, reportHelp } from "./d2Results.js"

const valid = (x, table) => Object.hasOwn(table, x)
const tokens = { ...gates, quiet: "", remind: "" }
delete tokens.open
function current(report) {
  const [, , type, item, x, m, a, g, t, b, r, h] = location.hash.split("/")
  const initial = {
    view: "play",
    item: 1,
    minute: -1,
    prior: [],
    gate: "open",
    choice: null,
    compare: false,
    hint: false,
    arm: report.selection.winner,
    peer: "agent",
    group: "test_new",
    hours: 72,
    measure: "effect",
  }
  if (type === "results" || type === "feedback") {
    const hours = ["0", "12", "36", "72"].includes(g) ? +g : 72
    return {
      ...initial,
      view: type,
      group: valid(item, groups) ? item : "test_new",
      arm: valid(x, names) ? x : initial.arm,
      peer: valid(m, names) ? m : "agent",
      measure: ["naive", "effect", "truth", "outage"].includes(a) ? a : "effect",
      hours,
    }
  }
  if (type !== "play") return initial
  const candidate = /^\d{1,3}$/.test(item) && +item > 0 && +item <= report.examples ? +item : 1
  const prior = x === "-" || !x ? [] : x.split(",")
  const choice = a === "-" || !a ? null : a
  const gate = g || "open"
  const minute = m == null ? -1 : /^(?:-5|-1|0|[1-9]\d{0,3})$/.test(m) ? +m : NaN
  const compare = r === "1"
  const base = { ...initial, item: candidate }
  if (
    candidate !== +item ||
    prior.length > 3 ||
    !prior.every((key) => valid(key, tokens)) ||
    !valid(gate, gates) ||
    ![null, "quiet", "remind"].includes(choice) ||
    ![undefined, "0", "1"].includes(r) ||
    !Number.isInteger(minute) ||
    !(minute === -5 || (minute >= -1 && minute <= end)) ||
    (choice === null) !== minute < 0 ||
    (compare && minute !== end) ||
    [...prior, choice].filter((k) => k === "remind").length > 1 ||
    (gate !== "open" &&
      (choice === "remind" ||
        (minute >= 0 &&
          (minute !== end ||
            prior.length !== 3 ||
            !compare ||
            ["known_member", "trial_consent", "same_binding"].includes(gate)))))
  )
    return base
  return {
    ...base,
    prior,
    minute,
    choice,
    gate,
    arm: valid(t, names) ? t : base.arm,
    peer: valid(b, names) ? b : "agent",
    compare,
    hint: h === "1",
  }
}

function remember(c) {
  const url =
    c.view === "play"
      ? [
          c.view,
          c.item,
          c.prior.join(",") || "-",
          c.minute,
          c.choice || "-",
          c.gate,
          c.arm,
          c.peer,
          +c.compare,
          +c.hint,
        ]
      : [c.view, c.group, c.arm, c.peer, c.measure, c.hours]
  history.replaceState(null, "", "#study/d2/" + url.join("/"))
}

function inspect(title, content) {
  sheet(title, '<div class="trialSheet">' + content + "</div>")
}
function retire() {
  const node = $("#sheet .trialSheet")
  if (!node) return
  if ($("#sheet").open) close()
  node.remove()
}
function header(c) {
  return `<div class="title"><div><h1>21:05 要提醒吗？</h1><p>四次机会，至多选一次 · 合成回放，不发送提醒</p></div>
  <div class="studyActions"><a class="coreLink" href="#study">${icon("left", 15)}模型实测</a>
  <button class="outline" data-trial="method" aria-label="实验方法">${icon("info", 16)}实验方法</button></div></div>
  <div class="trialNav"><div class="trialTabs" role="group" aria-label="试验视图">${Object.entries(modes)
    .map(([k, name]) => `<button data-trial-view="${k}" aria-pressed="${c.view === k}">${name}</button>`)
    .join("")}</div>
  <span>${icon("shield", 16)} ${c.view === "play" ? "本次选择不写入家庭记忆" : "每组 6,400 户 · 五个种子"}</span></div>`
}

export async function mountTrial(root) {
  if (!root.isConnected) return {}
  root.classList.add("trialRoot")
  let report,
    state,
    wanted,
    frame,
    seq = 0,
    disposed = false
  const cached = new Map()
  const alive = (n) => !disposed && root.isConnected && seq === n
  function draw(focus) {
    const active = document.activeElement
    const id = root.contains(active) ? active.id : ""
    const k = active?.dataset?.trialView
    const controls = ["minute", "inc", "trial"].find(
      (key) => root.contains(active) && active.hasAttribute("data-" + key),
    )
    const target = controls && "[data-" + controls + '="' + active.dataset[controls] + '"]'
    root.innerHTML =
      header(state) + (state.view === "play" ? play(state, frame, report) : results(state, frame, report))
    remember(state)
    if (focus) {
      const anchor = $(focus, root)
      if (anchor) {
        anchor.focus({ preventScroll: true })
        const box = anchor.getBoundingClientRect()
        if (box.top < 0 || box.top > window.innerHeight * 0.66) anchor.scrollIntoView({ block: "start" })
      }
    } else if (id) document.getElementById(id)?.focus({ preventScroll: true })
    else if (k) $('[data-trial-view="' + k + '"]', root)?.focus({ preventScroll: true })
    else if (target) $(target, root)?.focus({ preventScroll: true })
  }
  async function show(c, focus = null) {
    const run = ++seq
    const previous = state
    const url = location.hash
    const same =
      previous &&
      previous.view === c.view &&
      (c.view !== "play" ||
        (previous.item === c.item &&
          previous.gate === c.gate &&
          previous.prior.join() === c.prior.join() &&
          previous.choice === c.choice))
    const rewind = same && c.view === "play" && (previous.minute > c.minute || (previous.compare && !c.compare))
    const clear = previous && (!same || rewind)
    wanted = c
    retire()
    if (clear) {
      // A slow response must not leave an old answer available to the evidence sheet.
      if (rewind && c.minute >= 0) {
        for (const el of root.querySelectorAll(
          ".trialPlayback .trialGrid,.trialPlayback .trialTop,.trialBottom,.trialPair,.trialTotal",
        ))
          el.replaceChildren()
      } else {
        for (const el of root.querySelectorAll(
          ".trialPrompt,.trialRounds,.trialPlayback,.trialTail,.trialPair,.trialTotal,.trialAdvice,.trialReports",
        ))
          el.remove()
      }
    }
    root.setAttribute("aria-busy", "true")
    try {
      let response
      if (c.view === "play") {
        const { item, minute, prior, gate, choice, compare, arm, peer } = c
        response = await request("d2/play", { item, minute, prior, gate, choice, compare, arm, peer })
        if (!alive(run) || url !== location.hash) return
        if (
          (minute !== -5 &&
            !["known_member", "trial_consent", "same_binding"].includes(gate) &&
            JSON.stringify(response.prior) !== JSON.stringify(prior)) ||
          response.simulated !== true ||
          response.commands !== 0 ||
          response.sent !== 0 ||
          (!compare && (response.pair || response.summary)) ||
          (response.record &&
            (minute < 0 ||
              gate !== "open" ||
              response.record.feedback?.hour * 60 > minute ||
              response.record.observed.through > minute)) ||
          response.item !== item ||
          response.slot !== prior.length ||
          response.minute !== minute ||
          (minute !== -5 && (response.choice !== choice || response.gate !== gate)) ||
          (response.advice && (response.advice[0].arm !== arm || response.advice[1].arm !== peer))
        )
          throw Error("回放记录已变化")
      } else {
        response = cached.get(c.group) || (await request("d2/" + c.group))
        if (!alive(run) || url !== location.hash) return
        cached.set(c.group, response)
      }
      state = c
      frame = response
      draw(focus)
    } catch (e) {
      if (!alive(run) || url !== location.hash) return
      state = null
      frame = null
      cached.delete(c.group)
      remember(c)
      root.innerHTML =
        header(c) +
        `<section class="card"><h2>这次切换未完成</h2>
        <p>${esc(e.message)}。没有沿用上个画面的记录。</p>
        <div class="trialActions"><button class="primary" data-trial="retry">重试</button><button data-trial="reset">重新开始</button></div></section>`
    } finally {
      if (alive(run)) root.setAttribute("aria-busy", "false")
    }
  }
  try {
    report = await request("d2")
    if (!root.isConnected) return {}
    await show(current(report))
  } catch (e) {
    root.innerHTML = `<div class="title"><h1>21:05 要提醒吗？</h1><a class="coreLink" href="#study">返回模型实测</a></div><p>${esc(e.message)}</p>`
    return { render() {} }
  }
  const update = (changes, anchor) => show({ ...wanted, ...changes }, anchor)
  const start = (changes = {}) =>
    update({ choice: null, compare: false, minute: -1, ...changes }, "#trialQuestion")
  const reset = (item) => start({ view: "play", item, prior: [], gate: "open", hint: false })
  function go(minute) {
    return update({ minute, compare: false })
  }

  function listener(el) {
    const d = el.dataset
    if (d.trialView) return update({ view: d.trialView }, '.trialTabs [data-trial-view="' + d.trialView + '"]')
    if (d.trial === "retry") return show(wanted)
    if (
      state !== wanted &&
      !["reset", "random"].includes(d.trial) &&
      d.inc == null &&
      d.minute == null &&
      d.trialMeasure == null &&
      d.trialChoose == null &&
      d.trialHour == null
    )
      return
    if (d.trialMeasure)
      return update({ measure: d.trialMeasure }, '[data-trial-measure="' + d.trialMeasure + '"]')
    if (d.trialChoose) return update({ arm: d.trialChoose }, '[data-trial-choose="' + d.trialChoose + '"]')
    if (d.trialHour != null) return update({ hours: +d.trialHour }, '[data-trial-hour="' + d.trialHour + '"]')
    if (d.round != null) {
      const i = +d.round
      if (i < state.prior.length) {
        const token = state.prior[i]
        return start({ prior: state.prior.slice(0, i), gate: valid(token, gates) ? token : "open" })
      }
    }
    if (d.minute != null) return go(+d.minute)
    if (d.inc) return go(Math.min(end, Math.max(0, wanted.minute + +d.inc)))
    if (d.pick && state === wanted)
      return update({ choice: d.pick, minute: 0, compare: false }, ".trialPlayback")
    switch (d.trial) {
      case "method":
        return inspect("合成试验方法", method(report))
      case "help":
        return inspect("怎样解读", reportHelp(state, frame))
      case "signals":
        return inspect("复查时可用的依据", signals(frame))
      case "evidence":
        return inspect("历史分支记录", evidence(frame))
      case "reset":
        return reset(wanted.item)
      case "random":
        return reset(((state.item + Math.floor(Math.random() * (report.examples - 1))) % report.examples) + 1)
      case "gate":
        return inspect("改变现场", conditions(state))
      case "restore":
        return start({ gate: "open" })
      case "opening":
        return start({ minute: -5 })
      case "undo":
        return start()
      case "advice":
        return update({ hint: !wanted.hint }, ".trialAdvice")
      case "finishBlocked":
        return update({ compare: true, minute: end, choice: "quiet" }, ".trialTotal")
      case "compare":
        return update({ compare: true, minute: end }, ".trialPair")
      case "hide":
        return update({ compare: false }, ".trialPlayback")
      case "advance": {
        if (state !== wanted || state.prior.length >= 3) return
        const token = state.gate === "open" ? state.choice : state.gate
        if (token) return start({ prior: [...state.prior, token], gate: "open" })
      }
    }
  }
  function change(el) {
    switch (el.id) {
      case "trialItem":
        return reset(+el.value)
      case "trialArm":
        return update({ arm: el.value })
      case "trialPeer":
        return update({ peer: el.value })
      case "trialMinute":
        return go(+el.value)
      case "trialGroup":
        return update({ group: el.value })
    }
  }
  function submit(form) {
    if (form.id !== "trialConditions") return
    const gate = $("#trialGate", form).value
    close()
    return start({ gate })
  }
  return {
    listener,
    change,
    submit,
    render() {},
    dispose() {
      retire()
      disposed = true
      seq++
    },
  }
}
