import { esc, icon } from "./common.js"

export const masks = {
  full: "完整字段",
  class: "去掉设备类别",
  period: "去掉统计类型",
  unit: "去掉单位",
  domain: "仅领域与属性",
}
const labels = {
  temperature: "温度",
  humidity: "湿度",
  power: "功率",
  occupied: "占用",
  door: "门磁",
  light: "灯光",
  motion: "运动",
  moisture: "潮湿",
  window: "窗磁",
  mode: "运行模式",
  setpoint: "设定温度",
  playing: "播放",
}
const names = {
  "sensor.omni_bed_meter": "主卧温度计",
  "binary_sensor.omni_bed_motion": "主卧占用探头",
  "climate.omni_bed_unit": "主卧空调",
  "sensor.omni_bed_ir": "主卧红外网关",
  "binary_sensor.omni_bath_pir": "浴室占用探头",
  "binary_sensor.omni_bath_lamp": "浴室灯",
  "sensor.omni_bath_rh": "浴室湿度计",
  "binary_sensor.omni_bath_water": "浴室水流",
}
const attributes = { temperature: "设定值", current_temperature: "当前值", state: "主状态" }
const groups = { auto: "自动识别", manual: "须人工指定", reject: "排除" }
const explanations = {
  measurement: "物理量和单位匹配，可按统一单位表示。采样时间与来源仍需另查。",
  binary: "开和关的含义由设备类别决定。运动、开门、潮湿都不能证明房间无人。",
  hvac_mode: "空调主状态表示模式。当前温度和目标设定来自不同的属性。",
  missing_class: "只看数字或开关值无法确定测量对象。保留未知，等核对实际用途。",
  purpose: "开关的接口没有说明用途，需由已核实的空间绑定说明具体功能。",
  cumulative: "累计量要看时间窗口、差分与重置，不能直接作瞬时功率。",
  quantity: "当前通道不在模型支持范围。电池百分比和湿度使用相同符号，也不能互换。",
  unit: "缺少匹配的单位，不能确定数值尺度。",
  event: "事件时间只描述上次发生。恢复历史状态时不能计作新按键。",
  domain: "该领域不能唯一确定所需状态。",
  dimension: "量纲与领域不适配。",
  attribute: "这个属性不在本次允许的范围。",
}
const fields = {
  device_class: ["设备类别", "class"],
  state_class: ["统计类型", "period"],
  unit: ["单位", "unit"],
}
function caption(r) {
  const short =
    names[r.entity] ||
    r.entity
      .split(".")[1]
      .replace("omni_qty_", "计量探头 ")
      .replace("omni_bit_", "开关量探头 ")
      .replace("omni_toggle", "通用开关")
      .replace("omni_bulb", "调试灯")
      .replace("omni_key", "遥控键")
  return short + (r.attribute !== "state" ? " · " + attributes[r.attribute] : "")
}
function counts(rows, k) {
  return Object.fromEntries(
    Object.keys(groups).map((key) => [key, rows.filter((r) => r.views[k].resolution === key).length]),
  )
}
function comparison(rows, k) {
  const c = counts(rows, k)
  const present = rows.filter((r) => r.views[k].resolution === "auto" && r.present).length
  const sources = new Set(rows.map((r) => r.entity)).size
  const legend = Object.entries(groups)
    .map(([type, label]) => `<span><i class="ty-${type}"></i>${label} <b>${c[type]}</b></span>`)
    .join("")
  const chart = Object.entries(masks)
    .map(([field, name]) => {
      const tally = counts(rows, field)
      return `<button data-type-mask="${field}" aria-pressed="${k === field}" aria-label="${name}，自动 ${tally.auto}，需指定 ${tally.manual}，排除 ${tally.reject}">
      <span>${name}</span><span class="tyStack" aria-hidden="true">${Object.entries(tally)
        .map(([t, n]) => `<i class="ty-${t}" style="flex:${n}"></i>`)
        .join("")}</span><strong>${tally.auto}</strong></button>`
    })
    .join("")
  return `<section class="card tySummary"><h2>哪些通道能自动识别？</h2>
   <p>${sources} 个虚拟实体 · ${rows.length} 个通道 · 点条形切换</p>
   <div class="tyRate"><b>${c.auto} / ${rows.length}</b><span>${masks[k]} · 其中 ${present} 个有值</span></div>
   <div class="tyLegend">${legend}</div>
   <div class="tyBars">${chart}</div>
   <p>每一行都是同一批通道，右侧为自动识别数。移除字段只影响本次解析。能识别类型仍须核对读数、来源和授权。</p>
 </section>`
}
function detail(rows, i, k) {
  const item = rows[i],
    v = item.views[k],
    origin = item.views.full
  const select = rows
    .map(
      (x, n) =>
        `<option value="${n + 1}" ${n === i ? "selected" : ""}>${String(n + 1).padStart(2, "0")} · ${esc(caption(x))} · ${labels[x.views.full.feature] || groups[x.views.full.resolution]}</option>`,
    )
    .join("")
  const shown = Object.entries(fields)
    .map(([field, [label, hidden]]) => {
      const masked = k === hidden || k === "domain"
      return `<div><dt>${label}</dt><dd>${masked ? "已移除" : esc(item[field] ?? "未声明")}</dd></div>`
    })
    .join("")
  const previous = labels[origin.feature] || groups[origin.resolution]
  const summary =
    origin.resolution !== v.resolution || origin.feature !== v.feature ? `完整字段下为“${previous}”。` : ""
  const reason =
    v.reason === "domain" && v.feature === "light"
      ? "灯具的主状态表示开关。灯具的具体位置仍要核对空间关系。"
      : item.attribute === "temperature" && v.resolution === "auto"
        ? "空调的 temperature 表示设定温度，不能当成实测室温。"
        : explanations[v.reason] || "只能确定字段含义，实际状态需核对独立来源。"
  return `<section class="card tyItem"><h2>核对一条通道</h2>
  <div class="tySelect"><button data-type-channel="-1" aria-label="上一通道" ${i === 0 ? "disabled" : ""}>${icon("left", 16)}</button>
   <select aria-label="查看通道" name="tyChannel">${select}</select>
   <button data-type-channel="1" aria-label="下一通道" ${i === rows.length - 1 ? "disabled" : ""}>${icon("right", 16)}</button></div>
   <code>${esc(item.entity)} · ${esc(item.attribute)}</code>
   <dl>${shown}<div><dt>当前值</dt><dd>${item.present ? "有回报" : "缺测"}</dd></div></dl>
   <div class="tyHint ${v.resolution}" aria-live="polite"><h3>${groups[v.resolution]}${v.feature ? ` · ${labels[v.feature]}${v.unit ? " / " + esc(v.unit) : ""}` : ""}</h3>
   <p>${summary}${item.present ? "" : "这次没有读数，不能当成 0。"}${reason}</p></div>
   <div class="tyShort">${[
     ["temperature", "空调设定"],
     ["current_temperature", "缺测"],
     ["battery", "电量"],
     ["event", "按键"],
   ]
     .map(([tag, title]) => {
       const j = rows.findIndex((x) =>
         tag === "event"
           ? x.entity.startsWith("event.")
           : tag === "battery"
             ? x.device_class === tag
             : x.attribute === tag,
       )
       return j < 0
         ? ""
         : `<button class="link" data-type-id="${j + 1}">${title}${icon("right", 14)}</button>`
     })
     .join("")}</div>
 </section>`
}

export function fieldsView(rows, mask, slot) {
  return `<div class="tyGrid">${comparison(rows, mask)}${detail(rows, slot - 1, mask)}</div>`
}
