import {
  $,
  $$,
  icon,
  esc,
  sheet,
  close,
  discardSheet,
  toast,
  dismissToast,
  download,
  request,
} from "./common.js"
import { enterSession, onSessionEnd } from "./session.js"
import { reviewFile, retirePreview } from "./reviewFile.js"
import { openObjects } from "./object-panel.js"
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
  saving = 0,
  seq = 0
$("#nav").innerHTML = Object.entries(pages)
  .map(([k, [name, ic]]) => `<a href="#${k}">${icon(ic, 19)}${name}</a>`)
  .join("")
$('[data-global="history"]').innerHTML = icon("history", 21)
$("#sheet").addEventListener("close", () => {
  const dlg = $("#sheet")
  if (!dlg.open) discardSheet()
})
function retireDialog() {
  const dialog = $("#sheet[open]")
  if (!dialog) return
  if ($(".fileReview", dialog)) return retirePreview(null)
  discardSheet()
  toast("其他页面已更新，原窗口已关闭。请核对最新记录。")
}
// No session key, identity or replay content goes on the local channel.
// The server revision remains authoritative in browsers without it.
let updates
let invalidations = 0
try {
  updates = new BroadcastChannel("omnispace:local-change")
  updates.onmessage = (event) => {
    if (event.data !== "changed") return
    invalidations++
    if (!app || !state) return
    if (screen === "replay" || screen === "bedroom" || $("#sheet[open]")) {
      retireDialog()
      if (!saving && !document.hidden) refresh().catch(display)
    }
  }
} catch {}
function redraw(s, external = false) {
  if (external && state && s.revision !== state.revision) {
    generation++
    if (!$("#sheet[open] [data-recheck]")) retireDialog()
  }
  retirePreview(s)
  state = s
  app.render(s)
  reschedule()
}
// A successful write may already have been superseded while its response
// was waiting. Test the server revision even without a broadcast channel.
// Check bedroom settings before opening a task. Keep the active task's
// cancel and takeover path free of an extra network round trip.
function checkCursor(page, snapshot) {
  return page === "replay" || (page === "bedroom" && !snapshot.task)
}
async function currentCursor(snapshot) {
  const mark = invalidations
  const latest = await request("revision")
  return mark === invalidations && snapshot.revision === latest.revision
}
async function readScreen(page) {
  for (let i = 0; i < 3; i++) {
    const s = await request(page)
    if (!checkCursor(page, s) || (await currentCursor(s))) return s
  }
  throw Error("场景正在其他页面连续更新，请稍后重新核对。")
}
async function refresh() {
  const run = ++seq
  const latest = await readScreen(screen)
  if (!saving && seq === run) redraw(latest, true)
}
function reschedule() {
  clearTimeout(timer)
  if (state.speed) timer = setTimeout(() => refresh().catch(display), state.speed >= 30 ? 600 : 1000)
}
function display(error) {
  if (error?.sessionEnded || $("#sessionEnded")) return
  const message = error?.message || "请稍后重试"
  if (!app) {
    main.innerHTML = `<h1>暂时无法打开场景</h1><p>${esc(message)}</p><button data-global="reload">重新连接</button>`
  } else toast(message)
}
function access(enabled) {
  for (const el of $$("header [data-global], footer [data-global]")) el.disabled = !enabled
}

onSessionEnd(() => {
  generation++
  seq++
  clearTimeout(timer)
  pending = Promise.resolve()
  saving = 0
  discardSheet()
  dismissToast()
  app?.dispose?.()
  app = null
  state = null
  access(false)
  main.innerHTML = `<section class="card" id="sessionEnded" aria-labelledby="endTitle">
    <span>${icon("shield", 26)}</span>
    <h1 id="endTitle">本页的模拟会话已结束</h1>
    <p>其他页面清除了记录，或会话已过期。旧记录已收起，重新进入后不会继续上次的操作。</p>
    <button class="primary" data-global="reload" aria-describedby="endTitle">重新进入 ${icon("right", 16)}</button></section>`
  $("#sessionEnded button").focus()
})

async function mount() {
  generation++
  const run = ++seq
  clearTimeout(timer)
  discardSheet()
  app?.dispose?.()
  app = null
  state = null
  const pageKey = location.hash.slice(1)
  const key = pageKey.startsWith("lab/")
    ? "lab"
    : pageKey === "study/rare" || /^study\/(asking|rooms|d2)(\/|$)/.test(pageKey)
      ? "study"
      : pageKey
  screen = Object.hasOwn(pages, key) ? key : "bedroom"
  const [name, , build] = pages[screen]
  $('footer [data-global="export"]').textContent = screen === "replay" ? "导出回放记录" : "导出卧室记录"
  document.title = name + " · OmniSpace"
  $$("#nav a").forEach((el) => {
    if (el.hash === "#" + screen) el.setAttribute("aria-current", "page")
    else el.removeAttribute("aria-current")
  })
  main.innerHTML = '<p class="loading">正在加载本地数据…</p>'
  access(false)
  await enterSession()
  if (run !== seq) return
  const initial = await readScreen(screen)
  if (run !== seq) return
  state = initial
  const host = document.createElement("div")
  main.replaceChildren(host)
  const opened = invalidations
  const current = await build(host, initial, send)
  if (run !== seq) {
    current.dispose?.()
    return
  }
  app = current
  access(true)
  if (checkCursor(screen, initial) && opened !== invalidations) await refresh()
  else reschedule()
  window.scrollTo({ top: 0 })
}
// Serialize local edits. A second change while the first is in flight must not
// be lost or applied to a different page after a conflict.
let pending = Promise.resolve(),
  generation = 0
function send(action, payload = {}, revision = null) {
  const token = generation
  // A personal decision belongs to the scene at the click, even if an
  // earlier identity switch has not finished. Bedroom takeover remains
  // queued against the original task id so it can follow a pending confirmation.
  const expected = screen === "replay" && action !== "seek" ? state?.revision : revision
  const result = pending.then(() => {
    if (token !== generation) return false
    if (expected !== null && expected !== state?.revision) {
      toast("场景或成员已改变，本次操作没有提交。")
      return false
    }
    return writeAction(action, payload)
  })
  pending = result.catch(display)
  return result
}
async function writeAction(action, payload) {
  if (!state) return false
  const run = ++seq
  saving = run
  clearTimeout(timer)
  try {
    const toReplay = screen === "study" && action === "options"
    const changed = await request("action", {
      screen: toReplay ? "replay" : screen,
      revision: state.revision,
      action,
      payload,
    })
    updates?.postMessage("changed")
    // Deletion applies to the entire session, including a page opened while
    // it was pending. Only a response from the active session reaches here.
    if (action === "wipe") {
      close()
      await mount()
      toast("本浏览器的本地模拟记录已清除")
      return true
    }
    if (run !== seq) return false
    if (toReplay) {
      close()
      location.hash = "#replay"
      return true
    }
    if (checkCursor(screen, changed)) {
      const fresh = await currentCursor(changed)
      if (run !== seq) return false
      if (!fresh) {
        generation++
        retireDialog()
        const newest = await readScreen(screen)
        if (run === seq) {
          redraw(newest, true)
          toast("其他页面更新了场景，已切到最新记录。")
        }
        return false
      }
    }
    redraw(changed)
    return true
  } catch (error) {
    if (error?.sessionEnded) return false
    generation++
    display(error)
    if (run === seq) {
      const current = await readScreen(screen)
      if (run === seq) redraw(current, true)
    }
    return false
  } finally {
    if (saving === run) saving = 0
  }
}

const objects = (id) => openObjects(screen, id, pending)

async function history(id) {
  sheet("卧室任务记录", `<p data-opening-history role="status">正在读取任务…</p>`)
  const placeholder = $("#sheet [data-opening-history]")
  const activeRequest = () => placeholder.isConnected && $("#sheet").open
  let record
  try {
    record = await request("record")
  } catch (e) {
    if (activeRequest())
      sheet("卧室任务记录", `<p>${esc(e.message)}</p><button data-global="history">重试</button>`)
    return
  }
  if (!activeRequest()) return
  const r = record.state.bedroom
  const tasks = [r.task, ...r.history].filter(Boolean)
  const active = tasks.find((t) => t.id === id) || tasks[0]
  const items = tasks
    .map((t) => `<button data-history="${t.id}" aria-pressed="${t.id === active.id}">${t.id}</button>`)
    .join("")
  sheet(
    "卧室任务记录",
    `<div class="miniNav">${items}</div>${timeline(active)}<p class="note">保留当前任务和此前最近 12 次任务。可导出记录在本地复核。</p><button data-global="bedroomExport">${icon("download", 17)}导出卧室记录</button>`,
  )
}
async function click(el) {
  if (!el || el.disabled) return
  const d = el.dataset
  if ($("#sessionEnded") && d.global !== "reload") return
  if (d.close !== undefined) return close()
  if (d.history) return history(d.history)
  if (d.roomId) return objects(d.roomId)
  switch (d.global) {
    case "objects":
      return objects()
    case "history":
      return history()
    case "saveReplay":
      return screen === "replay" && reviewFile(state, el)
    case "bedroomExport":
    case "export": {
      const requested = screen,
        instance = generation
      await pending
      if (!state || generation !== instance || screen !== requested) return
      if (screen === "replay" && d.global === "export") return reviewFile(state)
      const revision = state.revision
      const file = await request("export", { screen: "bedroom", revision })
      const latest = await request("revision")
      if (
        instance === generation &&
        latest.revision === revision &&
        file.revision === state?.revision &&
        file.state.bedroom &&
        Object.keys(file.state).length === 1
      )
        download(file, "卧室")
      else if (instance === generation) toast("记录有更新，请核对后重新下载。")
      return
    }
    case "boundary":
      return sheet(
        "数据与边界",
        `<h3>仅限隔离演示</h3><p>房间来自 ha-dev 的 Mercado 样例。卧室与七晚场景中的成员、探头、命令和回报均为模拟。模型实测仅使用合成家庭。隔离实验回放本机 Home Assistant Core 连接虚拟设备时的记录。不会向真实设备发令，也不会给家人发送提醒。</p><h3>本地记录</h3><p>当前浏览器使用独立的演示会话。本机数据库保留最近的任务与证据，停止操作 48 小时后自动清理。清除记录时，使用同一会话的其他页面会收起原有内容，需重新进入。服务重启将停止未结束任务，不重放旧命令。</p><p>卧室下载包含本次模拟和最近 12 次任务。七晚回放按当前成员、时刻与设备绑定单独导出。成员选择只用于演示，不具备身份认证功能。</p><p>仅用于研究与测试。未经实物验证，禁止用于无人值守或安全关键控制。</p><div class="row"><button data-global="export">${screen === "replay" ? "导出回放记录" : "导出卧室记录"}</button><button class="danger" data-global="erase">清除本地记录</button></div>`,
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
  Promise.resolve(app?.change?.(el)).catch(display)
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
