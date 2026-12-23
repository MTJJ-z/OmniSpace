import { esc, icon } from "./common.js"
export const names = {
  mean: "训练均值",
  persist: "维持现状",
  snapshot: "仅看当下",
  history: "七晚时序",
  summary: "时序摘要",
  trees: "轻量树",
  median_trees: "绝对误差树",
  ordinal_trees: "分时长阈值树",
  dense: "全连接网络",
  entity_static: "Entity · 固定边",
  entity_gate: "Entity · 动态门控",
  object_local: "Object · 不传消息",
  object_static: "Object · 固定边",
  object_weight: "Object · 学习边权",
  object_gate: "Object · 动态门控",
  none: "关闭模型",
}
export const tasks = {
  typical: "通常仍在取暖",
  on10s: "10 秒后仍开",
  bath5m: "5 分钟后浴室有人",
  play5m: "5 分钟后仍在观影",
  self30m: "30 分钟内自行关闭",
  on2h: "2 小时后仍开",
  reopen2h: "2 小时内重开",
  duration2h: "2 小时累计取暖",
  self_minutes: "自行关闭耗时",
  goal: "希望尽快关闭",
  value: "欢迎提醒",
  delay10: "希望等十分钟",
}
export const edges = [
  "电视 → 客厅",
  "客厅 → 电视",
  "客厅 → 浴室",
  "浴室 → 客厅",
  "温湿度 → 浴室",
  "浴室 → 温湿度",
  "取暖 → 浴室",
  "浴室 → 取暖",
  "取暖 → 电表",
  "电表 → 取暖",
  "时间 → 客厅",
  "时间 → 浴室",
  "时间 → 取暖",
  "历史 → 客厅",
  "历史 → 取暖",
  "电视 → 取暖",
  "温湿度 → 取暖",
]
export const policyNames = {
  agent: "Agent",
  memory: "Agent ＋ 记忆",
  "memory+compact": "记忆 ＋ 轻量头",
  "memory+frozen": "记忆 ＋ 冻结图预测头",
  compact: "仅轻量头",
  frozen: "仅冻结图预测头",
}
export const duration = (k) => ["duration2h", "self_minutes"].includes(k)
export const prob = (v, places = 0) => (v == null ? "未知" : (v * 100).toFixed(places) + "%")
export const metric = (k, v) => (v == null ? "未估计" : duration(k) ? Math.round(v * 120) + " 分钟" : prob(v))
export function options(labels, selected) {
  return Object.entries(labels)
    .map(
      ([key, text]) =>
        `<option value="${esc(key)}" ${String(selected) === key ? "selected" : ""}>${esc(text)}</option>`,
    )
    .join("")
}
export function row(label, value) {
  return `<div class="evalRow"><span>${esc(label)}</span><b>${esc(value)}</b></div>`
}
export function jump(label, attr) {
  return `<button class="link" ${attr}>${esc(label)} ${icon("right", 14)}</button>`
}
export const whyStatus = {
  valid: "有效",
  stale: "过期",
  missing: "缺少读数",
  conflict: "冲突",
  gap: "采集缺口",
  assumed: "推算",
  invalid: "无效",
}
