import { esc } from "./common.js"
import { options } from "./learning.js"

export const names = {
  trees: "树模型选时",
  first: "首次机会",
  middle: "中间机会",
  last: "末次机会",
  uniform: "随机机会",
  door: "延后且门已关",
  dialogue: "等到主动对话",
  linear: "线性选时",
  conditional: "结合现场等待",
  considerate: "线性兼顾负评",
  tree_cost: "树模型兼顾负评",
  observe: "本周不问",
}
export const groups = {
  test_new: "全新家庭",
  test_time: "原家庭后续日期",
  test_open: "机会有缺口",
  test_null: "无选时信号",
  test_reversal: "回应规律逆转",
}
export const modes = { play: "双策略回放", results: "同预算比较", heads: "记忆与预测" }
export const gates = {
  open: "条件允许",
  no_app: "未打开应用",
  unknown: "身份不明",
  occupied: "有人使用",
  conflict: "读数冲突",
  paused: "暂停",
  exception: "当次例外",
  no_consent: "不再询问",
  binding: "已换绑",
  revoked: "已撤销",
}
export const receipt = { failed: "未送达", delivered: "已送达，未读", read: "已读，未答" }
export const replies = {
  saved: "本人已确认",
  exception: "仅这一次",
  unconfirmed: "未同意保存",
  other_member: "他人代答",
  other_object: "对象不符",
}
export const memories = {
  remind10: "洗完想关，十分钟后仍开着就提醒一次。",
  keep15: "希望保温十五分钟，未授权提醒。",
  off: "洗完想关，提醒意愿未知。",
  quiet: "观影时不提醒，关停目标未知。",
}
export const number = (n) => (n == null ? "—" : n.toLocaleString("zh-CN"))
export const pick = (id, label, opts, value) =>
  `<label class="askPick"><span>${esc(label)}</span><select id="${id}">${options(opts, value)}</select></label>`
export const radio = (attr, choices, selected) =>
  `<div class="tabs">${Object.entries(choices)
    .map(([k, v]) => `<button data-${attr}="${k}" aria-pressed="${selected === k}">${esc(v)}</button>`)
    .join("")}</div>`
export const hour = (t) => (t === 0 ? "起点" : `+${t} 小时`)
export const day = (t) => `第 ${Math.floor(t / 24) + 1} 天`
