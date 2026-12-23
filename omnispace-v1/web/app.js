import { $, $$, icon, esc, sheet, close, toast, download, request, jsonBlock } from "./common.js"
import { mount as bedroom, timeline } from "./bedroom.js"

import { mount as replay } from "./replay.js"
import { mount as study } from "./study.js"
import { mount as lab } from "./lab.js"
const pages = {
  bedroom: ["卧室准备", "bed", bedroom],
  replay: ["七晚回放", "moon", replay],
  study: ["模型实测", "report", study],
  lab: ["隔离实验", "lab", lab],
}
const main = $("#main")
let screen,
  app,
  state,
  timer,
  saving = false,
  seq = 0
$("#nav").innerHTML = Object.entries(pages)
  .map(([k, [name, ic]]) => `<a href="#${k}">${icon(ic, 19)}${name}</a>`)
  .join("")
$('[data-global="history"]').innerHTML = icon("history", 21)
function redraw(s) {
  state = s
  app.render(s)
  reschedule()
}
async function refresh() {
  const run = seq
  const latest = await request(screen)
  if (!saving && seq === run) redraw(latest)
}
function reschedule() {
  clearTimeout(timer)
  if (state.speed) timer = setTimeout(() => refresh().catch(display), state.speed >= 30 ? 600 : 1000)
}
function display(error) {
  const message = error?.message || "请稍后重试"
  if (!app) {
    main.innerHTML = `<h1>暂时无法打开场景</h1><p>${esc(message)}</p><button data-global="reload">重新连接</button>`
  } else toast(message)
}
async function mount() {
  generation++
  const run = ++seq
  clearTimeout(timer)
  close()
  app?.dispose?.()
  app = null
  state = null
  const pageKey = location.hash.slice(1)
  const key = pageKey.startsWith("lab/") ? "lab" : pageKey === "study/rare" ? "study" : pageKey
  screen = Object.hasOwn(pages, key) ? key : "bedroom"
  const [name, , build] = pages[screen]
  document.title = name + " · OmniSpace"
  $$("#nav a").forEach((el) => {
    if (el.hash === "#" + screen) el.setAttribute("aria-current", "page")
    else el.removeAttribute("aria-current")
  })
  main.innerHTML = '<p class="loading">正在加载本地数据…</p>'
  const initial = await request(screen)
  if (run !== seq) return
  state = initial
  const host = document.createElement("div")
  main.replaceChildren(host)
  const current = await build(host, initial, send)
  if (run !== seq) {
    current.dispose?.()
    return
  }
  app = current
  reschedule()
  window.scrollTo({ top: 0 })
}
// Serialize local edits. A second change while the first is in flight must not
// be lost or applied to a different page after a conflict.
let pending = Promise.resolve(),
  generation = 0
function send(action, payload = {}) {
  const token = generation
  const result = pending.then(() => token === generation && writeAction(action, payload))
  pending = result.catch(display)
  return result
}
async function writeAction(action, payload) {
  if (!state) return false
  const run = ++seq
  saving = true
  clearTimeout(timer)
  try {
    const toReplay = screen === "study" && action === "options"
    const changed = await request("action", {
      screen: toReplay ? "replay" : screen,
      revision: state.revision,
      action,
      payload,
    })
    if (run !== seq) return false
    if (toReplay) {
      close()
      location.hash = "#replay"
      return true
    }
    if (action === "wipe") {
      close()
      await mount()
      toast("本浏览器的本地模拟记录已清除")
      return true
    }
    redraw(changed)
    return true
  } catch (error) {
    generation++
    display(error)
    if (run === seq) {
      const current = await request(screen)
      if (run === seq) redraw(current)
    }
    return false
  } finally {
    saving = false
  }
}

async function objects(id = "room:master") {
  const graph = await request(screen === "replay" ? "watch-graph" : "graph")
  const node = (k) => graph.nodes.find((r) => r.id === k)
  const current = node(id)
  if (!current) return toast("本次视图中没有该对象")
  const btn = (n) =>
    `<button class="node" data-room-id="${esc(n.id)}">${esc(n.name)} ${icon("right", 14)}</button>`
  const links = graph.edges.filter((e) => e.source === id || e.target === id)
  const labels = { in: "位于", on: "放在", connected: "连通", adjacent: "相邻", measures: "观测" }
  const kinds = {
    home: "住宅",
    floor: "楼层",
    room: "房间",
    item: "家具",
    ha_device: "设备",
    window: "窗",
    door: "门",
    wall: "墙体",
  }
  const bindings = graph.bindings.filter((b) => b.node === id || b.target === id)
  sheet(
    "空间对象",
    `<label class="objectSearch">查找对象<select id="objects">${graph.nodes.map((n) => `<option value="${esc(n.id)}" ${n.id === id ? "selected" : ""}>${esc(kinds[n.kind] || n.kind)} · ${esc(n.name)}</option>`).join("")}</select></label>
 <h3>${esc(current.name)}</h3><code>${esc(id)}</code>
 <p class="note">${esc(kinds[current.kind] || current.kind)} · 拓扑 v${graph.version} · ${bindings.length ? "已绑定观测或能力" : "无观测绑定"}</p>
 <h3>空间关系</h3>
 <div class="objects">${links.map((e) => `<div class="row"><span>${e.source === id ? esc(labels[e.relation] || e.relation) : esc({ in: "包含", on: "承载", measures: "观测来自" }[e.relation] || labels[e.relation] || e.relation)}</span>${btn(node(e.source === id ? e.target : e.source))}</div>`).join("") || "暂无明确关系"}</div>
 ${bindings.length ? `<h3>能力与来源</h3>${jsonBlock(bindings)}` : ""}
 <h3>其他房间</h3><div class="gridBtns">${graph.nodes
   .filter((n) => n.kind === "room")
   .map(btn)
   .join("")}</div>`,
  )
}
async function history(id) {
  const record = await request("record")
  const r = record.state.bedroom
  const tasks = [r.task, ...r.history].filter(Boolean)
  const active = tasks.find((t) => t.id === id) || tasks[0]
  const items = tasks
    .map((t) => `<button data-history="${t.id}" aria-pressed="${t.id === active.id}">${t.id}</button>`)
    .join("")
  sheet(
    "卧室任务记录",
    `<div class="miniNav">${items}</div>${timeline(active)}<p class="note">保留当前任务和此前最近 12 次任务。可导出记录在本地复核。</p><button data-global="export">${icon("download", 17)}导出本地记录</button>`,
  )
}
async function click(el) {
  if (!el || el.disabled) return
  const d = el.dataset
  if (d.close !== undefined) return close()
  if (d.history) return history(d.history)
  if (d.roomId) return objects(d.roomId)
  switch (d.global) {
    case "objects":
      return objects()
    case "history":
      return history()
    case "export":
      return download()
    case "boundary":
      return sheet(
        "数据与边界",
        `<h3>仅限隔离演示</h3><p>房间来自 ha-dev 的 Mercado 样例。卧室与七晚场景中的成员、探头、命令和回报均为模拟。模型实测仅使用合成家庭。隔离实验回放本机 Home Assistant Core 连接虚拟设备时的记录。不会向真实设备发令，也不会给家人发送提醒。</p><h3>本地记录</h3><p>当前浏览器使用独立的演示会话。本机数据库保留最近的任务与证据，停止操作 48 小时后自动清理。服务重启将停止未结束任务，不重放旧命令。</p><p>仅用于研究与测试。未经实物验证，禁止用于无人值守或安全关键控制。</p><div class="row"><button data-global="export">导出记录</button><button class="danger" data-global="erase">清除本地记录</button></div>`,
      )
    case "erase":
      return sheet(
        "清除当前会话",
        '<p>停止正在运行的模拟，删除当前会话的任务与偏好。已导出的文件需要另行清理。</p><div class="row"><button data-close>返回</button><button data-global="clear" class="danger">确认清除</button></div>',
      )
    case "clear":
      return send("wipe")
    case "reload":
      return mount()
  }
  return app?.listener?.(el)
}
document.addEventListener("click", (ev) => {
  if (ev.target === $("#sheet") && ev.clientX < ev.target.getBoundingClientRect().left) return close()
  const el = ev.target.closest("button,[data-room-id]")
  if (el) click(el).catch(display)
})
document.addEventListener("change", (ev) => {
  const el = ev.target
  Promise.resolve(el.id === "objects" ? objects(el.value) : app?.change?.(el)).catch(display)
})
document.addEventListener("submit", (ev) => {
  ev.preventDefault()
  Promise.resolve(app?.submit?.(ev.target)).catch(display)
})
document.addEventListener("keydown", (ev) => {
  if (ev.target.matches(".planRoom") && [" ", "Enter"].includes(ev.key)) {
    ev.preventDefault()
    objects(ev.target.dataset.roomId).catch(display)
  }
})
window.addEventListener("hashchange", () => mount().catch(display))
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && app && !saving) refresh().catch(display)
})
mount().catch(display)
