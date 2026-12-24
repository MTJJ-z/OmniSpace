import { $, esc, sheet, request, toast } from "./common.js"
import { features, manifest, sampleSheet, inspect, withdrawal } from "./signalReport.js"
import { board } from "./signalBoard.js"

export async function mountSignals(root, meta, header) {
  const navigate = (k) => (location.hash = k === "air" ? "#lab" : "#lab/" + k)
  const fail = (message) => {
    root.innerHTML = header + `<p>${esc(message)}</p><button data-global="reload">重新加载</button>`
    return {
      render() {},
      listener(el) {
        if (el.dataset.exhibit) navigate(el.dataset.exhibit)
      },
    }
  }
  if (!meta?.available) return fail("浴室信号记录缺失或校验失败。其他实验仍可查看。")
  const [, , position, perspective] = location.hash.split("/")
  const first = meta.sections.hands
  const initial =
    position === undefined
      ? first.start + first.size - 1
      : /^[0-9]{1,3}$/.test(position) && +position > 0 && +position <= meta.steps
        ? Number(position) - 1
        : 0
  let active = { index: initial, view: perspective === "room" ? "room" : "bench" }
  let sample,
    desired = active,
    sequence = 0,
    withdrawToken = 0,
    playing = false,
    disposed = false,
    timer
  root.innerHTML = header + '<div class="sigPage" aria-busy="true"></div>'
  const page = $(".sigPage", root)
  const alive = (id) => id === sequence && root.isConnected && !disposed
  const pause = () => {
    clearTimeout(timer)
    playing = false
  }
  function draw() {
    const focused = document.activeElement
    const tracked = page.contains(focused)
    const attr = tracked ? focused.getAttributeNames().find((k) => k.startsWith("data-sig")) : null
    page.innerHTML = board(meta, sample, playing)
    if (tracked) {
      const selector = focused.id
        ? "#" + CSS.escape(focused.id)
        : attr
          ? `[${attr}="${CSS.escape(focused.getAttribute(attr))}"]`
          : null
      if (selector) $(selector, page)?.focus({ preventScroll: true })
    }
  }
  async function load(view, index, auto = false) {
    clearTimeout(timer)
    if (!auto) playing = false
    const id = ++sequence
    desired = { index, view }
    page.setAttribute("aria-busy", "true")
    try {
      const result = await request(`lab/signals/${view}/${index}`)
      if (!alive(id)) return
      if (result.index !== index || result.view !== view || result.rows.length !== index + 1)
        throw Error("回放位置与实验记录不匹配")
      active = desired
      sample = result
      if (active.index === meta.steps - 1) pause()
      history.replaceState(null, "", `#lab/signals/${index + 1}/${view}`)
      draw()
      if (playing) timer = setTimeout(advance, 1350)
    } catch (e) {
      if (!alive(id)) return
      pause()
      if (!sample) throw e
      desired = active
      draw()
      toast(e.message)
    } finally {
      if (alive(id)) page.setAttribute("aria-busy", "false")
    }
  }
  function advance() {
    if (!playing || disposed) return
    if (document.hidden || $("#sheet").open) {
      settle()
      return
    }
    const next = (active.index + 1) % meta.steps
    return load(active.view, next, true)
  }
  function settle() {
    sequence++
    pause()
    desired = active
    page.setAttribute("aria-busy", "false")
    draw()
  }
  function go(step) {
    return load(desired.view, Math.max(0, Math.min(meta.steps - 1, step)))
  }
  async function listener(el) {
    const d = el.dataset
    if (d.exhibit) {
      if (d.exhibit !== "signals") navigate(d.exhibit)
      return
    }
    if (d.sigIndex !== undefined) return go(+d.sigIndex)
    if (d.sigStep !== undefined) return go(desired.index + Number(d.sigStep))
    if (d.sigMode) return load(d.sigMode, desired.index)
    if (d.sig === "play") {
      if (playing) return settle()
      settle()
      playing = true
      draw()
      return advance()
    }
    if (d.lab === "manifest" || d.sig || d.sigFact) {
      settle()
      if (d.lab === "manifest") return sheet("实验方法与来源", manifest(meta))
      if (d.sig === "proof") return sheet("核对本步证据", inspect(sample))
      if (d.sigFact) return sheet(features[d.sigFact][0] + " · 观测来源", sampleSheet(sample, d.sigFact))
      if (d.sig === "withdrawal") {
        const id = sequence,
          token = ++withdrawToken
        const current = () => alive(id) && token === withdrawToken && !$("#sheet").open
        try {
          const report = await request("lab/signals/withdrawal/0")
          if (current()) return sheet("撤权复验", withdrawal(report))
        } catch (e) {
          if (current()) toast(e.message)
        }
      }
    }
  }
  function change(el) {
    if (el.id === "sigRange") return go(Number(el.value) - 1)
    if (el.id === "sigGroup")
      return go(active.view === "room" ? Number(el.value) : meta.sections[el.value].start)
  }
  try {
    await load(active.view, active.index)
  } catch (e) {
    if (root.isConnected) return fail(e.message)
  }
  function interrupt() {
    if (document.hidden || $("#sheet").open) {
      withdrawToken++
      if (playing) settle()
    }
  }
  const modal = new MutationObserver(interrupt)
  modal.observe($("#sheet"), { attributes: true, attributeFilter: ["open"] })
  document.addEventListener("visibilitychange", interrupt)
  return {
    listener,
    change,
    render() {},
    dispose() {
      disposed = true
      sequence++
      pause()
      document.removeEventListener("visibilitychange", interrupt)
      modal.disconnect()
    },
  }
}
