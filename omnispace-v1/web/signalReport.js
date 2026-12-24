import { icon, esc, jsonBlock } from "./common.js"
import { row } from "./learning.js"

export const trials = {
  hands: "短时洗手",
  lamp: "只开灯",
  kitchen: "厨房用水",
  steam: "持续用水",
  gap: "采集断连",
  moved: "探头移位",
  explicit: "明确开启",
  takeover: "手动接管",
}
export const features = {
  occupied: ["占用", "user", "有人", "无人"],
  water: ["水流", "droplet", "用水", "无水"],
  light: ["照明", "bulb", "开灯", "关灯"],
  humidity: ["湿度", "hum"],
}
const status = { missing: "尚无读数", gap: "采集缺口", stale: "读数过期", conflict: "来源冲突" }
export const display = (key, f) =>
  f.validity !== "valid" ? "未知" : key === "humidity" ? f.value + "%" : features[key][f.value ? 2 : 3]
export const delta = (s) => (s < 1 ? (s * 1000).toFixed(1) + " ms" : s.toFixed(3) + " s")
export const clock = (t) => new Date(1000 * t).toISOString().slice(11, 23)
const present = (v) => (v ? "是" : "否")

function why(data, group) {
  const last = data.rows.at(-1)
  const { water, humidity } = last.facts
  if (data.view === "room") {
    if (last.facts.water.validity === "gap")
      return ["连接中断", "新观测尚未到达。不能把断连前的读数当作现状。"]
    if (!data.binding.bound.some((b) => b.feature === "water"))
      return ["不在订阅范围", "当前没有获准的浴室水流通道。不能判断是否用水。"]
    if (last.facts.water.validity !== "valid")
      return ["等待新观测", "重新连接或重新绑定后，旧状态不能直接沿用。"]
    return ["只读采集中", "采集器只能观察浴室。是否有人主动开启、卧室是否收到命令，无法从这些信号得知。"]
  }
  if (last.action === "explicit")
    return [
      "已明确开启，尚未发令",
      `实验端模拟本人开启。主卧 ${last.proof.temperature} ℃、${last.proof.occupied ? "有人" : "无人"}、空调${last.proof.mode === "off" ? "关闭" : "状态待核实"}。计划制热到 ${last.proof.setpoint} ℃，仍须 HA 独立复核。`,
    ]
  if (last.action === "sent")
    return [
      "收到一条虚拟命令",
      `HA 通过复核，虚拟接收端收到制热到 ${last.proof.command.setpoint} ℃ 的指令。空调是否响应、室温是否达标仍未知。`,
    ]
  if (last.action === "duplicate")
    return ["重复请求被拦截", "同一任务的发令机会已用完。未重试，设备效果仍未知。"]
  if (group === "takeover")
    return [
      last.proof?.begin ? "再次开启被拦截" : "手动接管后停止",
      "虚拟空调回报了手动关闭。同一任务不能重新开启，之后的水流与湿度变化也不能恢复它。",
    ]
  if (last.action === "disconnected")
    return ["缺口内无法判断", "只读连接已断开，旧读数失效。未知的占用不能当作无人。"]
  if (group === "gap" && last.version > 1)
    return ["重连后重新取证", "四路旧值均早于新订阅。只恢复新收到且能核实采样时间的信号。"]
  if (group === "moved" && last.version === 3)
    return [
      "水流通道已移出",
      `实验端在 HA 中把水流探头移到厨房。现在只订阅留在浴室的 ${data.binding.requested.length} 路信号。不能沿用之前的水流读数。`,
    ]
  if (group === "moved" && last.version === 4)
    return water.validity !== "valid"
      ? ["已移回，暂时未知", "探头身份未变。新绑定生效之前的读数不能说明当前状态。"]
      : ["已收到新绑定的读数", "通道重新纳入后，只使用本次绑定生效后采样的状态。"]
  if (last.action === "excluded")
    return ["未收到厨房读数", "实验台核对了范围外的模拟变化，浴室订阅没有新增记录。这里没有保存厨房的读数。"]
  if (group === "steam" && water.value)
    return [
      "未启动卧室任务",
      `当前有水流，湿度 ${display("humidity", humidity)}。即使有人且湿度升高，也需要本人明确开启。`,
    ]
  return ["未启动卧室任务", "这组信号只用于观察。系统没有推断正在洗澡，也没有获得制热授权。"]
}

function stat(title, v) {
  return `<div><small>${title}</small><b>${esc(v)}</b></div>`
}

export function conclusion(data, group) {
  const [title, text] = why(data, group)
  const last = data.rows.at(-1)
  const audit = last.audit
  return `<section class="card sigOutcome">
    <div class="sigKicker">${icon(audit ? "lab" : "eye", 17)} ${audit ? "实验台核对 · 截至本步" : "采集端所见"}</div>
    <h2>${esc(title)}</h2><p>${esc(text)}</p>
    <div class="sigCounts">${audit ? stat("卧室任务", audit.tasks) + stat("虚拟命令", audit.commands) : stat("订阅通道", data.binding.requested.length) + stat("已收观测", last.count)}
      ${stat("采集端决策", last.branch === "not_run" ? "未运行" : "待核实")}</div>
    <button class="link" data-sig="proof">${audit ? "核对任务与命令" : "核对订阅与缺口"} ${icon("right", 16)}</button>
  </section>`
}

const gaps = { identity: "范围变化", disconnect: "连接中断" }
export function sourceFor(data, key) {
  const reading = data.rows.at(-1).facts[key]
  const id = reading.events.at(-1)
  const event = data.events.find((e) => e.event === id)
  const binding = data.binding.bound.find((b) => b.feature === key)
  return { event, binding, reading }
}

export function sampleSheet(data, key) {
  const { event, binding, reading } = sourceFor(data, key)
  const cut = data.rows.at(-1)
  const header = `<h3>${features[key][0]} · ${display(key, reading)}</h3>`
  if (!binding) return header + "<p>这个版本里没有获准的观测通道。旧来源不能沿用。</p>"
  const label = reading.validity === "valid" ? "有效" : (status[reading.validity] ?? "未知")
  return `${header}
    ${row("状态", label)}
    ${row("拓扑版本", binding.room + " · v" + cut.version)}
    ${row("地址", binding.entity)}
    ${row("注册身份摘要", binding.registry.slice(0, 16))}
    ${row("来源对象摘要", binding.node.slice(0, 16))}
    ${row("有效期", binding.ttl + " 秒")}
    ${row("绑定生效", clock(data.binding.since))}
    ${
      event
        ? `<h3>这条信号的五个时间</h3>
      <p>UTC，显示到毫秒。时差以存档精度计算。${event.baseline ? "这是订阅基线，未算作一次新动作。" : ""}${reading.validity === "gap" ? "这条历史记录早于断连，当前状态未知。" : ""}</p>
      ${row("仪表采样", clock(event.observed))}
      ${row("HA 状态变更", clock(event.occurred))}
      ${row("订阅收到", clock(event.received))}
      ${row("交给本地日志", clock(event.accepted))}
      ${row("数据库已提交", clock(event.available))}
      ${row("本次截点", clock(cut.at))}
      ${row("接收到提交", delta(event.available - event.received))}
      ${row("采样距截点", delta(cut.at - event.observed))}`
        : "<p>没有属于这次绑定的新样本。</p>"
    }
    <details><summary>原始证据</summary>${jsonBlock({ binding, event, reading })}</details>`
}

export function inspect(data) {
  const last = data.rows.at(-1)
  const bench = data.view === "bench"
  const p = data.rows.find((r) => r.action === "explicit")?.proof
  const s = data.rows.find((r) => r.action === "sent")?.proof
  const stop = data.rows.find((r) => r.action === "takeover")?.proof
  const aud = last.audit
  return `<h3>${bench ? "卧室实验台" : "浴室只读订阅"}</h3>
   ${row("观察截点 · UTC", clock(last.at))}
   ${row("事件位置", last.mark)}
   ${row("绑定版本", "v" + last.version)}
   ${row("可见样本", last.count)}
   ${row("订阅范围", data.binding.requested.length + " 个浴室通道")}
   ${row("采集端决策", last.branch)}
   ${
     bench
       ? `${row("实验台核对 · UTC", clock(aud.at))}${row("已启动任务", aud.tasks)}${row("命令接收数", aud.commands)}
    <p>核对发生在观测截点之后。计数分别来自临时 HA 的任务记录和独立的 MQTT 接收器。</p>
    ${
      p
        ? `<h3>本人明确开启 · 模拟</h3>
    ${row("任务", p.task)}${row("卧室绑定版本", p.version)}${row("主卧温度", p.temperature + " ℃")}${row("主卧有人", present(p.occupied))}
    ${row("空调模式", p.mode)}${row("确认方式", p.permission === "auto" ? "限定自动" : "其他")}${row("计划设定值", p.setpoint + " ℃")}`
        : ""
    }
    ${
      s
        ? `<h3>命令通道</h3>${row("HA 复核 · UTC", clock(s.reviewed))}${row("虚拟接收 · UTC", clock(s.received))}
    ${row("收到的任务号", s.command.task)}
    ${row("动作和参数", s.command.mode + " · " + s.command.setpoint + " ℃")}
    ${row("保留消息", present(s.retained))}
    ${row("本次制热响应", "未知")}${row("独立室温达标", "未知")}`
        : ""
    }
    ${
      stop
        ? `<h3>手动接管</h3>${row("虚拟空调采样 · UTC", clock(stop.sampled))}${row("回报", stop.cause + " · " + stop.mode)}
      <p>手动关机可阻止重开，不能反向证明此前已经制热。</p>`
        : ""
    }`
       : "<p>这个连接看不到任务或命令记录。采集端从未运行策略，不能把它当成一次选择静默的决策。</p>"
   }
    <h3>截至此刻的采集缺口</h3>
    ${data.gaps.map((g) => row(gaps[g.reason] + " · " + clock(g.from), delta(g.until - g.from))).join("") || "<p>未记录缺口</p>"}
    <details><summary>本步原始记录</summary>${jsonBlock(last)}</details>
    <details><summary>订阅清单</summary>${jsonBlock(data.binding)}</details>`
}

export function manifest(meta) {
  return `<h3>浴室信号会触发制热吗？</h3>
   <p>隔离 Core 的测试配置只允许明确开启。洗手、开灯、厨房用水与持续用水都是由虚拟仪表产生的对照。长窗口设置为 ${meta.seconds} 秒。未接入任何真实家庭。</p>
   <p>信号按采样、发生、到达、接收、提交时间和绑定版本还原。相邻列代表相邻截点，不能按格子宽度换算持续时间。斜纹代表未知，尚未到达的列不显示值。</p>
   <h3>只读采集与实验台</h3>
   <p>采集账号只订阅当前获准的浴室通道。实验台另行操作虚拟设备、检查卧室任务和 MQTT 命令。两者分别记账，家庭侧数据没有训练用途。</p>
   <p>主动识别没有启用。这个实验只能检验明确开启的控制边界，不能给出真实场景的识别准确率。</p>
   ${row("HA Core", meta.core)}${row("Python", meta.python)}${row("采集角色", meta.role)}
   ${row("观察截点", meta.steps)}
   <details><summary>实测归档 SHA-256</summary><pre>${esc(meta.sha256)}</pre></details>`
}

export function withdrawal({ counts: c }) {
  return `<h3>另一次临时授权</h3>
   <p>和当前回放隔离。先撤掉训练用途，确认旧的训练读取器失效，回放仍可读。接着撤回全部用途，检查旧连接和日志。本页只保留核验计数。</p>
   ${row("初始已授权观测", c.initial)}
   ${row("训练读取已拦截", present(c.training_denied))}
   ${row("待复核的试验数据集标记", c.recheck)}
   ${row("全部撤回后剩余事件", c.remaining)}
   ${row("旧连接读取已拦截", present(c.reader_closed))}
   <p>这里只登记了一项测试标记。没有训练模型，也无法据此证明外部副本已被删除。</p>`
}
