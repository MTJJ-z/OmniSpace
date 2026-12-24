import { esc, icon } from "./common.js"
import { options } from "./learning.js"

export const names = {
  linear: "线性差值",
  agent: "记忆规则",
  first: "首次机会",
  uniform: "均匀抽签",
  usual: "安静时长",
  quick: "提醒后时长",
  appraisal: "评价模型",
  trees: "两组树模型",
  dr: "交叉拟合",
  aware: "兼顾评价",
}
export const groups = {
  test_new: "全新家庭",
  test_time: "同户后期",
  test_shift: "情境改变",
  test_null: "零效应",
  test_open: "机会受阻",
}
export const modes = { play: "亲手选择", results: "策略实测", feedback: "评价与缺测" }
export const gates = {
  open: "现场允许",
  occupied: "浴室有人",
  water: "正在用水",
  drying: "正在干燥",
  keep: "本次要保温",
  declined: "本人不想被提醒",
  paused: "本次已暂停",
  known_member: "成员身份不明",
  trial_consent: "没有试验授权",
  same_binding: "已换设备",
  fresh: "读数失效",
  heating: "取暖已关",
  playing: "停止播放",
  already_attempted: "本次已尝试",
}
export const delivery = {
  quiet: "保持安静",
  not_sent: "复核拦截，未发出",
  failed: "尝试未送达",
  delivered: "已送达，是否已读未知",
  read: "已读",
}
export const checks = {
  first: "选择首次允许的机会。",
  uniform: "独立预抽一次机会。若当次受阻，检查剩余机会。",
  agent: "先查以往是否确认希望关停，再看曾经忘关或较晚关停的次数。被打断或一起看电视时先等。",
  usual: "优先选择安静时预计开得久的片段。",
  quick: "优先选择尝试后预计更快关停的片段，分值取预计分钟数的相反数。",
  appraisal: "使用明确作答者的好评概率。未答者的意愿仍然未知。",
  linear: "用线性回归分别估计安静与尝试提醒后的时长，比较两者之差。",
  trees: "用树模型分别估计安静与尝试提醒后的时长，比较两者之差。",
  dr: "先用不同家庭拟合两组时长，再学习按选择概率校正的差值。",
  aware: "在树模型的时长差上，扣除答复者负评概率乘以 20 分钟的实验成本。",
}
export const labels = {
  prior_late: "较晚关停",
  prior_reopened: "关后重开",
  prior_missed: "曾明确忘关",
  preference_off: "过去表达过要关",
  prior_rated: "过去给过评价",
  quiet_room: "环境安静",
  direct_return: "有折返迹象",
  long_film: "长片",
  weekend: "周末",
  interrupted: "正被打断",
  watching_together: "一起看电视",
  cool: "偏冷",
  weak_link: "信号弱",
  extra_guest: "有访客",
  humidity_falling: "湿度下降",
  recent_manual: "刚有手动操作",
}
export const end = 72 * 60
export const fmt = (n) => n.toLocaleString("zh-CN")
export const signed = (n, places = 2) => (n === null ? "未知" : (n > 0 ? "+" : "") + n.toFixed(places))
export const pct = (n, places = 1) => (n == null ? "未知" : (n * 100).toFixed(places) + "%")
export const range = (a, d = 2) => a.map((v) => v.toFixed(d)).join(" 至 ")
export const selected = (
  id,
  caption,
  data,
  current,
) => `<label class="trialSelect">${caption ? `<span>${caption}</span>` : ""}
<select id="${id}" aria-label="${caption || "选择模拟片段"}">${options(data, current)}</select></label>`
export const itemRow = (caption, value) =>
  `<div class="trialRow"><span>${esc(caption)}</span><b>${esc(value)}</b></div>`
export const minuteText = (m) =>
  m > 120
    ? "复查后 " + Math.floor(m / 60) + " 小时" + (m % 60 ? " " + (m % 60) + " 分" : "")
    : String(21 + Math.floor((5 + Math.min(m, 120)) / 60)).padStart(2, "0") +
      ":" +
      String((5 + m) % 60).padStart(2, "0")
export function method(report) {
  return `<h3>一次提醒，留给哪晚？</h3>
<p>只在合成记录里做选择。四次独立机会属于同一位模拟成员，彼此相隔约六周。为比较同一预算，十种策略都会在最后一次条件允许且仍有名额时用掉机会。你可以一次都不选。</p>
<h3>先做决定，再看记录</h3>
<p>每次 20:55 洗完，21:00 开播，先等五分钟。21:05 现场仍允许才可以尝试。选择只改变你自己的模拟分支。历史策略按事先记录的概率随机选择，未送达也计入原组。完整对照需要走到 72 小时，再主动揭晓。</p>
<h3>每组 6,400 户</h3><p>五个种子，每组 12,800 位合成成员。界面片段取自各批新家庭的前 32 户，每户第一位成员。第一组调换了展示顺序以方便比较分支。片段没有参与选型。总体结果使用全部留出数据。</p>
<h3>选择依据</h3><p>对两个验证组等权，先限制明确负评和未评价的风险，再看复查后两小时的累计时长。差距不超过 0.25 分钟按预定顺序取较简单的候选。选中了${names[report.selection.winner]}。时长减少不代表节电或用户满意。</p>
<details><summary>查看验证与文件依据</summary>${Object.entries(report.selection.diagnostics)
    .map(([k, v]) =>
      itemRow(names[k], v.minutes.toFixed(2) + " 分钟 · " + (v.exclusions.length ? "未通过" : "入围")),
    )
    .join("")}
<p>验证数据与规则见运行包 experiments/d2/README.md。最终报告的 SHA256 如下。</p>
<p class="trialHash">单分支 · ${report.observed}<br>模拟对照 · ${report.oracle}</p></details>
<a class="coreLink" href="#study/asking">另看询问实验 ${icon("right", 15)}</a>`
}
