import { $, esc, icon, jsonBlock, request, sheet, toast } from "./common.js"
import { fieldsView, masks } from "./typeFields.js"
import { streamView, guardView, maxCuts } from "./typeEvidence.js"

const tabs = { fields: "字段对照", stream: "订阅变化", checks: "制热复核" }
function address() {
  const [, , view, a, b] = location.hash.split("/")
  if (view === "stream") return { view, slot: /^[1-9]$/.test(a) && Number(a) <= maxCuts ? Number(a) : 1 }
  if (view === "checks") return { view, slot: /^[1-9]\d?$/.test(a) ? Number(a) : 2 }
  return {
    view: "fields",
    mask: Object.hasOwn(masks, a) ? a : "full",
    slot: /^[1-9]\d?$/.test(b) ? Number(b) : 5,
  }
}

function source(d) {
  const { inventory, checks, stream, ...meta } = d
  return `<p>HA Core 的同一台临时实例连接本机 MQTT。只读账号按白名单订阅虚拟实体，字段对照只保留类型、单位和数值是否存在。注册身份由实验端另行核对。</p>
 <p>订阅变化只展示所选时点及以前的记录。制热复核由独立实验账号发起，包含刻意构造的异常。完整批次用于回顾，不能据此估计真实家庭的识别率。</p>
 <p>切换字段不会修改 HA、事实记录、授权或模型。实体名只是查找用的地址。</p>${jsonBlock(meta)}`
}

export async function mountTypes(root, header) {
  root.innerHTML =
    header +
    `<div class="tyTools"><div class="labCases">${Object.entries(tabs)
      .map(([k, v]) => `<button data-types="${k}">${v}</button>`)
      .join("")}</div><button class="link" data-type-raw>${icon("eye", 17)}核对记录</button></div>
 <div class="tyPanel" aria-busy="true"><p>正在读取隔离记录…</p></div>`
  const panel = $(".tyPanel", root)
  let position = address(),
    wanted = position,
    data,
    seq = 0,
    disposed = false
  function draw() {
    const { view, slot, mask } = position
    const old = panel.contains(document.activeElement) ? document.activeElement : null
    root
      .querySelectorAll(".tyTools [data-types]")
      .forEach((b) => b.setAttribute("aria-pressed", String(view === b.dataset.types)))
    panel.innerHTML =
      view === "fields"
        ? fieldsView(data.inventory, mask, slot)
        : view === "stream"
          ? streamView(data)
          : guardView(data.checks, slot)
    const tail = view === "fields" ? `fields/${mask}/${slot}` : `${view}/${slot}`
    window.history.replaceState(null, "", `#lab/types/${tail}`)
    if (old) {
      const [k, v] = Object.entries(old.dataset)[0] || []
      const target =
        old.name === "tyChannel"
          ? $("select", panel)
          : k
            ? Array.from(panel.querySelectorAll("button")).find((b) => b.dataset[k] === v)
            : null
      if (k === "trialId" && window.matchMedia("(max-width:900px)").matches) {
        const box = $(".tyCase", panel)
        box.focus({ preventScroll: true })
        box.scrollIntoView({ block: "nearest" })
      } else if (k === "advance" && target?.disabled) {
        $(".tyStep button:not(:disabled)", panel)?.focus({ preventScroll: true })
      } else if (target?.disabled) $("select", panel)?.focus({ preventScroll: true })
      else target?.focus({ preventScroll: true })
    }
  }
  async function select(next) {
    const ticket = ++seq
    wanted = next
    const { view } = next
    panel.setAttribute("aria-busy", "true")
    try {
      const doc =
        data && position.view === view && view !== "stream"
          ? data
          : await request(`lab/types/${view}/${view === "stream" ? next.slot - 1 : 0}`)
      if (disposed || ticket !== seq || !root.isConnected) return
      const length = doc.total ?? doc.checks?.length ?? doc.inventory.length
      position = wanted = { ...next, slot: Math.min(length, Math.max(1, next.slot)) }
      data = doc
      draw()
    } catch (e) {
      if (disposed || ticket !== seq || !root.isConnected) return
      wanted = position
      if (data) toast(e.message)
      else
        panel.innerHTML = `<div class="card tyItem">${esc(e.message)}<button data-global="reload">重试</button></div>`
    } finally {
      if (ticket === seq && !disposed) panel.setAttribute("aria-busy", "false")
    }
  }
  function listener(el) {
    const d = el.dataset
    if (d.exhibit) {
      if (d.exhibit !== "types") location.hash = d.exhibit === "air" ? "#lab" : "#lab/" + d.exhibit
      return
    }
    if (d.types)
      return select({
        view: d.types,
        mask: "full",
        slot: d.types === "fields" ? 5 : d.types === "stream" ? 1 : 2,
      })
    if (!data) return
    if (d.lab === "manifest") return sheet("字段复核 · 实验来源", source(data))
    if (d.typeRaw !== undefined) {
      const index = position.slot - 1
      const part = data.inventory?.[index] ?? data.checks?.[index] ?? data.stream
      return sheet(tabs[position.view] + " · 当前记录", jsonBlock(part))
    }
    if (d.typeMask) return select({ ...position, mask: d.typeMask })
    if (d.typeId) return select({ ...position, slot: Number(d.typeId) })
    if (d.typeChannel) return select({ ...position, slot: position.slot + Number(d.typeChannel) })
    if (d.tyJump !== undefined) {
      const choice = $(".tyRow [aria-pressed=true]", panel)
      choice.focus({ preventScroll: true })
      choice.scrollIntoView({ block: "center" })
      return
    }
    if (d.advance && wanted.view === "stream") {
      const slot = Math.min(maxCuts, Math.max(1, wanted.slot + Number(d.advance)))
      if (slot === wanted.slot) return
      return select({ view: "stream", slot })
    }
    if (d.cutoff !== undefined && wanted.view === "stream") {
      const number = Number(d.cutoff)
      return select({ view: "stream", slot: number + 1 })
    }
    if (d.trialId) return select({ view: "checks", slot: Number(d.trialId) })
  }
  await select(position)
  return {
    listener,
    change(el) {
      if (el.name === "tyChannel") return select({ ...position, slot: Number(el.value) })
    },
    render() {},
    dispose() {
      seq++
      disposed = true
    },
  }
}
