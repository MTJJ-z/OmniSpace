import { esc, icon, jsonBlock } from "./common.js"
import { prob, row } from "./learning.js"
import { groups, names, number, pick, radio } from "./askLabels.js"

export const allNames = { ...names, guarded: "过往记录复核后", sudden: "刚刚逆转" }
export const measures = { usable: "按询问次数", yield_per_member: "按成员人数", disrupted_lower: "明确负评" }
const views = {
  uncertain: "固定猜测 · 0.5",
  history: "只看行为",
  memory: "行为与记忆",
  linear: "再加线性头",
  trees: "再加树模型",
}
export const tasks = { goal: "洗完想关", value: "欢迎提醒", delay10: "十分钟提醒" }
const hints = {
  test_new: "这些家庭没有参加训练。各策略面对同一批成员，每位有三次约定机会。",
  test_time: "同一批家庭在更晚的日期再次参与。早期记忆已过期，评估时不沿用。",
  test_open: "身份不清、换绑等情况会关闭机会。允许整周不问，各策略触达的人可能不同。",
  test_null: "去掉选时信号。若分数还在变化，不能据此断定有选时收益。",
  test_reversal: "同一批成员，当前回应规律和训练期相反。比较早期随机记录已反映变化和突然变化两种情况。",
}
const line = (label, v) => row(label, number(v))
const pp = (n) => (n > 0 ? "+" : "") + (100 * n).toFixed(2)
const interval = (pair) => pair.map(pp).join(" 至 ")
const denom = (a, b) => number(a) + " / " + number(b)
const dig = (n, places = 4) => (n == null ? "—" : n.toFixed(places))
const list = (g) => Object.fromEntries(Object.entries(allNames).filter(([k]) => g.arms[k]))
const details = `<button class="link" data-ask="metrics">指标与来源 ${icon("right", 15)}</button>`

function picking(c, g) {
  return `<div class="askControls">${pick("askGroup", "分组", groups, c.group)}${pick("askFocus", "策略", list(g), c.focus)}</div>
 <p class="askNote">${hints[c.group]}每户两名成员，合计 ${number(g.arms.first.counts.members / 2)} 户。</p>`
}

function graph(c, g, winner) {
  const rows = Object.entries(list(g)).filter(([k]) => k !== "observe")
  const top = Math.max(...rows.map(([key]) => g.arms[key].rates[c.metric] || 0))
  const cap = Math.max(10, Math.ceil(top * 10) * 10)
  const label = {
    usable: "每百次尝试中的有效确认",
    yield_per_member: "每百位成员中的有效确认",
    disrupted_lower: "每百次尝试中明确表示被打扰",
  }[c.metric]
  return `<section class="card askCard"><h2>${label}</h2>
 ${radio("ask-metric", measures, c.metric)}
 <div class="askScale"><span>0</span><span>${cap / 2}</span><span>${cap}</span></div>
 <div class="askBars ${c.metric === "disrupted_lower" ? "burden" : ""}">
 ${rows
   .map(([key, name]) => {
     const rate = g.arms[key].rates[c.metric]
     return `<button data-ask-focus="${key}" aria-pressed="${c.focus === key}">
     <span>${name}${key === winner ? " *" : ""}</span>
     <i><em style="width:${(10000 * rate) / cap}%"></em></i><b>${prob(rate, 1)}</b>
    </button>`
   })
   .join("")}</div>
 <p class="askNote">* 验证选中。未回复会消耗名额，不产生偏好标签。点任一行查看对应的接触次数与评价缺口。“本周不问”没有询问次数，可从策略列表查看。</p></section>`
}

function effects(c, g, selection) {
  const winner = selection.winner
  const checks = g.prior_checks.guarded
  const fallback = checks.filter((r) => r.selected === "first").length
  const comparisons = [...new Set(["first", selection.scheduled, selection.simple])]
  const current = c.group === "test_open" ? "每百位成员" : "每百次询问"
  return `<section class="card askCard"><h3>${names[winner]} · ${current}确认差额</h3>
    ${comparisons
      .map((base) => {
        const d = g.comparisons[winner + "-" + base].confirmed
        const cross = d.seed_t_95[0] <= 0 && d.seed_t_95[1] >= 0
        return `<div class="askChange"><div><b>对比${names[base]}</b><strong>${pp(d.delta)}</strong></div>
        <small>整户抽样 ${interval(d.household_95)}</small>
        <small class="${cross ? "askCross" : ""}">跨种子 ${interval(d.seed_t_95)}${cross ? " · 含零" : ""}</small></div>`
      })
      .join("")}
    <p class="askNote">正数为多确认，负数为少确认。以上为 95% 区间。跨种子含零时，仍无法排除两者表现相同。先复核过往随机记录，${fallback} / ${checks.length} 批退回首次机会。${c.group === "test_reversal" ? "刚刚逆转时，过往记录尚未反映变化。" : ""}</p>
 </section>`
}

export function results(c, report) {
  const g = report.groups[c.group]
  const r = g.arms[c.focus]
  const n = r.counts
  const gap = r.rates
  return `${picking(c, g)}
 <div class="askStudyGrid">${graph(c, g, report.selection.winner)}
 <div class="askColumn"><section class="card askCard askTotals">
   <div class="askStatHead"><h2>${allNames[c.focus]}</h2>${details}</div>
   <div class="askTriple">
     <div><small>模拟询问</small><b>${number(n.attempts)}</b></div>
     <div><small>有效确认</small><b>${number(n.confirmed)}</b></div>
     <div><small>明确负评</small><b>${number(n.complaints)}</b></div>
   </div>
   ${line("未询问人数", n.skipped)}${line("已明确关停目标", n.goal_confirmed)}${line("按当周末截断的确认", n.week_confirmed)}
   ${line("已送达但未评价", n.unrated)}
   ${n.attempts ? row("打扰率可能范围", prob(gap.disrupted_lower, 1) + " 至 " + prob(gap.disrupted_upper, 1)) : ""}
   <p class="askNote">主口径看提问后 72 小时仍有效的设置，明确拒绝提醒也算一次确认。打扰率按每次尝试计算。下界只计明确负评，上界还计入全部已送达但未评价的接触。</p>
 </section>
 ${effects(c, g, report.selection)}</div>
 </div>`
}

export function heads(c, report) {
  const g = report.groups[c.group]
  const r = g.arms[c.focus],
    n = r.counts
  const key = c.target,
    best = report.selection.heads[key].best
  const grade = r.views.memory[key]
  return `${picking(c, g)}
 <div class="askStudyGrid">
 <section class="card askCard">
  <h2>同一份证据，判断会更准吗？</h2>${radio("ask-target", tasks, key)}
  <p class="askNote">${number(grade.n)} 条有独立评价，${number(grade.missing)} 条缺失。Brier 衡量概率的平均平方误差，越低越好。</p>
  <div class="askHeads">${Object.entries(views)
    .map(([k, title]) => {
      const m = r.views[k][key]
      return `<div class="askModel ${k === best ? "picked" : ""}"><div><strong>${title}${k === best ? " *" : ""}</strong>
       <b>${dig(m.brier)}</b></div>
       <div><small>误报 ${number(m.fp)} · 漏报 ${number(m.fn)}</small><small>作出判断 ${prob(m.coverage, 1)}</small></div></div>`
    })
    .join("")}</div>
  <p class="askNote">* 验证集选中的方法，按当时选定的询问策略评估。切换询问策略只改变显示结果，星号保留原选择。按 0.5 强制分类计算误报和漏报，离 0.5 至少 0.12 才标为已作判断。</p>
 </section>
 <section class="card askCard">
  <div class="askStatHead"><h2>提醒要先获得同意</h2>${details}</div>
  <p class="askNote">模型只提供内部判断。只有成员明确要求、条件仍满足且到达约定时间，才会留下一条影子建议。</p>
  ${line("后续仍适用的偏好", n.retained)}
  ${line("其中超过 72 小时才回复", n.late_retained)}
  ${line("影子建议", n.shadow)}
  ${row("未建议 / 确认忘关", denom(n.missed, n.eligible_omissions))}
  ${row("有建议 / 确认没忘", denom(n.false_shadow, n.assessed_non_omissions))}
  ${row("当晚不欢迎 / 有意愿评价", denom(n.shadow_unwelcome, n.shadow_rated))}
  ${line("有建议但忘关与否未知", n.no_rating_shadow)}
  ${line("实际提醒与设备指令", n.sent + n.device_writes)}
  <p class="askNote">同一批成员在第 12 天提供独立模拟表态。评价缺失不算接受。个人愿望在某一晚也可能不同于长期偏好。</p>
 </section></div>`
}

export function metrics(c, r) {
  const group = r.groups[c.group],
    q = group.arms[c.focus]
  const n = q.counts
  const key = c.target
  const cost = r.timing[c.focus]
  const forecast = group.forecast[c.focus]
  const labelled = q.views[r.selection.heads[key].best][key]
  return `<h3>${groups[c.group]} · ${allNames[c.focus]}</h3>
 ${line("成员总数", n.members)}${line("首次机会询问", q.slots[0])}${line("中间机会询问", q.slots[1])}${line("末次机会询问", q.slots[2])}
 <h3>统一观察 72 小时</h3>
 ${Object.entries({
   failed: "未送达",
   unread: "已送达，未读",
   silent: "已读，未答",
   wrong_person: "身份不符",
   other_object: "绑定或对象不符",
   revoked: "撤销",
   exception: "当次例外",
   unconfirmed: "未同意保存",
   confirmed: "仍有效的设置",
 })
   .map(([k, name]) => line(name, q.disposition[k]))
   .join("")}
 ${row("有效确认平均延迟", q.rates.mean_delay_of_confirmations_h == null ? "—" : dig(q.rates.mean_delay_of_confirmations_h, 1) + " 小时")}
 ${line("后来观察到的迟答", n.late)}
 <h3>观测缺口</h3>
 ${line("有打扰评价", n.contact_rated)}${row("有评价者中的负评率", prob(q.rates.among_rated, 1))}
 ${line("本周未问", n.skipped)}
 ${
   c.view === "heads"
     ? `<h3>${tasks[key]} · ${views[r.selection.heads[key].best]}</h3>
 ${row("作出判断时的准确率", prob(labelled.accuracy_when_decided, 1))}
 ${row("分批校准误差（样本加权）", dig(labelled.mean_seed_ece))}`
     : ""
 }
 ${
   forecast
     ? `<h3>在相同的随机机会下核对预测</h3>
 <p>在全体成员中每人预定一个随机时段，若机会关闭则跳过。打扰预测仅对明确表态者计分。</p>
 ${Object.entries(forecast)
   .map(
     ([name, v]) => `<b>${name === "confirmed" ? "72 小时有效确认" : "是否被打扰"}</b>
 ${line("可评分", v.n)}${row("Brier / 十箱校准误差", dig(v.brier) + " / " + dig(v.ece))}
 ${row("误报率 / 漏报率", prob(v.fpr, 1) + " / " + prob(v.fnr, 1))}`,
   )
   .join("")}`
     : ""
 }
 ${cost ? `<h3>单次本地判断</h3>${row("中位数 / P95", dig(cost.median_us, 1) + " / " + dig(cost.p95_us, 1) + " 微秒")}<p>取五个种子各自计时的中位数，不含界面和通信。</p>` : ""}
 <details><summary>分组原始统计</summary>${jsonBlock(q)}</details>`
}

export function protocol(r) {
  return `<h3>演示与正式数据分开</h3>
 <p>${r.examples} 个片段来自独立的合成批次 ${r.examples_seed}，特意包含迟答、撤销和策略失误。两种策略面对同一成员，每条路径使用独立记忆。演示使用第一批模型 ${r.model_seed}。不能用这些片段估计成功率。</p>
 <h3>固定成员和预算</h3>
 <p>每位成员上周至少两次折返。主比较中，第 1、4、7 天各有一次约定机会。每种策略只模拟问一次。早期训练每位只保留一个随机时点的结果，独立校准。询问后 72 小时仍然适用的明确设置才计入有效确认。</p>
 <h3>先锁定，再核对</h3>
 <p>原家庭后续日期和新家庭等权选型。明确负评、已确认遗漏漏报升幅超过预定门槛会被排除。全部策略先写入时点，随后才合并最终答复。验证选中${names[r.selection.winner]}。</p>
 <p>复核使用更早的独立随机记录。收益下界不为正、明确负评增幅超过 1 个百分点或证据不足时，退回首次询问。规律刚刚逆转时，历史证据可能失效。</p>
 <h3>结果能说明什么</h3>
 <p>同一生成方式下的合成对照。报告两种区间，一种固定五次运行、按家庭重抽样 2,000 次，另一种由五个独立种子间的差异计算。没有实物试验或真实提醒。</p>
 ${row("独立种子", r.seeds.join("、"))}
 ${line("逐项推理核对", r.validated)}
 ${row("与训练端最大数值差", r.max_error.toExponential(2))}
 <details><summary>校验值与选型详情</summary>${jsonBlock({ sha256: r.sha256, selection: r.selection })}</details>`
}
