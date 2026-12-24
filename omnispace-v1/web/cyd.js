import { $, $$, esc, icon, jsonBlock, request, sheet, toast } from "./common.js"
import { mountMoves } from "./moves.js"

const titles = {
  waiting: "等待房间配置",
  ready: "主卧就绪",
  led: "绿灯回报",
  ir: "红外发射",
  reconfiguring: "改到书房",
  moved: "书房就绪",
  returned: "移回主卧",
  invalid: "房间名过长",
  corrected: "恢复房间",
  timeout: "回执超时",
  late: "回执迟到",
  offline: "命令中途离线",
  online: "重新连接",
  old_session: "旧会话回执",
  stale: "静默过期",
  fresh: "恢复上报",
  broker_down: "MQTT 中断",
  broker_up: "MQTT 恢复",
  booting: "网关重启",
  booted: "网关重新就绪",
  retained: "HA 重启",
  restored: "新报告到达",
}
const keys = Object.keys(titles)
const quick = ["waiting", "ir", "reconfiguring", "timeout", "old_session", "stale", "broker_down", "retained"]
const actions = { green: "指示灯调绿", ir: "模拟红外发射", blue: "指示灯调蓝", slot: "选择空槽位 3" }
const outcomes = { completed: "收到回执", blocked: "已拦截", unknown: "结果未知" }
const lights = { off: "熄灭", green: "绿灯", blue: "蓝灯", unavailable: "不可用" }
const levels = {
  none: "没有记录",
  output_level_only: "输出电平",
  transmitted_only: "仅报发射",
  RESULT_UNKNOWN: "结果未知",
}
const sec = (t) => t.toFixed(3) + " 秒"
const btn = (name, text, attrs = "") => `<button data-cyd="${name}" ${attrs}>${text}</button>`
const selected = (is) => `aria-pressed="${is}"`
const at = (st) => st.readings.at(-1)
const count = (list, attr, value) => list.filter((row) => row[attr] === value).length

function explain(data) {
  const { label, states: s } = at(data),
    op = data.services.at(-1)
  if (s.status === "ROOM_TOO_LONG")
    return ["房间名超过 32 字节", "HA 保留原区域名。网关不能完整表示它，因此停用控制。", "warn"]
  if (s.online === "off") {
    if (label === "stale") {
      const last = data.trace?.findLast((e) => e.kind === "hello" || e.kind === "state")
      const detail = last ? `监测到静默 ${sec(at(data).t - last.t)}。` : ""
      return [
        "最近的状态已经过期",
        detail + "30 秒没有新的遥测后，网关不再满足在线条件。无法读取灯色时，不能判定灯已熄灭。",
        "warn",
      ]
    }
    if (label === "retained")
      return [
        "旧消息不能恢复控制",
        "HA 重启后只有之前保留的报告。需要新的现场报告和当前房间的配置确认。",
        "warn",
      ]
    return [
      label === "broker_down" ? "MQTT 连接中断" : "网关已离线",
      `${actions[op.op]}期间中断，服务返回结果未知。当前只能确认通信中断，无法断定操作失败。`,
      "warn",
    ]
  }
  if (s.ready === "off")
    return [
      "网关在线，控制尚未就绪",
      `HA 已收到报告。${label === "booting" ? "网关刚刚重启，需要新会话。" : "当前房间仍在等待配置确认。"}`,
      "warn",
    ]
  switch (label) {
    case "timeout":
      return [
        "已经超时，结果未知",
        `等待 ${sec(op.elapsed)} 后，HA 仍未收到有效回执。${data.trace ? "实验台保留了模拟发射和扣留回执的记录。" : "切到实验台可查看模拟端的记录。"}`,
        "warn",
      ]
    case "late":
      return [
        "迟到回执没有改写结果",
        "HA 收到更新的现场报告后仍显示结果未知。此前的红外请求没有再次提交。",
        "warn",
      ]
    case "online":
    case "old_session":
    case "fresh":
      return [
        "灯色可见，上次结果仍未知",
        `当前报告是${lights[s.led]}。${label === "old_session" ? "旧会话的回执无法确认新会话中的操作。" : "此刻的灯色不能补作上次命令的回执。"}`,
        "warn",
      ]
    case "broker_up":
      return [
        "连接恢复，不补发",
        `HA 当前读到槽位 ${esc(s.slot)}。之前切换槽位的请求仍记为结果未知。`,
        "warn",
      ]
    case "booted":
    case "restored":
      return [
        "完成新一轮握手",
        `当前指示灯${lights[s.led]}，槽位为 ${esc(s.slot)}。${label === "restored" ? "HA 的最近结果已重置，之前的实验记录仍可回查。" : "网关重新上报并确认了当前房间的配置。"}`,
        "ok",
      ]
    case "led":
      return ["仅确认模拟输出电平", "绿灯回报来自指示灯输出。没有独立光照测量，无法验证实际亮度。", "ok"]
    case "ir":
      return [
        "只确认模拟发射",
        "网关的回执是 transmitted_only。没有空调的模式、设定值或室温回报，设备反应仍未知。",
        "ok",
      ]
    default:
      return [
        `${esc(at(data).area)}已就绪`,
        label === "ready"
          ? "房间配置得到确认。刚才在等待阶段提交的请求已被拦截。"
          : "网关已重新确认当前区域。同一批实体保持原有身份，之前的操作没有再发。",
        "ok",
      ]
  }
}

// A schematic of HA's last reading, never a photograph or a live device view.
function board(s) {
  const available = s.led !== "unavailable",
    color = { green: "#55e993", blue: "#6bb8ff", off: "#314b4d", unavailable: "#74918f" }[s.led]
  const slot = s.slot && s.slot !== "unavailable" ? "0" + esc(s.slot) : "—"
  const line = (y, label, value, lit = false) =>
    `<text x="40" y="${y}" fill="#a3bab5">${label}</text><text x="162" y="${y}" text-anchor="end" fill="${lit ? "#70eabc" : "#ecf7ee"}">${value}</text>`
  const pins = Array.from(
    { length: 9 },
    (_, i) =>
      `<g transform="translate(${28 + 10 * i} 214)"><rect x="-2.8" width="6" height="7" rx="1" fill="#2e403c"/><circle cx=".2" cy="3" r="1.7" fill="#dfc781"/></g>`,
  ).join("")
  return `<svg class="cydBoard" aria-hidden="true" viewBox="0 0 202 239" xmlns="http://www.w3.org/2000/svg">
 <rect x="6" y="5" width="190" height="230" rx="12" fill="#976e27"/>
 <rect x="6" y="3" width="190" height="229" rx="12" fill="#e6b553"/>
 <path d="M11 22v32l6 6v39m-6 42v50l10 10v14m169-184v39l-6 7v47m6 15v51l-11 12v16M33 9h51l6 5h26l6-5h44" fill="none" stroke="#f9d47c" stroke-width="2"/>
 ${[
   [16, 14],
   [186, 14],
   [16, 222],
   [186, 222],
 ]
   .map(
     ([x, y]) =>
       `<circle cx="${x}" cy="${y}" r="5.8" fill="#ffe5b5"/><circle cx="${x}" cy="${y}" r="3.5" fill="#63502d"/>`,
   )
   .join("")}
 <rect x="21" y="18" width="160" height="188" rx="8" fill="#152022"/>
 <rect x="27" y="24" width="148" height="176" rx="4" fill="#142d30" stroke="#384549"/>
 <g font-family="ui-monospace, monospace" font-size="11" font-weight="600">
 <text x="40" y="49" font-size="15" fill="#fff">OmniSpace CYD</text>
 <text x="40" y="65" font-size="9.5" fill="#95b8b1">ROOM GATEWAY</text>
 <path d="M40 78h122M40 156h122" stroke="#406163"/>
 ${line(99, "HA", s.online === "on" ? "ONLINE" : "OFFLINE", s.online === "on")}
 ${line(121, "CONTROL", s.ready === "on" ? "READY" : "WAIT", s.ready === "on")}
 ${line(143, "IR SLOT", slot)}
 <text x="40" y="181" fill="#a3bab5">LED</text>
 <text x="144" y="181" text-anchor="end" fill="#eaf5f2">${available ? s.led.toUpperCase() : "N/A"}</text>
 <circle cx="157" cy="177" r="9" fill="${color}" opacity=".23"/><circle cx="157" cy="177" r="5" fill="${color}" stroke="#b8d6cf"/>
 </g>${pins}<rect x="129" y="212" width="21" height="11" fill="#fbf6de" rx="2"/><path d="M133 216h13m-13 3h13" stroke="#a38a5d" stroke-width="1.5"/>
 <rect x="157" y="211" width="14" height="13" rx="2" fill="#ad975f"/><circle cx="164" cy="217" r="4" fill="#433d2e"/>
 </svg>`
}
function monitor(data) {
  const row = at(data),
    s = row.states
  const readout = (name, text, plain, focus = false) =>
    `<button data-cyd="read"><span>${icon(name, 16)}${text}</span><b class="${focus ? "cydOn" : ""}">${plain}</b></button>`
  const [title, detail, kind] = explain(data)
  return `<section class="card cydMonitor">
   <div class="cydHead"><h2>${titles[row.label]}</h2><small>${icon("clock", 15)} +${sec(row.t)}</small></div>
   <div class="cydDevice">
     <figure>${board(s)}<figcaption>HA 读数示意</figcaption></figure>
     <div class="cydFacts">
     ${readout("pin", "HA 区域", row.label === "invalid" ? "33 字节" : esc(row.area))}
     ${readout("signal", "连接", s.online === "on" ? "在线" : "离线", s.online === "on")}
     ${readout("shield", "控制接口", s.ready === "on" ? "已就绪" : "未就绪", s.ready === "on")}
     ${readout("bulb", "指示灯", lights[s.led])}
     ${readout("stage", "红外槽位", s.slot === "unavailable" || s.slot == null ? "不可用" : "槽位 " + esc(s.slot))}
     ${readout("wave", "最近命令", levels[s.result])}
     </div>
   </div>
   <div class="cydConclusion ${kind}" role="status"><b>${icon(kind === "ok" ? "check" : "info", 18)}${title}</b><p>${detail}</p></div>
   <div class="cydBottom"><small>${row.registry} 个注册实体 · 只读采样</small>${btn("read", "查看读数 " + icon("right", 16))}</div></section>`
}

function lanes(data) {
  const lane = (key, title) =>
    `<div class="cydLane"><small>${title}</small><span aria-label="${title}，按检查点排列">${keys
      .map((_, i) => {
        const r = data.readings[i]
        if (!r) return "<i></i>"
        const yes = r.states[key] === "on"
        const alt = key === "online" ? (yes ? "在线" : "离线") : yes ? "就绪" : "未就绪"
        const hint = i + 1 + " · " + titles[r.label] + " · " + alt
        return `<i class="${yes ? "cydTrue" : "cydFalse"}${i === data.step ? " active" : ""}" title="${hint}" aria-label="${hint}"></i>`
      })
      .join("")}</span></div>`
  return `<div class="cydLanes">${lane("online", "在线")}${lane("ready", "就绪")}
 <div class="cydLegend"><small><i class="cydTrue"></i>是</small><small><i class="cydFalse"></i>否</small><small><i></i>未到</small><small>按步骤等距排列</small></div></div>`
}
const ops = { set_indicator: "指示灯", "ir.send_parsed": "模拟红外", "ir.slot.select": "选择槽位" }
function commandList(trace) {
  return trace
    .filter((x) => x.kind === "cmd")
    .map((cmd) => {
      const replies = trace.filter((x) => x.kind === "ack" && x.command === cmd.command)
      const first = replies[0],
        last = replies.at(-1)
      const receipt = !last ? "暂无回执" : last.release ? "已迟发" : last.held ? "已扣留" : "已发出"
      const label = first ? levels[first.level] : "尚无结果"
      return { cmd, replies, receipt, label }
    })
}

function activity(data) {
  const st = data.services,
    bench = data.view === "bench"
  const wires = bench ? commandList(data.trace) : []
  const items = bench ? wires : st
  const stats = bench
    ? [
        ["收到命令", wires.length],
        ["灯输出次数", data.trace.findLast((e) => e.kind === "ack")?.leds ?? 0],
        ["模拟发射", data.trace.findLast((e) => e.kind === "ack")?.ir ?? 0],
      ]
    : [
        ["服务请求", st.length],
        ["已拦截", count(st, "outcome", "blocked")],
        ["结果未知", count(st, "outcome", "unknown")],
      ]
  const rows = items
    .map((row, i) => {
      const [name, t, what, status, tone] = bench
        ? [
            ops[row.cmd.action],
            row.cmd.t,
            row.label,
            "回执" + row.receipt,
            row.replies[0]?.held ? "warn" : "",
          ]
        : [
            actions[row.op],
            row.t,
            "用时 " + sec(row.elapsed),
            outcomes[row.outcome],
            row.outcome === "unknown" ? "warn" : row.outcome === "blocked" ? "quiet" : "",
          ]
      return `<button data-cyd-item="${i}"><small>+${t.toFixed(3)}</small><span><b>${name}</b><small>${what}</small></span><strong class="${tone}">${status}</strong>${icon("right", 15)}</button>`
    })
    .reverse()
  let note = bench
    ? "实验台可看到固件生成的回执。扣留期间 HA 无法读取它。"
    : "显示 HA 服务的返回结果。已拦截的请求没有发到 MQTT。"
  if (bench && data.trace.some((e) => e.kind === "reboot"))
    note = "输出按实验全程累计。网关重启后没有收到新命令。"
  return `<section class="card cydEvidence">
 <div class="cydHead"><h2>${bench ? "模拟端记录" : "服务记录"}</h2>
 <div class="cydToggle">${btn("ha", "HA 所见", selected(!bench))}${btn("bench", "实验台", selected(bench))}</div></div>
 <div class="cydStats">${stats.map(([k, v]) => `<div><small>${k}</small><b>${v}</b></div>`).join("")}</div>
 <p class="cydHint">${note}</p>
 <div class="cydRows">${rows.length ? rows.slice(0, 3).join("") : `<p>${icon("clock", 22)}目前没有${bench ? "接收到的设备命令" : "服务请求"}</p>`}</div>
 <div class="cydBottom"><small>${items.length > 3 ? "最近 3 条，按时间倒序" : "按记录时间倒序"}</small>
 ${btn("log", "查看记录 " + icon("right", 16))}</div>
 </section>`
}

function detail(data, i) {
  if (data.view === "bench") {
    const row = commandList(data.trace)[i]
    return sheet(
      "命令 " + row.cmd.command + " · " + ops[row.cmd.action],
      `<p>回执${row.receipt}。${row.label}。下方是虚拟固件侧记录，不能确认物理结果。会话与命令均已替换为本次实验内的顺序号。</p>
    <h3>收到命令</h3>${jsonBlock(row.cmd)}<h3>生成与放行回执</h3>${jsonBlock(row.replies)}`,
    )
  }
  const e = data.services[i]
  const body =
    e.outcome === "blocked"
      ? "试验中的网关没有就绪，服务拒绝请求。"
      : e.outcome === "completed"
        ? "服务收到模拟网关的确认。实际设备的响应仍需独立观测。"
        : "服务没有获得有效确认。没有据此补发请求。"
  return sheet(actions[e.op] + " · " + outcomes[e.outcome], `<p>${body}</p>${jsonBlock(e)}`)
}
function method(report) {
  return `<p>临时 HA Core ${esc(report.core)} 加载全域智联集成 0.3.3。绑定、区域变更和断开重连使用本机 MQTT。状态来自独立的只读账号，实验服务由临时管理端发起。</p>
  <h3>模拟边界</h3><p>直接编译 CYD 的消息、会话和红外分派源码，板载输入输出由进程模拟。图中屏幕根据 HA 可见状态绘制。没有连接实际网关、空调或发光元件。</p>
  <h3>如何复核</h3><p>切到「回执超时」，比较 HA 所见和实验台，再往后走一步。计时从启动实验仪器开始，位置按检查顺序排列。实验台里的被扣留回执不属于 HA 观测。</p>
  <h3>版本与来源</h3>${jsonBlock(report)}`
}

export async function mountGateway(root, report, header) {
  const navigate = (k) => {
    location.hash = k === "air" ? "#lab" : "#lab/" + k
  }
  if (location.hash.split("/")[2] === "moves") return mountMoves(root, header, navigate)
  if (!report?.available || report.steps !== keys.length) {
    root.innerHTML = header + '<p class="card">本地网关记录缺失或校验未通过。其他实验仍可使用。</p>'
    return {
      listener(el) {
        if (el.dataset.exhibit) navigate(el.dataset.exhibit)
        else if (el.dataset.lab) toast("无法读取实验记录")
      },
      render() {},
    }
  }
  const max = keys.length - 1
  root.innerHTML =
    header +
    `<div class="coreControl cydControl">
   <div class="labCases">${quick.map((k) => `<button data-cyd-jump="${keys.indexOf(k)}">${titles[k]}</button>`).join("")}</div>
   <label class="coreSelector">共 ${keys.length} 步<select id="cydPick" aria-label="选择网关检查点">
   ${keys.map((k, i) => `<option value="${i}">${i + 1} · ${titles[k]}</option>`).join("")}</select></label>
 </div>
 <div class="card cydTrack">
 <div class="cydControls">
 ${btn("prev", icon("left", 17) + "上一步")}
 <label><strong id="cydNum"></strong><input id="cydSlide" type="range" min="0" max="${max}" step="1" value="0" aria-label="网关回放位置"></label>
 ${btn("next", "下一步" + icon("right", 17), 'class="primary"')}
 </div>
 <div class="cydChart"></div>
 </div>
 <div class="cydLayout"></div>
 <div class="card labFoot"><div>${icon("history", 22)}</div>
 <div><b>换房时，两边谁先知道？</b><p>单独复验三种时序，查看等待配置期间的指令去了哪里。</p></div>
 <a class="coreLink" href="#lab/cyd/moves">查看换房复验 ${icon("right", 16)}</a></div>
 <div class="card labFoot"><div>${icon("signal", 22)}</div>
 <div><b>CYD 网关 · 临时 HA 与虚拟固件</b><p>只回放本地隔离实验。没有连接实物，也没有空调的独立回报。</p></div>
 <a class="coreLink" href="#lab/bed/gateway">对照卧室红外回报 ${icon("right", 16)}</a></div>`
  const slider = $("#cydSlide", root),
    pick = $("#cydPick", root),
    box = $(".cydLayout", root)
  let data,
    seq = 0,
    disposed = false,
    wanted
  function draw() {
    const { step } = data,
      label = titles[at(data).label]
    const old = document.activeElement,
      focus = box.contains(old) ? old.dataset : {}
    slider.value = pick.value = step
    slider.setAttribute("aria-valuetext", step + 1 + " · " + label)
    $("#cydNum", root).textContent = step + 1 + " / " + keys.length
    $("[data-cyd=prev]", root).disabled = step === 0
    $("[data-cyd=next]", root).disabled = step === max
    $$(".cydControl [data-cyd-jump]", root).forEach((el) =>
      el.setAttribute("aria-pressed", String(+el.dataset.cydJump === step)),
    )
    $(".cydChart", root).innerHTML = lanes(data)
    box.innerHTML = monitor(data) + activity(data)
    if (focus.cyd) $(`[data-cyd="${focus.cyd}"]`, box)?.focus({ preventScroll: true })
  }
  async function jump(step, view = wanted.view) {
    step = Math.min(max, Math.max(0, step))
    const id = ++seq
    wanted = { step, view }
    try {
      const reply = await request(`lab/cyd/${view}/${step}`)
      if (disposed || !root.isConnected || id !== seq) return
      if (reply.readings.at(-1).label !== keys[step]) throw Error("网关记录顺序与界面不一致")
      data = reply
      window.history.replaceState(null, "", `#lab/cyd/${step + 1}${view === "bench" ? "/bench" : ""}`)
      draw()
    } catch (e) {
      if (disposed || !root.isConnected || id !== seq) return
      if (!data) throw e
      wanted = { view: data.view, step: data.step }
      draw()
      toast(e.message)
    }
  }
  function listener(el) {
    const d = el.dataset
    if (d.exhibit) return d.exhibit !== "cyd" ? navigate(d.exhibit) : undefined
    if (d.lab === "manifest") return sheet("隔离网关实验", method(report))
    if (d.cydJump !== undefined) return jump(+d.cydJump)
    if (d.cydItem !== undefined) return detail(data, +d.cydItem)
    switch (d.cyd) {
      case "prev":
        return jump(wanted.step - 1)
      case "next":
        return jump(wanted.step + 1)
      case "ha":
      case "bench":
        return jump(wanted.step, d.cyd)
      case "read":
        return sheet(
          "当前的 HA 读数",
          `<p>只读账号读取白名单内的状态，区域与注册身份由实验进程另行校验。设备在线和控制就绪不能代替用户授权。</p>${jsonBlock(at(data))}`,
        )
      case "log":
        return sheet(
          "截至当前的" + (data.view === "ha" ? "服务记录" : "实验台记录"),
          `<p>只显示当前步骤及以前的记录。时间以实验开始后的秒数表示。未收集真实家庭数据。</p>${jsonBlock(data.trace ?? data.services)}`,
        )
    }
  }
  const [, , step, view] = location.hash.split("/")
  await jump(
    /^[1-9][0-9]?$/.test(step) && +step <= keys.length ? +step - 1 : keys.indexOf("ir"),
    view === "bench" ? "bench" : "ha",
  )
  return {
    listener,
    change(el) {
      if (el === slider || el === pick) return jump(Number(el.value))
    },
    render() {
      if (data) draw()
    },
    dispose() {
      disposed = true
      seq++
    },
  }
}
