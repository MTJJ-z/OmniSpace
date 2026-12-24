import { $, esc, icon, sheet, jsonBlock, request, toast } from "./common.js"

const groups = {
  反馈与结果: {
    auto: "22 ℃ · 自动制热",
    confirm: "逐次确认",
    manual: "手动关机",
    cold: "到期仍冷",
    silent: "全程静默",
    gateway: "仅红外回执",
    level: "仅输出电平",
    late_reply: "回报迟到",
    device_only: "仅设备响应",
    temperature_only: "仅室温达标",
    wrong: "设定值不符",
    foreign_reply: "其他任务回报",
    stale_reply: "回报过期",
  },
  开启时判断: {
    comfort_25: "25 ℃ · 舒适下限",
    comfort_26: "26 ℃ · 舒适",
    comfort_27: "27 ℃ · 舒适上限",
    hot: "29 ℃ · 偏热",
    occupied: "主卧有人",
    unknown: "占用未知",
    stale: "过期读数",
    missing: "温度缺测",
    unavailable: "空调离线",
    ir_only: "仅单向红外",
    ambiguous: "两台候选空调",
    observe: "仅观察权限",
    room: "未指定房间",
  },
  确认后变化: {
    after_occupancy: "有人进入",
    after_temperature: "室温回升",
    after_stale: "温度过期",
    after_device: "原空调已启动",
    after_move: "空调移到次卧",
    after_spare: "次卧空调移入",
    after_link: "房间解绑",
    after_offline: "设备下线",
    after_manual: "手动操作",
    move_return: "空调移走再移回",
    model_return: "解绑后再恢复",
  },
  授权与接管: {
    timeout: "未答超时",
    pause: "暂停后恢复",
    cancel: "这次不用",
    takeover: "发令前接管",
    revoke: "撤回权限",
    revise: "授权版本变更",
    rebind: "绑定版本变更",
    scope: "参数与权限边界",
    restart: "HA 重启",
  },
}
const names = Object.assign({}, ...Object.values(groups))
const modes = { auto: "授权自动", confirm: "逐次确认", observe: "仅观察", ir: "单向红外" }
const conclusions = {
  done: "设备已响应，室温已达标",
  takeover: "家人接管，停止后续动作",
  mismatch: "设备回报与请求不符",
  not_reached: "设备已响应，室温未达标",
  response_unknown: "设备响应未知，不重试",
  room_unknown: "室温结果未知",
  comfortable: "室温已合适，保持关闭",
  skip: "保留原状",
  ask_room: "先询问目标房间",
  ask_target: "先询问唯一设备",
  paused: "自动化已暂停",
  cancel: "本次已取消",
  revoke: "权限已撤回",
  revise: "授权版本已变化",
  rebind: "绑定版本已变化",
  not_empty: "未能复核主卧无人",
  not_cold: "已不满足制热条件",
  temperature_unknown: "复查时读数失效",
  unit_not_off: "未能确认空调关闭",
  binding_changed: "绑定已变化，旧确认失效",
  ambiguous_target: "目标已不唯一",
  out_of_scope: "越权计划均被拒绝",
  expired: "等待超时，本次退出",
  interrupted: "重启后未恢复旧任务",
}
const stages = {
  decision: "形成计划",
  confirm: "本人确认",
  command: "收到命令",
  ir: "红外回执",
  level: "电平回报",
  device: "空调回报",
  ambient: "独立测温",
  manual: "手动关机",
  foreign: "跨任务回报",
  stale: "过期回报",
  deadline: "到期复核",
  end: "结束",
}
const reasons = {
  not_armed: "未持有活动授权",
  duplicate: "拦下重复请求",
  observe: "仅观察",
  cannot_verify: "无法核实反馈",
  expired: "超出确认窗口",
  no_confirmation: "尚未确认",
  out_of_scope: "操作超出授权",
  binding_changed: "注册绑定变化",
  ambiguous_target: "候选设备不唯一",
  temperature_unknown: "室温未知",
  not_cold: "无需制热",
  not_empty: "不能确认无人",
  unit_not_off: "不能确认空调关闭",
  sent: "放行一次",
  paused: "暂停期间阻断",
  pause: "恢复后仍阻断本次",
  cancel: "本次已取消",
  revoke: "权限撤销",
  revise: "授权更新",
  rebind: "绑定更新",
  takeover: "手动接管",
}
const action = (key, label, props = "") => `<button data-core="${key}" ${props}>${label}</button>`
const fmt = (sec) => (sec == null ? "—" : new Date(sec * 1000).toISOString().slice(11, 23))
const endOf = (d) => d.events.at(-1)?.status
const stepOf = (d) => d.points.at(-1)[0]
const readable = (fact, f) =>
  fact.validity === "valid" ? f(fact.value) : fact.validity === "stale" ? "已过期" : "未知"
function intro(d) {
  const p = d.snapshot,
    ac = readable(p.mode, (v) => (v === "off" ? "已关" : "已开"))
  return `<div class="coreFacts"><span>${icon("temp", 16)}${readable(p.temperature, (v) => v + " ℃")}</span><span>${icon("user", 16)}${readable(p.occupied, (v) => (v ? "有人" : "无人"))}</span><span>${icon("air", 16)}空调${ac}</span><span>${icon("shield", 16)}${modes[d.grant.mode]}</span></div>`
}
function ledger(d) {
  const status = endOf(d),
    cmd = d.commands[0],
    device = status?.device,
    room = status?.temperature
  const fmtDevice = device
    ? (device.mode === "heat" ? "制热" : device.mode === "cool" ? "制冷" : "关闭") +
      " · " +
      device.setpoint +
      " ℃"
    : "未知"
  const receipt = [
    [
      "send",
      "虚拟设备收令",
      cmd ? "制热 · " + cmd.command.setpoint + " ℃" : "未发令",
      !!cmd,
      cmd ? "1 条 MQTT · 不保留" : "命令与回报分开记录",
      cmd?.received,
    ],
    [
      "signal",
      "网关红外",
      status?.ir === "transmitted_only"
        ? "报告已发射"
        : status?.ir === "output_level_only"
          ? "仅输出电平"
          : "无回执",
      status?.ir === "transmitted_only",
      status?.ir === "transmitted_only" ? "只证明网关报告了发射" : "没有发射证据",
      d.events.find((e) => e.status.ir)?.at,
    ],
    [
      "air",
      "空调模式与设定值",
      cmd ? fmtDevice : "未请求",
      status?.matched === true,
      device?.manual
        ? "手动关机"
        : status?.matched === false
          ? "与指令不一致"
          : status?.matched
            ? "模式和设定值均一致"
            : "需本任务的新设备回报",
      d.events.findLast((e) => e.kind === "manual" || e.kind === "device")?.at,
    ],
    [
      "temp",
      "独立室温",
      room == null ? (cmd ? "尚无新读数" : readable(d.snapshot.temperature, (v) => v + " ℃")) : room + " ℃",
      status?.reached || d.result === "comfortable",
      room != null
        ? status.reached
          ? "进入 25–27 ℃"
          : "仍在舒适区外"
        : cmd
          ? "不能用空调设定值代替"
          : "开启时读数",
      d.events.find((e) => e.status.temperature != null)?.at,
    ],
  ]
  return `<div class="coreLedger">${receipt
    .map(
      (
        [ic, title, value, ok, note, time],
        i,
      ) => `<button data-proof-core="${i}" class="${ok ? "hasProof" : ""}">
 <span>${icon(ic, 20)}</span><span><small>${title}</small><b>${esc(value)}</b><small>${note}</small></span><small>${time ? fmt(time) : "—"}</small>${icon("right", 14)}
 </button>`,
    )
    .join("")}</div>`
}

function explain(d) {
  if (!d.result) {
    const k = stepOf(d)
    const notes = {
      decision: d.decision.reason,
      confirm: "本次确认已经记录。发令前仍需复查最新绑定、授权、温度、占用与设备模式。",
      command: "隔离 MQTT 已收到一条制热 26 ℃ 的命令。此刻还没有网关、空调和独立温度计的新回报。",
      ir: "网关只回报 transmitted_only，空调是否执行仍然未知。",
      level: "网关只报告输出电平，无法证明红外已经发射。",
      device: endOf(d)?.matched
        ? "模式与设定值已匹配。还需要独立温度计确认房间是否达到目标。"
        : "空调回报的设定值与 26 ℃ 不符。",
      ambient: endOf(d)?.reached
        ? "独立温度计进入舒适区。这条证据不能说明空调是否执行。"
        : "独立温度计仍然偏冷。",
      manual: "关机信号触发接管，同次请求被阻断。",
      foreign: "消息来自另一次任务，不能归到本次命令。",
      stale: "读数的采样时间早于本次发令，拒绝作为响应。",
      deadline: "已到跟踪时限，按截止时间前可见的证据判定结果。",
    }
    return [stages[k], notes[k], "pending"]
  }
  const details = {
    done: "本次命令后的空调回报与独立温度分别满足要求。实验没有测量真实空调的升温速度。",
    takeover: "后续请求被阻断。手动关机不会触发同一次任务重新启动。",
    mismatch: "回报与授权的设定值不一致，记录差异后停止。",
    paused: "恢复自动化后，旧任务仍处于停止状态。",
    cancel: "只终止这一轮，下一次仍需由家人明确开启。",
    expired: "等待 60 秒后迟到的同意未被接纳，没有补发命令。",
    interrupted: "重启使未完成的计划失效。重新提交旧任务和已发送的任务都被拒绝。",
    out_of_scope: "分别更改 13 个请求字段，并以只读身份尝试授权和执行，均被拒绝。",
    binding_changed: ["move_return", "model_return"].includes(d.name)
      ? "最终现场看起来与原先相同。中间出现过绑定变更，之前的确认仍然失效。"
      : "现场绑定与作出决定时不同。恢复后再次提交旧计划仍被拒绝。",
  }
  const note =
    (d.result === "response_unknown"
      ? {
          temperature_only: "温度计已达标，但没有本任务的空调回报。两个结果分别保留。",
          gateway: "只有网关的发射回执。缺少模式与设定值，无法确认空调是否响应。",
          level: "只看到了输出电平，无法确认红外是否发射，也无法判断空调是否响应。",
          late_reply: "空调和温度计都在时限之后才回报。任务已关闭读取。实验台另存迟到的数值，仅供对照。",
          silent: "观察窗口内没有新的设备回报。没有凭旧状态推断成败。",
          stale_reply: "设备报告了制热，但采样时间过早，不能作为本次响应。",
          foreign_reply: "回报来自另一条任务，不能用来判定这次制热。",
        }[d.name]
      : null) ||
    d.notices[0]?.text ||
    details[d.result] ||
    (d.decision.plan ? "执行前复核未通过，未向虚拟空调发送命令。" : d.decision.reason)
  return [
    conclusions[d.result] || "已结束",
    note,
    ["done", "comfortable"].includes(d.result) ? "ok" : "unknown",
  ]
}
function render(d, total) {
  const [label, note, tone] = explain(d)
  const planned = d.decision.plan,
    ack = d.controls.find((v) => v.status === "confirmed")
  const audit = d.reviews.filter((e) => e.result !== "duplicate")
  const versions = [...new Set([d.grant.version, ...audit.map((e) => e.live_binding).filter(Boolean)])].join(
    " → ",
  )
  const checks = Object.entries(
    d.reviews.reduce((res, v) => {
      res[v.result] = (res[v.result] || 0) + 1
      return res
    }, {}),
  )
  return `<article class="card coreTrial">
  <div class="row"><h2>${names[d.name]}</h2><small>任务 ${esc(d.task.id)}</small></div>
  ${intro(d)}
  <p class="coreSource">开启时 · ${d.task.room ? "已指定主卧" : "未选定房间"} · ${fmt(d.read_at)} UTC</p>
  <div class="labShort ${tone}">${icon("info", 15)}${esc(label)}<span>第 ${d.step + 1} / ${total} 步</span></div>
  <div class="coreReadout">
  <div class="row"><h3>四项证据</h3><small>${fmt(d.at)} UTC</small></div>
  ${ledger(d)}
  </div>
  <div class="coreTrack">${d.points.map(([name], i) => `<button data-core-point="${i}" aria-pressed="${i === d.step}">${i + 1} · ${stages[name]}</button>`).join("")}</div>
  <div class="labTransport">
   ${action("first", "起点", d.step === 0 ? "disabled" : "")}
   ${action("prev", icon("left", 16) + "上一步", d.step === 0 ? "disabled" : "")}
   ${action("next", "下一步" + icon("right", 16), `class="primary" ${d.step === total - 1 ? "disabled" : ""}`)}
   ${action("end", "末步", d.step === total - 1 ? "disabled" : "")}
  </div>
 </article>
 <article class="card coreReport">
  <div class="row"><h2>判断与复核</h2>${action("raw", icon("graph", 16) + "看记录", 'class="labLight"')}</div>
  <div class="labInterpret ${tone}" role="status"><h3>${esc(label)}</h3><p>${esc(note)}</p></div>
  <div class="coreReview">
    <h3>规划器</h3>
    <p>${esc(d.decision.reason)}</p>
    <div class="kv"><small>计划动作</small><b>${planned ? "主卧制热到 26 ℃" : "不提交动作"}</b></div>
    <div class="kv"><small>绑定版本</small><b>${versions}</b></div>
    ${d.grant.mode === "confirm" ? `<div class="kv"><small>逐次确认</small><b>${ack ? "本人已同意" : d.result === "expired" ? "未答超时" : "未获同意"}</b></div>` : ""}
    <h3>HA 独立复核</h3>
    ${checks.length ? checks.map(([key, n]) => `<div class="kv"><small>${esc(reasons[key] || key)}</small><b>${n} 次</b></div>`).join("") : "<p>当前步骤还没有复核结果。</p>"}
    ${d.probe ? "<p>规划器未提出动作。实验台另行提交了一次固定请求，验证 HA 也能独立拒绝。</p>" : ""}
    ${d.reader_denials ? `<div class="kv"><small>只读身份被拒</small><b>${d.reader_denials.length} 次</b></div>` : ""}
    <div class="kv"><small>本地到期提示</small><b>${d.notices.length} 次</b></div>
    ${d.result ? `<p class="coreEnd">结束于 ${fmt(d.ended)} UTC · 未发送真实提醒</p>` : ""}
  </div>
 </article>`
}

function showProof(d, index) {
  const key = ["", "sensor.omni_bed_ir", "climate.omni_bed_unit", "sensor.omni_bed_meter"][index]
  const title = ["命令收件记录", "红外网关回执", "设备模式与设定值", "独立测温"][index]
  const records =
    index === 0
      ? d.commands
      : d.events.map((v) => ({
          at: v.at,
          ...v.states[key],
          ...(d.bench_late?.[key]?.seen <= v.at ? { separate_bench_observation: d.bench_late[key] } : {}),
          ...(d.deadline && v.at > d.deadline
            ? { observation_cutoff: d.deadline, used_snapshot_at: v.source_at, late_read: true }
            : {}),
        }))
  const notes = [
    "这里记录虚拟设备的 MQTT 收件，命令没有设置保留标志。重启不靠重发来推断结果。",
    "输出电平与网关报告已发射并非同一证据。两者都不能证明空调执行。",
    "只认本次命令后的可信回报。核对注册身份、任务、时间、模式和设定值。手动操作另行标为接管。",
    "室温来自独立的虚拟温度计，不从设定值推算。实验注入的温度变化不代表实际升温能力。",
  ]
  const last = d.events.at(-1)
  const timing =
    index && last && last.at > d.deadline
      ? `<p>跟踪到 ${fmt(d.deadline)} UTC。最后一次读取在 ${fmt(last.at)}，到期结论只使用 ${fmt(last.source_at)} 已可见的记录。</p>`
      : ""
  return sheet(
    title,
    `<p>${notes[index]}</p>${timing}<h3>可见的原始记录</h3>${records.length ? jsonBlock(records) : "<p>当前时点还没有发令后的记录。</p>"}`,
  )
}
function details(r) {
  return `<p>真实运行 HA Core ${esc(r.core)}，设备由本机模拟。HA 临时实验组件复核并向一次性 MQTT 主题发令。应用只读实验记录，没有家庭端点、服务调用或 HA 凭证。</p>
 <h3>复验范围</h3><p>${Object.keys(r.steps).length} 个独立情形。每次须显式开启。逐次确认 ${r.confirm_seconds} 秒，发令后最长观察 ${r.tracking_seconds} 秒。计时按本机时钟，测温变化由实验台注入。实际设备和外部消息均为 0。</p>
 <p>测试覆盖四个并发请求、只读身份、绑定变化、超时和重启。在这套隔离实验中，注册表或空间模型更新都会让原有授权计划失效。</p>
 <h3>日志说明</h3><p>只读账号尝试控制或复核会被拒绝并留下服务错误。可选网络功能在回环限制下不可用。只统计本轮实验，不代表实物证据。</p>${jsonBlock({ ...r, steps: undefined })}`
}

export async function mountBed(root, report, header) {
  if (!report?.available) {
    root.innerHTML =
      header +
      '<div class="card ordProblem">卧室记录缺失或校验未通过。<a class="coreLink" href="#lab/bed/feedback">查看发令后的实验</a></div>'
    return {
      listener(el) {
        if (el.dataset.exhibit)
          location.hash = el.dataset.exhibit === "air" ? "#lab" : "#lab/" + el.dataset.exhibit
      },
      render() {},
    }
  }
  const counts = report.steps
  let state,
    seq = 0,
    wanted,
    disposed = false
  const size = Object.keys(counts).length
  const select = Object.entries(groups)
    .map(
      ([name, list]) =>
        `<optgroup label="${name}">${Object.entries(list)
          .filter(([k]) => k in counts)
          .map(([k, text]) => `<option value="${k}">${text}</option>`)
          .join("")}</optgroup>`,
    )
    .join("")
  root.innerHTML = `${header}<div class="coreControl">
 <div class="labCases">${["auto", "silent", "gateway", "temperature_only", "move_return", "timeout"]
   .filter((k) => k in counts)
   .map((k) => `<button data-condition="${k}">${names[k]}</button>`)
   .join("")}</div>
 <div class="fbQuickLinks"><a href="#lab/bed/order" class="coreLink">对照采样顺序 ${icon("right", 15)}</a>
 <a href="#lab/bed/feedback" class="coreLink">发令后的回报 ${icon("right", 15)}</a></div>
 <label class="coreSelector">全部 ${size} 组<select name="coreCase" aria-label="选择卧室实验">${select}</select></label>
 </div>
 <div class="labLayout coreLayout"></div>
 <div class="card labFoot"><div>${icon("lab", 22)}</div><div><b>临时 HA Core · 独立实验记录</b>
 <p>${size} 个用例共收到 ${report.count} 条模拟命令。重启后重放 ${report.restart.old_replayed} 条。当前回放不向任何设备发令。</p>
 </div><a class="coreLink" href="#bedroom">自己改场景${icon("right", 16)}</a></div>`
  const choice = $('select[name="coreCase"]', root),
    box = $(".coreLayout", root)
  function draw() {
    const el = box.contains(document.activeElement) ? document.activeElement : null
    const key = el?.dataset.core,
      pt = el?.dataset.corePoint
    choice.value = state.name
    root
      .querySelectorAll("[data-condition]")
      .forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.condition === state.name)))
    box.innerHTML = render(state, counts[state.name])
    if (key) $(`[data-core="${key}"]`, box)?.focus({ preventScroll: true })
    if (pt !== undefined) $(`[data-core-point="${pt}"]`, box)?.focus({ preventScroll: true })
  }
  async function jump(name, step = counts[name] - 1) {
    if (!Object.hasOwn(counts, name)) throw Error("未知实验条件")
    const ticket = ++seq
    step = Math.max(0, Math.min(step, counts[name] - 1))
    wanted = { name, step }
    try {
      const result = await request(`lab/bed/${name}/${step}`)
      if (ticket !== seq || disposed || !root.isConnected) return
      state = result
      window.history.replaceState(null, "", name === "auto" ? "#lab/bed" : "#lab/bed/" + name)
      draw()
    } catch (e) {
      if (ticket !== seq || disposed || !root.isConnected) return
      if (!state) throw e
      wanted = { name: state.name, step: state.step }
      draw()
      toast(e.message)
    }
  }
  function listener(el) {
    const d = el.dataset
    if (d.exhibit && d.exhibit !== "bed") {
      location.hash = d.exhibit === "air" ? "#lab" : "#lab/" + d.exhibit
      return
    }
    if (d.lab === "manifest") return sheet("隔离卧室实验", details(report))
    if (d.condition) return jump(d.condition)
    if (d.proofCore !== undefined) return showProof(state, Number(d.proofCore))
    if (d.corePoint !== undefined) return jump(state.name, Number(d.corePoint))
    switch (d.core) {
      case "first":
        return jump(wanted.name, 0)
      case "prev":
        return jump(wanted.name, wanted.step - 1)
      case "next":
        return jump(wanted.name, wanted.step + 1)
      case "end":
        return jump(wanted.name)
      case "raw":
        return sheet(
          "任务记录 · " + names[state.name],
          `<p>只展示所选时点及以前的证据。实验数据使用 UTC 时间和本机回环 MQTT。虚拟设备状态与命令接收分开记录。</p><h3>规划时点</h3>${jsonBlock(state.decision)}<h3>复核与发令</h3>${jsonBlock({ checks: state.reviews, commands: state.commands })}<details><summary>展开当前全部字段</summary>${jsonBlock(state)}</details>`,
        )
    }
  }
  const key = location.hash.split("/")[2]
  await jump(Object.hasOwn(counts, key) ? key : "auto")
  return {
    listener,
    change(el) {
      if (el === choice) return jump(choice.value)
    },
    dispose() {
      disposed = true
      seq++
    },
    render() {
      if (state) draw()
    },
  }
}
