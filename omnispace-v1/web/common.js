const paths = {
  home: "M3 10l9-7 9 7v10a1 1 0 0 1-1 1h-6v-7h-4v7H4a1 1 0 0 1-1-1z",
  bed: "M3 19V8m18 11v-6a2 2 0 0 0-2-2h-8v5M3 16h18M6.8 9a2 2 0 1 0 .01 4 2 2 0 0 0-.01-4",
  air: "M3 4h18a1 1 0 0 1 1 1v8H2V5a1 1 0 0 1 1-1zm3 9v-3h12v3M6 17q.5 2-2 3m8-3v4m6-4q-.5 2 2 3",
  droplet: "M12 2C9 7 5 10 5 14a7 7 0 0 0 14 0c0-4-4-7-7-12zM8.5 14a3.5 3.5 0 0 0 3 3.5",
  temp: "M9 14V5a3 3 0 0 1 6 0v9a4.7 4.7 0 1 1-6 0M12 9v8m6-12h2m-2 4h1",
  hum: "M12 2S5 11 5 15a7 7 0 0 0 14 0c0-4-7-13-7-13zM9 17l6-6m-6 1h.01M15 16h.01",
  user: "M5 21v-2a6 6 0 0 1 6-6h2a6 6 0 0 1 6 6v2M12 3a4 4 0 1 0 .01 8A4 4 0 0 0 12 3",
  shield: "M12 2 3.8 5.5v5.2q0 7.5 8.2 11 8.2-3.5 8.2-11V5.5zM8.5 12l2 2.3 4.8-5",
  history: "M3 5v5h5m-5 0a9 9 0 1 1 1.4 7M12 7v5l3 2",
  clock: "M12 3a9 9 0 1 0 .01 18A9 9 0 0 0 12 3M12 7v5l3 2",
  tune: "M4 7h6m4 0h6M4 17h10m4 0h2M10 4v6m5 4v6",
  info: "M12 3a9 9 0 1 0 .01 18A9 9 0 0 0 12 3M12 11v5m0-9v.4",
  graph: "M4 8 12 3l8 5v9l-8 5-8-5zM4 8l8 5 8-5m-8 5v9",
  lab: "M8 3h8m-6 0v6l-6 9q-1 3 2 3h12q3 0 2-3l-6-9V3M7 14h10",
  moon: "M20.5 14a9 9 0 0 1-11-11 9.2 9.2 0 1 0 11 11Z",
  tv: "M4 5h16q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V7q0-2 2-2M9 21h6",
  report: "M4 4h16v16H4ZM8 15v-3m4 3V8m4 7v-5",
  plus: "M12 5v14M5 12h14",
  minus: "M5 12h14",
  close: "M6 6l12 12M6 18 18 6",
  left: "M14 6l-6 6 6 6",
  right: "M10 6l6 6-6 6",
  up: "M6 14l6-6 6 6",
  down: "M6 10l6 6 6-6",
  next: "M4 12h16m-7-7 7 7-7 7",
  check: "M5 12l4 4L19 6",
  stage: "M3 12 12 7l9 5-9 5zm0 4 9 5 9-5M3 8l9-5 9 5",
  wave: "M2 12h5l3-7 4 14 3-7h5",
  stop: "M5 5h14v14H5z",
  send: "M3 10 21 3l-7 18-3-8zM11 13 21 3",
  signal: "M3 8q9-8 18 0M6 12q6-6 12 0M9 16q3-3 6 0M12 20h.01",
  play: "M7 4 20 12 7 20Z",
  pause: "M8 5v14M16 5v14",
  reset: "M4 5v6h6M4 11a8 8 0 1 1 2 7",
  pin: "M5 10a7 7 0 1 1 14 0q0 5-7 12-7-7-7-12M12 8a2 2 0 1 0 .01 4A2 2 0 0 0 12 8",
  flame: "M11 2q7 4 6 10l2-2q4 10-7 12Q1 20 5 10l2 2q5-4 4-10z",
  expand: "M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5",
  enter: "M12 4h7v16h-7M3 12h11m-5-5 5 5-5 5",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  eye: "M2 12q10-15 20 0-10 15-20 0ZM12 9a3 3 0 1 0 .01 6A3 3 0 0 0 12 9",
  bulb: "M8 15C0 7 10-1 16 5q5 4 0 10l-1 2H9ZM10 21h4",
}
export function icon(name, size = 20) {
  return `<svg width="${size}" height="${size}" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="${paths[name] || paths.info}"/></svg>`
}
export const $ = (s, root = document) => root.querySelector(s)
export const $$ = (s, root = document) => Array.from(root.querySelectorAll(s))
export const esc = (v) =>
  String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;")
export const time = (t, seconds = true) =>
  t != null ? new Date((t + 8 * 3600) * 1e3).toISOString().slice(11, seconds ? 19 : 16) : "—"
export function jsonBlock(o) {
  return `<pre>${esc(JSON.stringify(o, null, 2))}</pre>`
}
export const tool = (name, text, attr) =>
  `<button class="icon" ${attr} title="${esc(text)}" aria-label="${esc(text)}">${icon(name, 18)}</button>`
export function sheet(title, markup) {
  const dlg = $("#sheet")
  if (dlg.contains($("#toast"))) document.body.append($("#toast"))
  dlg.innerHTML = `<div class="sheetTop"><h2 id="sheet-title">${esc(title)}</h2>${tool("close", "关闭", "data-close")}</div><section class="sheetContent">${markup}</section>`
  if (!dlg.open) dlg.showModal()
  dlg.scrollTop = 0
  $(".sheetContent", dlg).scrollTop = 0
}
export const close = () => $("#sheet").close()
export function discardSheet() {
  const dlg = $("#sheet")
  if (dlg.open) dlg.close()
  if (dlg.contains($("#toast"))) document.body.append($("#toast"))
  dlg.replaceChildren()
}
let messageTimer
export function dismissToast() {
  clearTimeout(messageTimer)
  $("#toast").hidden = true
  $("#toast").textContent = ""
}
export function toast(text) {
  const el = $("#toast")
  const host = $("#sheet").open ? $("#sheet") : document.body
  if (el.parentNode !== host) host.append(el)
  el.textContent = text
  el.hidden = false
  clearTimeout(messageTimer)
  messageTimer = setTimeout(dismissToast, 3400)
}
let localKey
const box = "omnispace:lab:v1"
try {
  localKey = localStorage.getItem(box)
} catch {}
export async function request(path, data, renew = true) {
  if (!localKey && !data && renew) {
    const { session } = await request("new", {})
    localKey = session
    try {
      localStorage.setItem(box, session)
    } catch {}
  }
  const res = await fetch("/api/" + path, {
    method: data ? "POST" : "GET",
    cache: "no-store",
    headers: { "Content-Type": "application/json", ...(localKey ? { "X-Omni-Session": localKey } : {}) },
    body: data ? JSON.stringify(data) : undefined,
  })
  if (res.status === 410 && renew && !data) {
    const { session } = await request("new", {})
    localKey = session
    try {
      localStorage.setItem(box, session)
    } catch {}
    return request(path, null, false)
  }
  const obj = await res.json()
  if (!res.ok) throw Object.assign(Error(obj.error || "本地服务不可用"), { status: res.status })
  if (path === "action" && obj.removed) {
    localKey = null
    try {
      localStorage.removeItem(box)
    } catch {}
  }
  return obj
}
export function download(obj, name) {
  const a = document.createElement("a")
  a.href = URL.createObjectURL(new Blob([JSON.stringify(obj, null, 2)], { type: "application/json" }))
  a.download = "OmniSpace-" + name + "-" + new Date().toISOString().slice(0, 10) + ".json"
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 2000)
}
