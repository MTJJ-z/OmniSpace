import { $, download, esc, icon, jsonBlock, request, sheet, time, toast } from "./common.js"
import { row } from "./learning.js"

const panel = () => $("#sheet[open] .fileReview")
export function retirePreview(next) {
  const card = panel()
  if (card && +card.dataset.revision !== next?.revision) changed()
}
function changed() {
  sheet(
    "记录已更新",
    `<p>成员、时间或其他模拟设置已变化。旧预览已关闭，本次没有下载。回到当前页面核对后再导出。</p>
    <button class="primary full" data-recheck data-global="reload">查看当前记录</button>`,
  )
}
function interval(seconds) {
  const days = Math.floor(seconds / 86400),
    hours = Math.floor(seconds / 3600) % 24,
    mins = Math.floor(seconds / 60) % 60
  return (
    [
      days && days + " 天",
      hours && hours + " 小时",
      mins && mins + " 分",
      seconds % 60 && (seconds % 60) + " 秒",
    ]
      .filter(Boolean)
      .join(" ") || "当时"
  )
}
function summary(doc, days) {
  const r = doc.state.replay,
    known = r.scope === "member",
    m = r.memory
  const label = known ? "成员 " + r.member : "身份未知"
  const q = m?.questions || []
  const lines = q
    .map((item) => {
      let status = item.open ? "未回复，可补答" : item.answered ? "已回答" : "已失效"
      if (item.reply) {
        const d = item.reply.delay_seconds
        status =
          (d ? interval(d) + "后" : "当时") + "回答" + (item.reply.confirmed ? " · 确认保存" : " · 仅当次")
      }
      return row(item.id, status)
    })
    .join("")
  return `<section class="fileReview" data-revision="${doc.revision}">
  <div class="fileScope">
   <b>${icon("shield", 18)} ${esc(label)} · 设备绑定 v${r.version}</b>
   <strong>${esc(days[r.day])} ${time(r.at)}</strong>
   <span>${known ? "只含此时已可见的个人记录与共享读数" : "只含共享现场，不含个人记忆和判断"}</span>
  </div>
  <p class="note">本文件用于复盘。卧室任务、其他成员的设置和后来的答案都不会写入。</p>
  <h3>将要保存</h3>
  ${row("现场观测", Object.keys(r.facts).length + " 项")}
  ${known ? row("已存判断", r.cuts.length + " 条") + row("当前偏好", m.preference ? "已主动保存" : "无有效偏好") + row("影子建议", r.recommendations.length + " 条 · 未发送") : ""}
  ${lines ? `<h3>提问与答复</h3>${lines}` : ""}
  <details><summary>核对完整 JSON</summary>${jsonBlock(doc)}</details>
  <button class="primary full" data-global="saveReplay">${icon("download", 17)}下载本次回放</button>
  <small>文件只下载到你的设备。之后清除本地会话不会删除已下载的副本。</small>
  </section>`
}

export async function reviewFile(state, button = null) {
  if (!state?.clock) return
  const revision = state.revision
  if (!button)
    sheet(
      "导出七晚回放",
      `<div class="fileReview" data-revision="${revision}" role="status">正在核对所选记录…</div>`,
    )
  const host = panel()
  if (!host || (button && !host.contains(button))) return
  if (+host.dataset.revision !== revision) return changed()
  if (button) button.disabled = true
  try {
    const file = await request("export", { screen: "replay", revision })
    if (panel() !== host) return
    const record = file.state.replay
    if (
      file.revision !== revision ||
      Object.keys(file.state).length !== 1 ||
      !["member", "at", "day", "offset", "version"].every((k) => record[k] === state.clock[k])
    )
      return changed()
    const latest = await request("revision", null, false)
    if (panel() !== host) return
    if (latest.revision !== revision) return changed()
    if (!button) return sheet("导出七晚回放", summary(file, state.days))
    if ($("pre", host)?.textContent !== JSON.stringify(file, null, 2)) return changed()
    download(file, `回放-${record.member}-v${record.version}`)
    toast("已生成当前回放文件")
  } catch (error) {
    if (panel() !== host) return
    if ([409, 410].includes(error.status)) return changed()
    sheet("暂时无法导出", `<p>${esc(error.message)}</p><button data-close>返回回放</button>`)
  } finally {
    if (button) button.disabled = false
  }
}
