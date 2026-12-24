// A session is shared only by tabs which can read the same local storage.
// Switching sessions must retire the old page even when both revisions are 0.
const box = "omnispace:lab:v1"
let localKey = null
let acquiring = null
let shared = true
let retire

function readKey() {
  if (shared) {
    try {
      return localStorage.getItem(box)
    } catch {
      shared = false
    }
  }
  return localKey
}

function writeKey(key) {
  localKey = key
  if (shared) {
    try {
      if (key) localStorage.setItem(box, key)
      else localStorage.removeItem(box)
    } catch {
      shared = false
    }
  }
}

// Only the first explicit page load or re-entry may allocate a session.
// Delayed reads, timers and actions must never open or borrow a new one.
async function acquire() {
  const existing = readKey()
  if (existing) {
    localKey = existing
    return
  }
  const res = await fetch("/api/new", {
    method: "POST",
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  })
  const { session, error } = await res.json()
  if (!res.ok || !/^[\w-]{43}$/.test(session)) throw Error(error || "暂时无法创建演示会话")
  // A sibling may have opened the app at the same time without Web Locks.
  const winner = readKey()
  if (winner) localKey = winner
  else writeKey(session)
}

export async function enterSession() {
  if (localKey) return check(localKey)
  if (!acquiring) {
    const begin = navigator.locks?.request ? navigator.locks.request(box, acquire) : acquire()
    acquiring = begin.finally(() => {
      acquiring = null
    })
  }
  await acquiring
  check(localKey)
}

function endSession() {
  localKey = null
  retire?.()
}

function checkStorage() {
  if (localKey && readKey() !== localKey) endSession()
}

export function onSessionEnd(handler) {
  retire = handler
  window.addEventListener("storage", (event) => {
    if (event.key === box || event.key === null) checkStorage()
  })
  window.addEventListener("pageshow", checkStorage)
  window.addEventListener("focus", checkStorage)
  document.addEventListener("visibilitychange", checkStorage)
}

function ended() {
  return Object.assign(Error("本页的模拟会话已结束"), { sessionEnded: true, status: 410 })
}

function check(key) {
  checkStorage()
  if (!key || key !== localKey) throw ended()
}

export async function request(path, data) {
  const key = localKey
  check(key)
  let res, obj
  try {
    res = await fetch("/api/" + path, {
      method: data ? "POST" : "GET",
      cache: "no-store",
      headers: { "Content-Type": "application/json", "X-Omni-Session": key },
      body: data ? JSON.stringify(data) : undefined,
    })
    check(key)
    obj = await res.json()
  } finally {
    // Storage events can be delayed, including while the body is being read.
    check(key)
  }
  if (res.status === 410) {
    writeKey(null)
    endSession()
    throw ended()
  }
  if (!res.ok) throw Object.assign(Error(obj.error || "本地服务不可用"), { status: res.status })
  if (path === "action" && data?.action === "wipe" && obj.removed) writeKey(null)
  return obj
}
