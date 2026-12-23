import { $, esc, icon, jsonBlock, request, sheet, time } from "./common.js"
import { options, row, prob } from "./learning.js"

const choices = {
  helpful: "次日答复 A",
  bothered: "次日答复 B",
  unanswered: "送达后未答",
  read: "已读未答",
  not_sent: "消息未发送",
  failed: "送达失败",
  quiet: "保持安静",
  not_run: "策略未运行",
  gap: "十分钟处断连",
  revoked: "答复后撤销",
}
const branches = {
  wait: "等待复核",
  suggest: "影子建议",
  not_run: "未运行",
  quiet: "主动静默",
  unanswered: "尚未回复",
  not_sent: "未发送",
  failed: "未送达",
  not_attempted: "没有尝试",
  withdrawn: "评价已撤销",
  answered: "已收到答复",
}
const outcome = (v) => (v === true ? "开" : v === false ? "关" : "未知")
const reasons = {
  gap: "断连",
  incomplete: "观察窗口未满",
  intervention: "提示已截断",
  missing: "缺测",
  stale: "过期",
  no_new_sample: "没有新样本",
}
const value = (l) =>
  l.reason === "verified" ? outcome(l.value) : "未知 · " + (reasons[l.reason] || l.reason)
const dials = ["开播", "复查", "取暖回报", "关停回报", "次日答复时点", "再过 1 分钟"]
let generation = 0
export async function inspect(caseId = "helpful", idx = 0) {
  const attempt = ++generation
  const d = await request(`cases/${caseId}/${idx}`)
  if (attempt !== generation || location.hash !== "#replay") return
  const selector = `<label class="field">合成分支<select id="caseChoice" data-index="${idx}">${options(choices, caseId)}</select></label>`
  const timebar = `<div class="caseBar">${d.cuts.map((at, i) => `<button data-caseid="${caseId}" data-cut="${i}" aria-pressed="${idx === i}"><small>${dials[i]}</small><b>${time(at, false)}</b></button>`).join("")}</div>`
  const events = d.decisions
    .map((e) => {
      const delivery = {
        read: "已读",
        delivered: "已送达，是否读过未知",
        not_sent: "未发送",
        failed: "未送达",
      }[e.attempt?.delivery]
      const p = e.projection
      const lines = Object.entries(e.labels)
        .map(([k, l]) => row(`${+k / 60} 分钟后取暖`, value(l)))
        .join("")
      const rating = e.reward == null ? "未知" : e.reward === 1 ? "有帮助" : "造成打扰"
      const intent = { off: "希望关闭", keep: "有意保留" }[e.goal] || "未知"
      const a = e.id === "D1" ? "开播检查" : "到点复查"
      return `<section class="caseEvent"><div class="row"><h3>${e.id} · ${a}</h3><small>${time(e.at)} · 游标 ${e.mark}</small></div>
   ${row("实际分支", branches[e.branch] || e.branch)}
   ${delivery ? row("N2 送达证据", delivery) : ""}
   ${row("目标", intent)}${row("评价", rating)}${e.reply_to ? row("答复归因", e.reply_to + " · 次日 " + time(e.credit_at)) : ""}
   ${lines}
   ${row("离线重算 · 通常开启", prob(p.typical))}
   <details><summary>查看依据和遮挡</summary><p class="note">按决策游标取当时可见的观测。预测离线重算，不取后来答复、功率或面板副本作为通常取暖的答案。</p>
   ${jsonBlock({ 版本: e.version, 当时取暖: e.facts["ha/bath-heater/heating"], 可见输入: e.masked_sources, 选择: e.choice, 送达: e.attempt, 反馈: e.feedback, 缺口: e.gaps })}</details></section>`
    })
    .reverse()
    .join("")
  sheet(
    "H-07 · 证据回放",
    `<p class="note">独立合成家庭 · 只读 SQLite · 未与七晚记录拼接。试试切换 A 和 B，对比收到回答前后的判断。</p>
 ${selector}${timebar}
 <div class="caseNow">${icon("clock", 17)} ${idx > 3 ? "次日 " : ""}${time(d.now)}　取暖${outcome(d.heat)}　拓扑 v${d.version}</div>
 ${events}<p class="note">合成家庭 H-07，设备写入和对外送达均为 0。送达不代表已读，未回复也没有好坏分数。</p>`,
  )
  $(".sheetContent").dataset.loaded = String(idx)
}
export function stop() {
  generation++
}
