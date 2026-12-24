import { esc } from "./common.js"
export const pages = { play: "动手试", results: "模型对比", masks: "遮挡与换机" }
export const split = { test_new: "全新家庭", test_time: "同户后续" }
export const horizons = { typical: "典型状态", on10s: "10 秒", on5m: "5 分", on30m: "30 分", on2h: "2 小时" }
export const surfaces = {
  main: "原始观测",
  shifted: "换用另一种回路",
  steady: "设备不变",
  replacement: "换浴霸",
  move: "交换两组探头",
  blackout: "浴霸与电表掉线",
  unverified: "温湿度绑定存疑",
  no_meter: "移去两路功率",
  no_history: "只留当前读数",
  no_age: "不看读数年龄",
  no_quality: "合并缺测类型",
  stale_map: "沿用旧房间归属",
  cycling: "间歇供电",
}
export const loads = { main: "原回路", shifted: "低功率与共线", cycling: "间歇供电" }
export const scenarios = {
  main: "每个片段的登记、变更和缺测均按当时可见情况重建。",
  shifted: "沿用同一晚的设备状态和探头。改变功率档位与分路共用情况。",
  steady: "两间浴室的设备和探头都保持原绑定。",
  replacement: "5 分钟前换了 A 浴霸，灯的归属也变了。旧机读数不带入。",
  move: "5 分钟前两间浴室对调了温湿度和占用探头，按新房间核对。",
  blackout: "从 5 分钟前起，A 浴霸的取暖、风机、灯和功率都不可用。",
  unverified: "5 分钟前开始无法核实 A 温湿度探头的新绑定，先搁置读数。",
  no_meter: "两间浴室都不提供电表数据，取暖自身的合格回报仍可用。",
  no_history: "移去之前三帧，只用当前可见读数重新编码。",
}
export const mods = {
  full: "不改读数",
  occupied: "A 浴室有人",
  empty: "A 浴室无人",
  no_presence: "A 占用探头离线",
  flow: "A 正在用水",
  cold: "A 降到 15 ℃",
  steam: "A 湿度 96%",
  other: "B 正在用水",
  stop_tv: "客厅停止播放",
  low: "A 功率 305 W",
  high: "A 功率 1,680 W",
  unknown: "A 取暖回报冲突",
  off: "A 取暖回报关",
}
export const names = {
  mean: "训练均值",
  persist: "延续现状",
  linear: "逻辑回归",
  trees: "提升树",
  dense: "全连接网络",
  object_local: "仅浴霸本体",
  trees_varied: "提升树 · 多回路",
}
for (const [k, t] of Object.entries({ static: "固定", weight: "学习权重", gate: "动态门控" })) {
  for (const [mode, label] of [
    ["entity", "Entity"],
    ["object", "Object"],
  ]) {
    names[mode + "_" + k] = label + " · " + t
    if (k !== "static") names[mode + "_" + k + "_varied"] = label + " · " + t + " / 多回路"
  }
}
export const roleNames = {
  heating: "取暖",
  vent: "换气",
  drying: "干燥",
  light: "灯",
  power: "功率",
  temperature: "温度",
  humidity: "湿度",
  bath_occupied: "占用",
  water: "用水",
  playing: "电视播放",
  living_occupied: "客厅占用",
  outside: "室外温度",
  late: "时刻",
  weekend: "周末",
}
export const cuts = {
  base: "完整图",
  meter: "A 功率 → 取暖",
  flow: "A 用水 → 取暖",
  presence: "A 占用 → 取暖",
  climate: "A 温度 → 取暖",
  other_heat: "B 取暖 → A 取暖",
  screen: "播放 → 取暖",
  ambient: "室外 → 取暖",
  calendar: "周末 → 取暖",
  through_flow: "B 用水 → A 用水",
  through_meter: "B 功率 → A 功率",
  through_sofa: "播放 → 客厅占用",
  through_climate: "室外 → A 温度",
  second_room: "B 浴室全组",
  second_sensors: "B 的四路探头",
  second_meter: "B 功率节点",
  lounge: "客厅播放与占用",
  clock: "时刻与周末",
  weather: "室外温度节点",
  room_sensors: "A 的四路探头",
  both_meters: "两路功率节点",
  cross_bath: "两间浴室间的直连",
  all: "全部跨节点连接",
}
export const quality = ["有效", "缺测", "过期", "冲突", "离线", "无效", "旧绑定"]
export const clipped = (dict, keys) => Object.fromEntries(keys.map((k) => [k, dict[k]]))
export const number = (a, d = 0) =>
  a == null ? "—" : a.toLocaleString("zh-CN", { maximumFractionDigits: d })
export const dec = (a, d = 4) => (a == null ? "—" : a.toFixed(d))
export const pct = (a, d = 1) => (a == null ? "—" : (a * 100).toFixed(d) + "%")
export const sign = (a, d = 2) =>
  a == null
    ? "—"
    : Math.abs(a) < 0.5 * 10 ** -d
      ? Number(0).toFixed(d)
      : (a > 0 ? "+" : "−") + Math.abs(a).toFixed(d)
export const tabs = (key, vals, v, aria) =>
  `<div role="group" class="tabs" aria-label="${esc(aria)}">${Object.entries(vals)
    .map(([id, title]) => `<button data-r-${key}="${id}" aria-pressed="${v === id}">${esc(title)}</button>`)
    .join("")}</div>`
export const select = (id, label, vals, v) =>
  `<label class="rrField"><span>${esc(label)}</span><select id="rr${id}">${opts(vals, v)}</select></label>`
export function opts(vals, v) {
  return Object.entries(vals)
    .map(
      ([key, title]) =>
        `<option value="${key}" ${String(v) === key ? "selected" : ""}>${esc(title)}</option>`,
    )
    .join("")
}
export function cutSelect(id, menu, v, base = true) {
  const singles = Object.keys(menu.singles)
  const rest = menu.cuts.filter((k) => !singles.includes(k))
  return `<label class="rrField"><span>选择遮挡</span><select id="rr${id}">${base ? opts({ base: cuts.base }, v) : ""}<optgroup label="切断一条有向边">${opts(clipped(cuts, singles), v)}</optgroup><optgroup label="成组遮挡">${opts(clipped(cuts, rest), v)}</optgroup></select></label>`
}
export function title(menu, j) {
  const zone = menu.zones[j]
  return ["A · ", "B · ", ""][zone] + roleNames[menu.roles[j]]
}
export function node(menu, group) {
  const zone = menu.zones[group[0]]
  return group.length < 2
    ? title(menu, group[0])
    : ["A · ", "B · ", ""][zone] + (menu.roles[group[0]] === "temperature" ? "温湿度" : "浴霸")
}
export function value(menu, j, item) {
  if (!item) return "已遮住"
  const [v, , state] = item
  if (state !== 0) return quality[state]
  const role = menu.roles[j]
  if (menu.units[role]) return number(v, role === "power" ? 0 : 1) + " " + menu.units[role]
  if (role === "late") return number(v) + ":00"
  if (role.includes("occupied")) return v ? "有人" : "无人"
  if (role === "weekend") return v ? "周末" : "工作日"
  if (role === "playing") return v ? "播放" : "未播放"
  if (role === "water") return v ? "用水中" : "未用水"
  return v ? "开" : "关"
}
