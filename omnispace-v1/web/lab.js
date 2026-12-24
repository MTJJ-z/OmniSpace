import { $, esc, icon, sheet, jsonBlock, request, toast } from "./common.js"
import { mountBed } from "./corebed.js"
import { mountGateway } from "./cyd.js"

const names = {
  dry: "正常闭环",
  delay: "延迟回报",
  silent: "设备静默",
  offline: "设备离线",
  missing: "探头缺测",
}
const channels = { humidity: "sensor.air_humidity", mist: "switch.air_mist", power: "sensor.air_mist_power" }
const field = { [channels.humidity]: "客厅湿度", [channels.mist]: "开关状态", [channels.power]: "功率" }
const reason = {
  unique: "唯一匹配",
  no_light: "桌上无灯",
  ambiguous: "两盏灯",
  unavailable: "灯具离线",
  unbound_room: "未绑定房间",
  stale_observation: "旧温度来源",
  wrong_area: "其他区域",
  missing_temperature: "读数缺失",
}
const desc = {
  unique: "唯一在茶几上且在线的灯符合条件。",
  no_light: "两盏灯都不在茶几上。没有用同房间的灯来替代。",
  ambiguous: "两盏灯都在茶几上。当前规则要求唯一匹配，保留原状。",
  unavailable: "茶几上的灯已离线。没有向备用灯转发。",
  unbound_room: "空间房间没有绑定到这个 HA 区域。关系无法核实。",
}
const fmt = (t) => t.toFixed(2) + " 秒"
const pointTime = (t) => new Date(1000 * t).toISOString().slice(11, 23)
const read = (row, id) =>
  row.readings[channels[id]]?.validity === "valid" ? row.readings[channels[id]].value : null
const show = (value, unit) =>
  value == null ? "未知" : typeof value === "boolean" ? (value ? "开" : "关") : value + unit
const action = (v) => (v === "ON" ? "开机" : "关机")
const cards = (name, text, value, sub = "") =>
  `<div><small>${icon(name, 16)}${text}</small><b>${value}</b>${sub ? `<small>${sub}</small>` : ""}</div>`
const button = (id, label, attr = "") => `<button data-lab="${id}" ${attr}>${label}</button>`

function powerAfterCommand(data) {
  const cmd = data.commands.at(-1)
  if (!cmd) return true
  const id = data.rows.at(-1).readings[channels.power].event
  return data.rows.some((row) =>
    row.events.some((e) => e.event === id && e.observed != null && e.observed > cmd.time),
  )
}

function resolve(data, last) {
  const row = data.rows.at(-1),
    mist = read(row, "mist"),
    hum = read(row, "humidity"),
    power = read(row, "power")
  const cmd = data.commands.at(-1),
    reply = row.reply
  if (hum === null) return ["湿度未知", "没有可靠湿度，无法判断是否达到开机条件。", "unknown"]
  if (mist === null) return ["开关不可用", "实体当前不可用。较低的湿度也无法补上这条证据。", "unknown"]
  if (!cmd)
    return hum < 40
      ? ["尚未看到命令", "湿度已低于 40%，这一步只能看到探头读数。", "pending"]
      : ["正在观测", "湿度从 40% 或以上降到 40% 以下，且开关已关闭时，规则才会尝试开机。", "pending"]
  if (!reply)
    return last
      ? [
          "结果未知",
          `${action(cmd.value)}命令发出后观察了 ${fmt(row.at - cmd.time)}。开关没有新回报，旧状态不能证明命令失败。没有重试。`,
          "unknown",
        ]
      : ["等待设备回报", `已记录${action(cmd.value)}命令。此刻尚未收到与它相符的新开关回报。`, "pending"]
  const on = cmd.value === "ON"
  const wait = reply.observed - cmd.time
  if (!powerAfterCommand(data) || power === null || power !== (on ? 25 : 0))
    return [on ? "开关已报开" : "开关已报关", "功率尚未给出对应的新读数。两路证据分开看。", "pending"]
  return on
    ? [
        "加湿器已开启",
        `模拟开关在 ${fmt(wait)} 后回报。${hum > 55 ? "湿度已超过 55%，还要等关机命令。" : "湿度超过 55% 才触发关机，等于 55% 时保持。"}`,
        "ok",
      ]
    : ["加湿器已关闭", `湿度到达 ${hum}% 后收到关机命令，开关随后报关，模拟功率回落至 0 W。`, "ok"]
}

// Horizontal segments hold only the last committed measurement. A missing value breaks the line.
function chart(data, compact) {
  const rows = data.rows,
    end = rows.at(-1),
    w = compact ? 350 : 720,
    h = compact ? 208 : 222,
    x0 = 39,
    x1 = w - 18,
    max = Math.max(5, Math.ceil(end.elapsed / 5) * 5),
    x = (t) => x0 + ((x1 - x0) * t) / max,
    y = (v) => 20 + ((60 - v) * (h - 91)) / 25
  let path = "",
    bands = "",
    hasCommand = false,
    previous = null,
    marks = "",
    labels = "",
    cmds = "",
    dots = ""
  const ticks =
    max === 15
      ? [0, 5, 10, 15]
      : Array.from({ length: max === 5 ? 6 : 5 }, (_, i) => (max === 5 ? i : (max * i) / 4))
  for (const v of [60, 55, 50, 40, 35]) {
    const line = y(v),
      thr = [40, 55].includes(v)
    labels += `<text x="1" y="${line + 4}" fill="${thr ? "#885222" : "#647871"}">${v}%</text><path d="M${x0} ${line}H${x1}" stroke="${thr ? "#d5aa76" : "#d8e5df"}" ${thr ? 'stroke-dasharray="4 5"' : ""}/>`
  }
  for (const t of ticks)
    labels += `<text x="${x(t)}" y="${h - 6}" text-anchor="middle" fill="#60766e">${Number(t.toFixed(2))}s</text>`
  for (const [i, r] of rows.entries()) {
    const value = read(r, "humidity"),
      xx = x(r.elapsed),
      cur = y(value ?? 35)
    if (previous !== null) path += `H${xx}`
    if (value !== null && value !== previous) {
      path += (previous === null ? "M" + xx + " " : "V") + cur
      dots += `<circle cx="${xx}" cy="${cur}" r="3.4" fill="#106859" stroke="white" stroke-width="1.5"/>`
    }
    previous = value
    if (r.command) {
      hasCommand = true
      const on = r.command.value === "ON",
        text = on ? "开机" : "关机",
        cy = on ? h - 57 : 9
      const align = xx > x1 - 50 ? -1 : 1
      cmds += `<path d="M${xx} 17V${h - 32}" stroke="#a75c25" stroke-dasharray="3 3"/>
    <path fill="#a75c25" d="M${xx - 5} ${cy}l5 -5 5 5 -5 5z"/>
    <text x="${xx + align * 9}" y="${cy + 4}" fill="#944b17" text-anchor="${align > 0 ? "start" : "end"}">${text}</text>`
    }
    if (i < rows.length - 1) {
      const next = x(rows[i + 1].elapsed),
        v = hasCommand && !r.reply ? null : read(r, "mist")
      bands += `<rect x="${xx}" y="${h - 43}" width="${Math.max(0, next - xx)}" height="8" fill="${v === null ? "url(#labGap)" : v ? "#247c71" : "#c6d4cd"}"/>`
    }
  }
  if (previous !== null)
    marks = `<circle cx="${x(end.elapsed)}" cy="${y(previous)}" r="9" fill="#0e856e" opacity=".16"/><circle cx="${x(end.elapsed)}" cy="${y(previous)}" r="5" stroke="white" stroke-width="2" fill="#106859"/>`
  return `<svg class="labChart" role="img" aria-label="截至当前步的湿度阶梯线、命令和开关回报。下方可逐条查看。" viewBox="0 0 ${w} ${h}">
 <defs><pattern id="labGap" width="5" height="5" patternUnits="userSpaceOnUse"><path d="m0 5 5-5" stroke="#aa7750"/></pattern></defs>
 <rect x="${x0}" width="${x1 - x0}" y="${y(55)}" height="${y(40) - y(55)}" fill="#f1f7f1"/>
 ${labels}<text x="1" y="${h - 35}" fill="#60766e">开关</text>
 <path d="M${x0} ${h - 39}H${x1}" stroke="#eef2ef" stroke-width="8"/>
 ${bands}<path d="${path}" stroke="#107262" stroke-width="2.3" fill="none" stroke-linejoin="round"/>
 ${dots}${marks}${cmds}</svg>`
}

function changed(row) {
  if (row.command) return "命令 · " + action(row.command.value)
  if (row.events.length === 0) return "观察窗口结束"
  if (row.events.every((e) => e.baseline)) return "对齐三个初始读数"
  return row.events
    .map(
      (e) =>
        field[e.entity] +
        " " +
        (e.state === "unavailable"
          ? "不可用"
          : e.state === "unknown"
            ? "未知"
            : e.state === "on"
              ? "开"
              : e.state === "off"
                ? "关"
                : e.state + (e.entity === channels.humidity ? "%" : " W")),
    )
    .join(" · ")
}

function history(data) {
  return `<div class="labHistory">${data.rows
    .map(
      (row, i) =>
        `<button data-jump="${i}" ${data.step === i ? 'aria-current="step"' : ""}><span>+${row.elapsed.toFixed(2)} s</span>${icon(row.command ? "send" : row.reply && row.events.some((e) => e.entity === channels.mist) ? "check" : row.events.length ? "wave" : "clock", 17)}<b>${esc(changed(row))}</b>${icon("right", 15)}</button>`,
    )
    .reverse()
    .join("")}</div>`
}

function summary(data, size, compact) {
  const step = data.step,
    row = data.rows.at(-1),
    last = step === size - 1,
    [label, text, status] = resolve(data, last)
  const command = data.commands.at(-1)
  const switchNote = command && !row.reply && read(row, "mist") !== null ? "上次开关" : "开关"
  const powerNote = !powerAfterCommand(data) && read(row, "power") !== null ? "上次功率" : "功率"
  return `<article class="card labPlot">
 <div class="row"><h2>客厅加湿</h2><span class="labClock">${icon("clock", 16)}+${fmt(row.elapsed)}</span></div>
 <div class="labStats">
 ${cards("droplet", "湿度", show(read(row, "humidity"), "%"))}
 ${cards("signal", switchNote, show(read(row, "mist"), ""))}
 ${cards("wave", powerNote, show(read(row, "power"), " W"))}
 ${cards("send", "命令", data.commands.length + " 次")}
 </div>
 <div class="labChartWrap">${chart(data, compact)}</div>
 <div class="labKeys"><span>客厅湿度</span><span>发令</span><span>已开</span><span>已关</span><span>未知</span></div>
 <div class="labShort ${status}">${icon("info", 15)}${label} <span>${esc(changed(row))}</span></div>
 <div class="labSeek">
 <label for="labSlide">第 ${step + 1} / ${size} 步</label>
 <input id="labSlide" type="range" min="0" max="${size - 1}" value="${step}" aria-label="加湿回放时点" aria-valuetext="第 ${step + 1} 步 · ${esc(changed(row))}"/>
 </div>
 <div class="labTransport">
 ${button("start", icon("reset", 16) + "起点", !step ? "disabled" : "")}
 ${button("back", icon("left", 17) + "上一步", !step ? "disabled" : "")}
 ${button("next", "下一步" + icon("right", 17), `class="primary" ${last ? "disabled" : ""}`)}
 ${button("end", "末步" + icon("next", 16), last ? "disabled" : "")}
 </div>
 </article>
 <article class="card labDetail">
 <div class="row"><h2>此刻的证据</h2>${button("raw", icon("graph", 16) + "原始值", 'class="labLight"')}</div>
 <div class="labInterpret ${status}" role="status"><h3>${icon(status === "ok" ? "check" : status === "pending" ? "clock" : "info", 18)}${label}</h3><p>${text}</p></div>
 <div class="row labSub"><b>已发生</b><small>${data.count} 条观测 · 倒序</small></div>${history(data)}
 <p class="muted">点记录可回到当时。开关和功率均由隔离的虚拟设备回报。</p>
 </article>`
}

function evidence(data) {
  const row = data.rows.at(-1),
    events = data.rows.flatMap((t) => t.events)
  return `<p>回放时钟以首个快照为零点。以下是 UTC，精确到毫秒。观测发生在模拟发布者，状态变化由 HA 记录，接收与可见时间取自采集进程。</p>
 <h3>当前快照</h3><p class="muted">${esc(row.id)} · 日志游标 ${row.mark} · ${pointTime(row.at)}</p>
 ${Object.entries(row.readings)
   .map(([addr, item]) => {
     const sample = events.find((e) => e.event === item.event)
     return `<h3>${esc(field[addr])} · ${esc(sample?.state ?? "未知")}</h3><p>${esc(addr)}</p>${
       sample
         ? `<div class="labTimes">${Object.entries({
             observed: "虚拟采样",
             occurred: "HA 变化",
             received: "采集收到",
             available: "提交可见",
           })
             .map(
               ([key, name]) =>
                 `<span>${name}<b>${sample[key] == null ? "未知" : pointTime(sample[key])}</b></span>`,
             )
             .join("")}</div>`
         : ""
     }`
   })
   .join("")}
 <p>仿真 MQTT 命令由实验台单独记录，不作为传感器输入。下方只含当前时点及以前的证据。</p>
 <details><summary>当前决策与事件</summary>${jsonBlock({ cut: row, commands: data.commands, events })}</details>`
}

function angle(rad) {
  return (180 * rad) / Math.PI
}
function diagram(row) {
  const [a, b] = row.table.xz
  const [width, height] = row.table.size
  // Top view in the actual table frame. Wires do not imply device feedback.
  const scale = 195,
    cx = 166,
    cy = 132
  const lamp = (x, y, id) => {
    const on = row.delivery?.entity === id
    const offline = row.reason === "unavailable"
    return `<g transform="translate(${x} ${y})">
  ${on ? '<circle r="48" fill="url(#glow)"/>' : ""}
  <circle r="16" fill="${offline ? "#d2d4cf" : on ? "#f1bf6f" : "#f9fcf8"}" stroke="#6d806e" stroke-width="1"/>
  <circle r="10" stroke="#9c855d" stroke-width="1" fill="${on ? "#fff2b9" : "#eef1e7"}"/>
  <circle r="3" fill="#735938"/>
  ${offline ? '<path d="M-12 -12 12 12" stroke="#9e563a" stroke-width="3"/>' : ""}
  <text text-anchor="middle" font-size="13" y="32" fill="#22473e">${id === "light.qyzl_desk" ? "原灯" : "替换灯"}</text></g>`
  }
  return `<svg class="labDiagram" role="img" aria-label="同一张茶几上的灯具。${desc[row.reason]}" viewBox="0 0 332 262">
 <defs>
  <radialGradient id="glow"><stop stop-color="#fffbb7"/><stop stop-color="#ffe88b" offset=".35"/><stop stop-color="#fff1b4" stop-opacity="0" offset="1"/></radialGradient>
  <linearGradient id="timber" x2="100%" y2="90%"><stop stop-color="#f7e5cb"/><stop stop-color="#deb995" offset="1"/></linearGradient>
  <pattern id="fine" width="19" height="19" patternUnits="userSpaceOnUse"><circle r=".8" cx="5" cy="5" fill="#a0bca8" opacity=".66"/></pattern>
 </defs>
 <rect width="332" height="262" rx="14" fill="url(#fine)"/>
 <g transform="translate(${cx} ${cy}) rotate(${-angle(row.table.yaw)})">
 <ellipse rx="${width * 0.5 * scale + 4}" ry="${height * 0.5 * scale + 4}" cy="4" fill="#395547" opacity=".12"/>
 <ellipse rx="${width * 0.5 * scale}" ry="${height * 0.5 * scale}" fill="url(#timber)" stroke="#b99371" stroke-width="1.4"/>
 <ellipse rx="${width * 0.5 * scale - 5}" ry="${height * 0.5 * scale - 5}" stroke="#fffaf3" stroke-opacity=".45" fill="none"/>
 </g>${row.lights.map((v) => lamp(cx + (v.xz[0] - a) * scale, cy + (v.xz[1] - b) * scale, v.id)).join("")}
 </svg>`
}

const titles = ["原始配置", "换灯换探头", "没有灯", "两盏灯", "灯离线", "解除绑定", "恢复绑定", "重启后"]
function tableRun(table, n) {
  const row = table.rows[n],
    ok = !!row.delivery
  const delay = ok
    ? Math.round(Date.parse(row.delivery.reported_at) - Date.parse(row.delivery.sent_at))
    : null
  return `<article class="card labRel">
 <div class="row"><h2>茶几上的灯</h2><small>实验 ${n + 1} / ${table.rows.length}</small></div>
 <div class="labDiagramGrid">
 <div class="labDrawing">${diagram(row)}<span>桌面俯视 · ${Math.round(angle(row.table.yaw))}°</span></div>
 <div class="labSteps">
 <div><small>1 · 客厅温度越过 26 ℃</small><b>${row.before} ℃ → ${row.after} ℃</b><code>${esc(row.source)}</code></div>
 <div><small>2 · 通过摆放关系查找</small><b>${esc(reason[row.reason])}</b><code>${esc(row.table.id)}</code></div>
 <div><small>3 · 虚拟设备反馈</small><b>${ok ? "先关 → 回报开" : "未发令"}</b>${ok ? `<code>${esc(row.delivery.entity)}</code><small>命令至回报约 ${delay} ms</small>` : ""}</div>
 </div></div>
 <div class="labInterpret ${ok ? "ok" : "unknown"}"><h3>${icon(ok ? "check" : "info", 18)}${ok ? "只向匹配灯发令一次" : "保持原状"}</h3>
 <p>${desc[row.reason]}${row.boot > 1 ? "重启后没有补发旧命令，新的 23 → 29 ℃ 变化才触发本次动作。" : ""}</p></div>
 <div class="row labMeta"><small>room:living ↔ ${esc(row.area || "未绑定")} · 第 ${row.boot} 次启动</small>${button("relation", icon("graph", 16) + "看记录", 'class="labLight"')}</div>
 </article><article class="card labRuns"><div class="row"><h2>选择一轮</h2><small>${table.commands} 次发令</small></div>
 <div class="labRounds">${table.rows.map((r, i) => `<button data-run="${i}" aria-pressed="${i === n}"><small>0${i + 1}</small>${titles[i]}<span>${r.delivery ? (r.delivery.entity === "light.qyzl_desk" ? "原灯" : "替换灯") : "未发令"}</span>${icon("right", 16)}</button>`).join("")}</div>
 <p class="muted">每轮都用同一份规则。改变传感器来源、灯与茶几的关系或区域绑定，观察实际结果。</p>
 </article>`
}

function manifest(r) {
  const c = r.collector,
    a = r.air
  return `<h3>实验来源</h3><p>真实运行的 Home Assistant Core ${esc(r.core)}。临时本机 MQTT 连接软件模拟器。回放只读已记录的实验，不连接任何运行中的 HA 或家庭设备。</p>
 <h3>采集边界</h3><p>本轮用 ${esc(c.collector_role)} 账号订阅 ${c.bindings.length} 个状态。${r.totals.events} 条观测，${r.totals.cuts} 个冻结时点。逐条重送后，拦下 ${r.totals.discarded} 条重复记录。采集器发令 ${c.collector_writes} 次。命令来自 HA 实验规则，由模拟器独立记录。</p>
 <p>这里的时间来自单机时钟。1 秒模拟 1 分钟，额外开销计入实测。基线的浏览器试验采用 ${a.browser_seconds_per_minute} 秒模拟 1 分钟。两轮的规则文件校验值相同。</p>
 <h3>运行限制</h3><p>只允许本机访问，禁网时可选组件报告错误。回放不代表空调或加湿器的实物效果。</p>
 <details><summary>查看设备、角色与组件记录</summary>${jsonBlock(c)}</details>
 <h3>源文件 SHA-256</h3><p>前两个是原基线报告，第三个是只读订阅实验。命令见项目内的隔离复验说明。</p>${jsonBlock(r.sources)}`
}

function footer(r, tab) {
  const t = r.table
  return `<div class="card labFoot"><div>${icon(tab === "air" ? "shield" : "graph", 21)}</div><div>
 ${
   tab === "air"
     ? `<b>来自 HA 订阅的 ${r.totals.events} 条观测</b><p>三个通道只读采集，命令来自独立实验记录。原基线重启时保持了设备身份与位置，旧命令重放 ${r.air.restart_commands} 次。</p>`
     : `<b>同一份规则 · 运行前后校验一致</b><p>另外拦下${t.rejected.map((k) => reason[k]).join("、")}。茶几没有控制实体，设备通过摆放关系和区域绑定查找。</p>`
 }
 </div>${button("rule", icon("eye", 17) + "核对证据")}</div>`
}

function header(r, tab) {
  const tabs = {
    air: ["加湿闭环", "droplet"],
    table: ["茶几换灯", "bulb"],
    bed: ["卧室制热", "air"],
    cyd: ["网关回执", "signal"],
    signals: ["浴室信号", "wave"],
    types: ["字段复核", "graph"],
  }
  return `<div class="title"><div><h1>隔离实验</h1><p>HA Core ${esc(r.core)} · 虚拟设备 · 只读回放</p></div>
   ${button("manifest", icon("shield", 17) + "实验来源")}</div>
   <div class="labTabs">${Object.entries(tabs)
     .map(
       ([k, [v, ic]]) =>
         `<button data-exhibit="${k}" aria-pressed="${k === tab}">${icon(ic, 17)}${v}</button>`,
     )
     .join("")}</div>`
}

export async function mount(root, initial) {
  root.classList.add("labRoot")
  const section = location.hash.split("/")[1]
  if (section === "types") {
    const { mountTypes } = await import("./types.js")
    return root.isConnected ? mountTypes(root, header(initial, "types")) : {}
  }
  if (section === "signals") {
    const { mountSignals } = await import("./signals.js")
    return root.isConnected ? mountSignals(root, initial.signals, header(initial, "signals")) : {}
  }
  if (section === "cyd") return mountGateway(root, initial.cyd, header(initial, "cyd"))
  if (section === "bed" && location.hash.split("/")[2] === "feedback") {
    const { mountFeedback } = await import("./feedback.js")
    return root.isConnected ? mountFeedback(root, initial.feedback, header(initial, "bed")) : {}
  }
  if (section === "bed" && location.hash.split("/")[2] === "order") {
    const { mountOrder } = await import("./order.js")
    return root.isConnected ? mountOrder(root, initial.order, header(initial, "bed")) : {}
  }
  if (section === "bed") return mountBed(root, initial.bed, header(initial, "bed"))
  let r = initial,
    tab = section === "table" ? "table" : "air",
    run = 0,
    data = null,
    requested = null,
    seq = 0,
    disposed = false
  const narrow = window.matchMedia("(max-width: 620px)")
  const shell = () => {
    root.innerHTML = `${header(r, tab)}
   <div class="labCases">${
     tab === "air"
       ? Object.entries(names)
           .map(([k, v]) => `<button data-trial="${k}">${v}</button>`)
           .join("")
       : ""
   }</div>
   <div class="labLayout"></div>${footer(r, tab)}`
  }
  function draw() {
    const layout = $(".labLayout", root),
      old = document.activeElement
    const id = layout.contains(old) ? Object.entries(old.dataset)[0] : null
    const slider = old?.id === "labSlide"
    if (tab === "air") {
      for (const btn of root.querySelectorAll("[data-trial]"))
        btn.setAttribute("aria-pressed", String(btn.dataset.trial === data.scenario))
      layout.innerHTML = summary(data, r.steps[data.scenario], narrow.matches)
    } else layout.innerHTML = tableRun(r.table, run)
    if (slider) $("#labSlide", root)?.focus({ preventScroll: true })
    if (id) layout.querySelector(`[data-${id[0]}="${id[1]}"]`)?.focus({ preventScroll: true })
  }
  async function jump(key, step) {
    const token = ++seq
    step = Math.min(r.steps[key] - 1, Math.max(0, step))
    requested = { key, step }
    try {
      const result = await request(`lab/air/${key}/${step}`)
      if (token !== seq || disposed) return
      data = result
      draw()
    } catch (err) {
      if (disposed || token !== seq) return
      if (!data) throw err
      requested = { key: data.scenario, step: data.step }
      draw()
      toast(err.message)
    }
  }
  function listener(el) {
    const d = el.dataset
    if (["bed", "cyd", "signals", "types"].includes(d.exhibit)) {
      location.hash = "#lab/" + d.exhibit
      return
    }
    if (d.exhibit) {
      window.history.replaceState(null, "", d.exhibit === "table" ? "#lab/table" : "#lab")
      seq++
      tab = d.exhibit
      requested = { key: data.scenario, step: data.step }
      shell()
      draw()
      $(`[data-exhibit="${tab}"]`, root)?.focus({ preventScroll: true })
      return
    }
    if (d.trial) return jump(d.trial, r.steps[d.trial] - 1)
    if (d.jump !== undefined) return jump(data.scenario, Number(d.jump))
    if (d.run !== undefined) {
      run = Number(d.run)
      draw()
      return
    }
    const { key, step } = requested
    switch (d.lab) {
      case "manifest":
        return sheet("隔离范围与实验来源", manifest(r))
      case "start":
        return jump(key, 0)
      case "end":
        return jump(key, r.steps[key] - 1)
      case "back":
        return jump(key, step - 1)
      case "next":
        return jump(key, step + 1)
      case "raw":
        return sheet("可见的采集记录", evidence(data))
      case "relation":
        return sheet(
          "换灯记录 · " + titles[run],
          `<p>记录了触发温度、房间绑定、茶几的局部坐标、灯的摆放与设备回报。没有发送时不显示交付字段。</p>${jsonBlock(r.table.rows[run])}`,
        )
      case "rule":
        return sheet(
          "核对实验依据",
          tab === "air"
            ? `<h3>加湿规则与重启检查</h3><p>湿度穿过 40% 下限才开机，穿过 55% 上限才关机。基线报告中的发令、开关回报和新一轮采集器使用同一份 air.yaml。</p>${jsonBlock(r.air)}${jsonBlock({ capture_rule: r.collector.rule_sha256, totals: r.totals, bindings: r.collector.bindings })}`
            : `<h3>关系规则与拒绝记录</h3><p>只在房间温度从不高于 26 ℃ 升到高于 26 ℃ 时检查。查询 room:living 的茶几，只有唯一匹配时才向该灯发令。</p>${jsonBlock({ ...r.table, rows: undefined })}`,
        )
    }
  }
  const change = (el) => {
    if (el.id === "labSlide") return jump(data.scenario, Number(el.value))
  }
  const scrub = (e) => {
    if (e.target.id === "labSlide") {
      e.target.setAttribute("aria-valuetext", `第 ${Number(e.target.value) + 1} 步`)
      $("label[for='labSlide']", root).textContent =
        `第 ${Number(e.target.value) + 1} / ${r.steps[data.scenario]} 步`
    }
  }
  shell()
  await jump("dry", r.steps.dry - 1)
  if (!root.isConnected) return {}
  root.addEventListener("input", scrub)
  narrow.addEventListener("change", draw)
  return {
    render(next) {
      r = next
      draw()
    },
    listener,
    change,
    dispose() {
      disposed = true
      seq++
      root.removeEventListener("input", scrub)
      narrow.removeEventListener("change", draw)
    },
  }
}
