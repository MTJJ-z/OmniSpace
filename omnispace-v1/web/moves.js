import { $, $$, esc, icon, jsonBlock, request, sheet, toast } from "./common.js"

const orders = {
  ha_first: ["HA 先读", "先让 HA 读取状态、尝试红外服务，再让网关处理新配置。"],
  receipt_first: ["回执先到实验台", "网关先生成回执，实验台扣留它，再让 HA 读取状态并尝试红外服务。"],
  natural: ["不指定先后", "让两边自由竞争。实验台仍会等到回执已生成、服务已被拒绝，才转发回执。"],
}
const events = {
  waiting: ["HA", "读到未就绪"],
  blocked: ["HA", "拒绝红外服务"],
  received: ["网关", "开始处理配置"],
  held: ["实验台", "扣留网关回执"],
  released: ["实验台", "转发配置回执"],
  ready: ["HA", "读到已就绪"],
}

const start = (r) => Math.min(r.received, r.waiting)
const elapsed = (r) => (r.ready - start(r)) * 1000

function timeline(r) {
  const first = start(r)
  const diff = (r.held - r.waiting) * 1000
  const lead =
    diff === 0
      ? "两次记录同刻"
      : (diff > 0 ? "HA 先读到未就绪" : "实验台先扣留回执") + " · 相差 " + Math.abs(diff).toFixed(3) + " ms"
  const lanes = Object.entries(events)
    .sort(([a], [b]) => r[a] - r[b])
    .map(([key, [actor, action]]) => {
      const t = (r[key] - first) * 1000
      return `<li data-m-event="${key}"><span>${actor}</span><b>${action}</b>
      <i aria-hidden="true" style="--event:${(100 * t) / elapsed(r)}%"></i><strong>${t.toFixed(3)} ms</strong></li>`
    })
    .join("")
  return `<h2>${lead}</h2><ol class="moveLanes">${lanes}</ol>
  <p>相对时间从本次首条观测算起。两个“读到”的时刻均来自 HA 只读账号，状态可能更早就已变化。</p>`
}

function detail(r, n, all) {
  return `<div class="moveStatus">${icon("shield", 20)} 第 ${n} 次换房 · 红外服务已拦截</div>
    <dl>${[
      ["配置目标", esc(r.room) + " · 版本 " + r.revision],
      ["网关会话", "启动 " + r.boot + " · 回执 " + r.ack_sequence],
      ["注册表条目", r.registry + " 个"],
      ["控制就绪", esc(r.before) + " → " + esc(r.after)],
      ["网关收到的指令", "全程 " + all.commands + " 条"],
    ]
      .map(([label, value]) => `<div><dt>${label}</dt><dd>${value}</dd></div>`)
      .join("")}</dl>
    <p>区域已改，配置仍待确认。HA 拦截了请求，网关未收到指令。配置就绪也不能证明空调已运行。</p>`
}

function method({ moves, ...manifest }) {
  return `<p>临时 HA Core 与本机 MQTT 连接主机编译的 CYD 固件逻辑。引脚与红外为桩，观察账号只读。实验进程单独发起换房和服务测试。</p>
  <p>这批 ${moves.length} 次试验独立于逐步回放。人为安排时序以覆盖边界，不能据此估计实物故障概率。图上只比较同一进程记录的相对时间。</p>
  ${jsonBlock(manifest)}`
}

export async function mountMoves(root, header, navigate) {
  const back = `<a class="coreLink" href="#lab/cyd/5">${icon("left", 16)} 返回网关回放</a>`
  let report
  try {
    report = await request("lab/moves")
  } catch (e) {
    if (!root.isConnected) return {}
    root.innerHTML = header + `<div class="card moveError"><p>${esc(e.message)}</p>${back}</div>`
    return {
      listener(el) {
        if (el.dataset.exhibit) navigate(el.dataset.exhibit)
        if (el.dataset.lab) toast("无法读取换房记录")
      },
      render() {},
    }
  }
  if (!root.isConnected) return {}
  const rows = report.moves
  const maxTime = Math.ceil(Math.max(...rows.map(elapsed)))
  const total = rows.filter((x) => x.outcome === "blocked").length
  root.innerHTML =
    header +
    `<div class="moveSummary">${back}<strong>换房复验 · ${total} / ${rows.length} 次拦截</strong></div>
  <div class="moveTrack card">
    <div class="moveHead">
      <div class="labCases">${Object.entries(orders)
        .map(([k, [v]]) => `<button data-order="${k}">${v}</button>`)
        .join("")}</div>
      <div class="moveBtns">
        <button data-m-step="-1" aria-label="本组上一次">${icon("left", 18)}</button>
        <b id="moveNum" aria-live="polite"></b>
        <button data-m-step="1" aria-label="本组下一次">${icon("right", 18)}</button>
      </div>
    </div>
    <p id="moveExplain"></p>
    <div class="moveBars" role="group" aria-label="选择本组记录，柱高为观测时长"></div>
    <div class="moveAxis"><span>观测时长 · 0 至 ${maxTime}&nbsp;ms</span><strong id="moveTime"></strong></div>
  </div>
  <div class="labLayout moveLayout">
    <section class="card" id="moveChart"></section>
    <section class="card"><div id="moveDetail"></div><button data-m-raw>${icon("report", 17)} 查看本次原始记录</button></section>
  </div>
  <div class="card labFoot"><div>${icon("info", 21)}</div>
  <div><b>如何理解这批数据</b><p>同一套隔离 HA 和虚拟网关交替换房。三个分组用于检验时序，不能推算真实家庭的故障率。</p></div></div>`
  const bars = $(".moveBars", root)
  let selected, group
  function choose(row) {
    if (!row) return
    if (row.order !== selected?.order) {
      group = rows.filter((r) => r.order === row.order)
      $$("[data-order]", root).forEach((el) =>
        el.setAttribute("aria-pressed", String(row.order === el.dataset.order)),
      )
      $("#moveExplain", root).textContent = orders[row.order][1]
      bars.innerHTML = group
        .map((r, k) => {
          const text = `本组 ${k + 1} · 第 ${rows.indexOf(r) + 1} 次换房 · ${esc(r.room)} · ${elapsed(r).toFixed(2)} ms`
          return `<button data-m-pick="${k}" title="${text}" aria-label="${text}"><i style="height:${(100 * elapsed(r)) / maxTime}%"></i><span>${k + 1}</span></button>`
        })
        .join("")
    }
    const k = group.indexOf(row),
      n = rows.indexOf(row) + 1
    selected = row
    history.replaceState(null, "", `#lab/cyd/moves/${n}`)
    $$("[data-m-pick]", root).forEach((el, i) => el.setAttribute("aria-pressed", String(i === k)))
    $$("[data-m-step]", root).forEach((el) => (el.disabled = !group[k + Number(el.dataset.mStep)]))
    $("#moveNum", root).textContent = `本组 ${k + 1} / ${group.length}`
    $("#moveTime", root).textContent = elapsed(row).toFixed(3) + " ms"
    $("#moveChart", root).innerHTML = timeline(row)
    $("#moveDetail", root).innerHTML = detail(row, n, report)
  }
  const token = location.hash.split("/")[3]
  choose((/^[1-9][0-9]{0,2}$/.test(token) && rows[Number(token) - 1]) || rows[0])
  return {
    listener(el) {
      const d = el.dataset
      if (d.exhibit) return navigate(d.exhibit)
      if (d.lab === "manifest") return sheet("换房复验来源", method(report))
      if (d.order) return choose(rows.filter((r) => r.order === d.order)[group.indexOf(selected)])
      if (d.mStep) return choose(group[group.indexOf(selected) + Number(d.mStep)])
      if (d.mPick !== undefined) return choose(group[Number(d.mPick)])
      if (d.mRaw !== undefined) return sheet("换房记录 · 以实验开始为零秒", jsonBlock(selected))
    },
    render() {},
  }
}
