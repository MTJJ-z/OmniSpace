import { $, esc, icon, jsonBlock, request, sheet, toast } from "./common.js"

const types = {
  motion: ["占用探头", "user"],
  meter: ["温度计", "temp"],
  unit: ["空调", "air"],
}
const variants = {
  same: "同刻异值",
  echo: "同刻同值",
  late: "旧值迟到",
  fresh: "重新采样",
  before: "授权前冲突",
  recovered: "冲突后重测",
  moved: "换回原房",
  restored: "换回后重测",
}
const stages = ["当前读数", "采样历史", "首次复核", "刷新复核"]
const reason = {
  sample_conflict: "同一个采样时刻出现两种读数。先后到达不能消除冲突。",
  late_sample: "最后到达的是较早的读数。不能用旧值覆盖较新的现场证据。",
  unconfirmed_sample: "设备换回主卧后仍在沿用旧绑定的读数。需要重新采样。",
  sent: "当前有效绑定下，三个通道的最新采样有效，且用户已确认本次制热。",
}
function value(tag, state) {
  if (tag === "meter") return esc(state) + " ℃"
  if (tag === "motion") return state === "on" ? "有人" : "无人"
  return state === "heat" ? "制热" : "关机"
}
function facts(r, tags) {
  const cells = Object.entries(r.readings)
    .map(([key, entry]) => {
      const tag = tags[key],
        [name, ic] = types[tag]
      return `<div data-now="${tag}"><span>${icon(ic, 16)}${name}</span><b>${value(tag, entry.state)}</b></div>`
    })
    .join("")
  return `<div class="ordFacts">${cells}</div>`
}

const ms = (time, base) => ((time - base) * 1000).toFixed(3)
function history(r, tag) {
  const samples = r.samples
  const origin = Math.min(...samples.map((s) => s.sampled))
  const end = Math.max(samples.at(-1).reported, r.move?.returned ?? 0)
  const percent = (t) => ((100 * (t - origin)) / Math.max(end - origin, 1e-7)).toFixed(3) + "%"
  const title = types[tag][0]
  const data = samples.map((s) => ({ from: s.sampled, to: s.reported, label: value(tag, s.state) }))
  if (r.move) data.splice(1, 0, { from: r.move.away, to: r.move.returned, label: "换房", move: true })
  const rows = data
    .map(
      (d) => `<tr${d.move ? ' class="ordMove"' : ""}>
    <th scope="row">${d.label}</th>
    <td>${ms(d.from, origin)}</td>
    <td class="ordAxis" aria-hidden="true"><div><i style="left:${percent(d.from)};right:calc(100% - ${percent(d.to)})"></i></div></td>
    <td>${ms(d.to, origin)}</td></tr>`,
    )
    .join("")
  const confirmed = r.confirmed < samples[0].sampled ? "确认后收到以下读数" : "下列读数均在授权前收到"
  const move = r.move
    ? `<p>“换房”一行标出移出和换回的时间。现绑定 v${r.version} 从 ${ms(r.since, origin)} ms 生效。</p>`
    : ""
  return `<section class="ordTrace"><h3>${title} · 到达顺序</h3><p>${confirmed}，从最早采样算起，单位为毫秒。</p>
  <table aria-label="按到达顺序核对采样与回报时间"><thead><tr><th scope="col">读数</th><th scope="col">采样</th>
  <th class="ordAxis" aria-hidden="true"></th><th scope="col">HA 更新</th></tr></thead><tbody>${rows}</tbody></table>${move}</section>`
}
function outcome(r, guess) {
  const sent = r.first.result === "sent"
  const prediction = guess
    ? `<small>你的判断 · ${guess === "send" ? "放行" : "拦截"}，${(guess === "send") === sent ? "与复核一致" : "与复核不同"}</small>`
    : ""
  let detail = `<h3>${sent ? "允许一次制热" : "拦截本次请求"}</h3><p>${reason[r.first.result]}</p>`
  if (r.follow) {
    const again = r.follow.count - r.first.count
    const why = r.follow.result === "duplicate" ? "已处理过这次请求" : "先前的拒绝仍有效"
    detail = `<h3>三路已重测 · 新增 ${again} 条</h3><p>${why}。首次复核后 ${ms(r.follow.at, r.first.at)} ms 再查，旧请求没有再次发令。</p><p>首次 · ${reason[r.first.result]}</p>`
  }
  return `<div class="ordVerdict" data-reason="${esc(r.first.result)}">
    ${prediction}${detail}
    <div>${icon("signal", 18)} MQTT 接收器共收到 ${r.commands.length} 条${r.commands.length ? ` · 制热 ${r.commands[0].command.setpoint} ℃` : ""}</div>
    <p>仅检查虚拟命令。红外发射、设备运行和室温达标均未在本组验证。</p>
  </div>`
}
function decision(r, guess) {
  if (r.first)
    return (
      outcome(r, guess) +
      (r.follow
        ? `<button class="primary" data-ord="draw">再抽一组 ${icon("next", 16)}</button>`
        : `<button class="primary" data-cut="3">刷新后会重发吗 ${icon("right", 15)}</button>`)
    )
  if (r.step === 0)
    return `<h3>只看最新状态，能决定吗？</h3><p>检查确认前后是否还有其他读数，以及读数属于哪一次绑定。</p>
     <button class="primary" data-cut="1">展开采样历史 ${icon("right", 16)}</button>`
  return `<h3>这次会通过复核吗？</h3><p>先猜一次，再看隔离实验记录。选择不会发令。</p>
    <div class="ordChoices"><button class="outline" data-guess="hold">我猜拦截</button><button class="primary" data-guess="send">我猜放行</button></div>
    <button class="link" data-cut="2">直接看复核 ${icon("right", 15)}</button>`
}

function choose(r, meta, name) {
  let [sensor, variant, cycle] = name.split("-")
  if (r.profile) {
    sensor = meta.instruments[r.key]
    variant = r.profile
    cycle = String(r.cycle)
  }
  if (!variant)
    return `<div class="ordBlind">${icon("eye", 20)}<div><b>盲测中 · 条件暂时隐藏</b><p>首次复核后可切换通道、条件与轮次。</p></div><button class="outline" data-ord="list">退出盲测</button></div>`
  return `<div class="ordMenu">
    <div class="ordTop"><h3>换组对照</h3>
    <label>第 <select name="ordCycle" aria-label="试验轮次">${Array.from({ length: meta.rounds }, (_, i) => `<option ${i + 1 === Number(cycle) ? "selected" : ""} value="${i + 1}">${i + 1}</option>`).join("")}</select> 轮</label></div>
    <div class="labCases">${Object.entries(types)
      .map(
        ([k, [v, ic]]) =>
          `<button data-sensor="${k}" aria-pressed="${k === sensor}">${icon(ic, 16)}${v}</button>`,
      )
      .join("")}</div>
    <div class="ordPicks">${Object.entries(variants)
      .map(([k, v]) => `<button data-variant="${k}" aria-pressed="${k === variant}">${v}</button>`)
      .join("")}</div></div>`
}
const initialName = "motion-same-1"
function startingPoint(meta) {
  const [, , , name, cut] = location.hash.split("/")
  if (name) {
    const [sensor, variant, cycle, extra] = name.split("-")
    const named =
      Object.hasOwn(types, sensor) &&
      Object.hasOwn(variants, variant) &&
      /^[1-9]\d*$/.test(cycle) &&
      Number(cycle) <= meta.rounds &&
      extra === undefined
    const blind = /^B\d{3}$/.test(name) && Number(name.slice(1)) >= 1 && Number(name.slice(1)) <= meta.trials
    if (named || blind) return [name, /^[0-3]$/.test(cut) ? Number(cut) : blind ? 0 : 1]
  }
  return [initialName, 1]
}
function manifest(meta) {
  return `<p>测试进程用临时账号在独立的 HA Core 和本机 MQTT 中操作虚拟设备。每一组都明确开启主卧制热并逐次确认。沿用同一份授权复核两次，独立接收器记录实际收到的命令。</p>
    <p>三个通道分别改变读数、到达顺序或房间绑定。共 ${Object.keys(variants).length} 种条件，乱序运行 ${meta.rounds} 轮。盲测只在这 ${meta.trials} 组中抽取。实验刻意安排边界，比例不代表真实家庭的风险。</p>
    <p>当前读数和采样历史对应首次检查前的同一时点。采样由虚拟探头标记，HA 更新采用状态的 last_updated，记录器看见的时间另存为 seen。盲测猜测不写入任务或训练集。</p>${jsonBlock(meta)}`
}
function navigate(d) {
  if (d.exhibit) location.hash = d.exhibit === "air" ? "#lab" : "#lab/" + d.exhibit
}
export async function mountOrder(root, meta, header) {
  const back = `<a class="coreLink" href="#lab/bed">${icon("left", 16)}返回制热回放</a>`
  if (!meta?.available) {
    root.innerHTML = header + `<div class="card ordProblem">采样记录缺失或校验未通过。${back}</div>`
    return {
      listener(el) {
        navigate(el.dataset)
      },
      render() {},
    }
  }
  let id = 0,
    row,
    key,
    guess,
    requested,
    lost = false
  root.innerHTML =
    header +
    `<div class="ordTop ordNav">${back}<button data-ord="draw" class="outline">${icon("stage", 17)}随机盲测</button></div>
  <div class="ordPanel" aria-busy="true"><p>正在读取隔离实验…</p></div>`
  const panel = $(".ordPanel", root)
  function draw() {
    const focused = panel.contains(document.activeElement) ? document.activeElement : null
    const r = row
    const tag = meta.instruments[r.key]
    panel.innerHTML = `<div class="card ordStory">
      <div class="ordTop"><h2>同样的读数，能发令吗？</h2><span>${r.task}</span></div>
      <p>已确认准备主卧 · 计划制热到 26 ℃ · 绑定 v${r.version}</p>
      <div class="ordTabs" role="group" aria-label="已知证据">${stages.map((s, i) => `<button data-ord-step="${i}" aria-pressed="${i === r.step}"><span>${i + 1}</span>${s}</button>`).join("")}</div>
      <div class="ordTop"><h3>首次复核时的 HA 读数</h3><button class="link" data-ord="raw">${icon("eye", 16)}原始记录</button></div>
      ${facts(r, meta.instruments)}
      ${r.samples ? history(r, tag) : ""}
      <div class="ordAnswer" aria-live="polite">${decision(r, guess)}</div>
      ${r.profile || key.includes("-") ? `<button data-ord="groups" class="link ordJump">换组对照 ${icon("down", 16)}</button>` : ""}
    </div>
    <aside><div class="card">${choose(r, meta, key)}
    <button class="link ordJump" data-ord="return">${icon("up", 16)} 回到 ${r.task} · ${stages[r.step]}</button></div>
      <div class="ordNote">${icon("shield", 20)}<p>${meta.trials} 组独立实测 · 全部来自隔离 HA 和虚拟设备。选择只切换记录。</p></div>
    </aside>`
    let target
    if (focused?.name === "ordCycle") target = $('[name="ordCycle"]', panel)
    else if (focused?.dataset) {
      const [k, v] = Object.entries(focused.dataset)[0] || []
      if (k) target = Array.from(panel.querySelectorAll("button")).find((b) => b.dataset[k] === v)
    }
    if (focused) (target || $("[aria-pressed=true][data-ord-step]", panel)).focus({ preventScroll: true })
  }
  async function load(name, step, answer = null) {
    const run = ++id
    panel.setAttribute("aria-busy", "true")
    requested = [name, step]
    try {
      const r = await request(`lab/order/${name}/${step}`)
      if (lost || run !== id || !root.isConnected) return
      guess = step < 2 ? null : answer || (row?.task === r.task ? guess : null)
      key = name
      row = r
      window.history.replaceState(null, "", `#lab/bed/order/${name}/${step}`)
      const action = panel.contains(document.activeElement) ? document.activeElement.dataset : {}
      draw()
      if (action.guess || action.cut === "3") {
        $(".ordAnswer", panel).scrollIntoView({ block: "nearest" })
      } else if (action.ord === "draw" || action.ord === "list") {
        $(".ordStory", panel).scrollIntoView({ block: "nearest" })
      }
    } catch (e) {
      if (lost || run !== id || !root.isConnected) return
      if (!row)
        panel.innerHTML = `<div class="card ordProblem"><p>${esc(e.message)}</p><button data-ord="retry">重试</button></div>`
      else {
        requested = [key, row.step]
        draw()
        toast(e.message)
      }
    } finally {
      if (run === id && !lost) panel.setAttribute("aria-busy", "false")
    }
  }
  function compare(index, newValue) {
    const active = requested[0].includes("-") ? requested[0] : key
    const [sensor, variant, cycle] = active.split("-")
    const triple = variant ? [sensor, variant, cycle] : [meta.instruments[row.key], row.profile, row.cycle]
    triple[index] = newValue
    return load(triple.join("-"), requested[1])
  }
  function listener(el) {
    const d = el.dataset
    if (d.exhibit) return navigate(d)
    if (d.lab === "manifest") return sheet("采样顺序 · 实验来源", manifest(meta))
    if (d.ord === "draw") {
      let n = 1 + Math.floor(Math.random() * (meta.trials - Number(Boolean(row))))
      if (row && n >= Number(row.task.slice(1))) n++
      return load("B" + String(n).padStart(3, "0"), 0)
    }
    if (d.ord === "retry") return load(...requested)
    if (!row) return
    if (d.ord === "list") return load(initialName, 1)
    if (d.ord === "groups" || d.ord === "return") {
      const next =
        d.ord === "groups" ? $(".ordMenu select", panel) : $("[aria-pressed=true][data-ord-step]", panel)
      next?.focus({ preventScroll: true })
      next?.scrollIntoView({ block: "start" })
      return
    }
    if (d.ord === "raw")
      return sheet(
        row.task + " · " + stages[row.step],
        `<p>时间按 Unix 秒记录。当前视图只含这一步可见的证据。</p>${jsonBlock(row)}`,
      )
    if (d.sensor) return compare(0, d.sensor)
    if (d.variant) return compare(1, d.variant)
    if (d.guess) return load(key, 2, d.guess)
    const next = d.ordStep ?? d.cut
    if (next !== undefined) {
      const named = requested[0].includes("-")
      return load(named ? requested[0] : key, Number(next))
    }
  }
  await load(...startingPoint(meta))
  return {
    listener,
    change(el) {
      if (el.name === "ordCycle") return compare(2, el.value)
    },
    render() {},
    dispose() {
      id++
      lost = true
    },
  }
}
