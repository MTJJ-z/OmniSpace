const rooms = {
  entry: "玄关",
  living: "客厅",
  bedroom: "卧室",
  study: "书房",
  kitchen: "厨房",
  bath: "卫浴",
  balcony: "阳台",
  home: "全屋",
  outside: "室外",
};
const attributes = {
  temp: "温度",
  wall: "墙温",
  rh: "相对湿度",
  count: "人数",
  motion: "移动",
  co2: "二氧化碳",
  voc: "挥发物",
  pm25: "PM2.5",
  pm10: "PM10",
  lux: "照度",
  db: "声音",
  open: "打开",
  on: "运行",
  watts: "功率",
  target: "设温",
  mode: "模式",
  fan: "风速",
  kelvin: "色温",
  exchange: "换气率",
  alert: "告警",
  people: "总人数",
  residents: "常住成员",
  guests: "访客",
  price: "电价",
  budget: "月预算",
  wind: "风速",
  sun: "太阳辐射",
  rain: "降雨",
  pressure: "气压",
  locked: "已锁定",
  ring: "响铃",
  net: "净功率",
  cost: "累计电费",
  flow: "瞬时用量",
  rolling30: "近三十天电费",
  base_cost: "今日其他用电费用",
  total: "累计用水",
  litres: "用水量",
  import: "购入电量",
  online: "在线",
  ac_log: "空调日志可用",
  occupied: "占用",
  wet: "漏水",
  flush: "冲水",
  exercise: "运动",
  p1: "主要成员位置",
  sleep: "入睡",
  trip: "出行",
  workday: "工作日",
  remote: "居家办公",
  holiday: "节假日",
  bedroom_entry: "进入卧室",
  day_of_year: "年内日序",
  weekday: "星期",
  hour: "时间",
  battery: "剩余电量",
  generation: "发电功率",
  soc: "剩余电量",
  charge: "充电功率",
  connected: "已连接",
  alarm: "告警",
  clients: "连接数量",
  approach: "接近",
  extended: "已伸出",
  compressor: "压缩机",
  moving: "活动",
};
const deviceName = {
  thermometer: "备用温度计",
  air: "环境",
  presence: "人体感应",
  ac: "空调",
  bed: "床垫",
  sound: "噪声计",
  light: "照明",
  window: "窗户",
  curtain: "窗帘",
  smoke: "烟感",
  fan: "风扇",
  dehumidifier: "除湿机",
  outlet: "插座",
  meter: "电表",
  tariff: "电价",
  occupancy: "家庭状态",
  pv: "光伏",
  battery: "储能",
  ev: "电动车",
  gateway: "网关",
  water: "水表",
  calendar: "日程",
  safety: "安全",
  robot_pet: "电子宠物",
  contact: "门磁",
  lock: "门锁",
  camera_event: "门口感应",
  bell: "门铃",
  ventilator: "新风",
  purifier: "净化器",
  tv: "电视",
  audio: "音响",
  vacuum: "扫地机",
  router: "路由器",
  computer: "电脑",
  humidifier: "加湿器",
  console: "游戏机",
  desk: "书桌",
  hob: "灶台",
  hood: "油烟机",
  fridge: "冰箱",
  oven: "烤箱",
  rice: "电饭煲",
  dishwasher: "洗碗机",
  tap: "水龙头",
  gas_alarm: "燃气报警",
  shower: "淋浴",
  exhaust: "排风扇",
  heater: "浴霸",
  water_heater: "热水器",
  toilet: "马桶",
  leak: "水浸",
  washer: "洗衣机",
  dryer: "干衣机",
  rack: "晾衣架",
  station: "气象",
  pollution: "室外空气",
};
function houseDay() {
  const plan = house.plans[state.plan];
  const row = plan.days[state.day];
  return {
    plan,
    record: Object.fromEntries(catalog.fields.map((field, i) => [field, row[i]])),
    day: state.day,
    at: house.at[state.day],
  };
}
function controls(data) {
  const g = group(),
    key = state.home;
  const ids = Object.keys(g.homes).filter((h) => Object.hasOwn(g.homes[h], state.plan));
  const selected = Object.fromEntries(ids.map((k) => [k, k]));
  const through = data.plan.journal.filter((e) => e.kind === "review").map((e) => e.day);
  const last = through.filter((d) => d < state.day).at(-1),
    next = through.find((d) => d > state.day);
  const trace = data.plan.days.map((row) => row[catalog.fields.indexOf("reply")]);
  const actions = Object.keys(data.plan.interventions);
  const current = actions.includes(String(state.day)) ? String(state.day) : "";
  const replay = Object.fromEntries([
    ["", "选择自动开机日"],
    ...actions.map((k) => {
      const entry = data.plan.days[k],
        origin = entry[catalog.fields.indexOf("origin")];
      return [k, "第 " + (+k + 1) + " 天 · " + signs[origin]];
    }),
  ]);
  return `<section class="panel controls">
 ${g.preview ? hint("本文件提供 " + Object.keys(g.homes).length + " 户回放示例，汇总结果仍使用全部参评家庭。") : ""}
 <div class="pickers">
  ${select("plan", plans, state.plan, "决策方法")}
  ${select("home", selected, key, "家庭")}
  ${actions.length ? select("day", replay, current, "自动开机回放") : ""}
  <span class="home-id">${house.home.people} 人　${house.home.area} ㎡　${house.home.level} 楼　${{ N: "朝北", S: "朝南", E: "朝东", W: "朝西" }[house.home.orientation]}</span>
  <span class="spacer"></span>
  ${btn(state.truth ? "收起模拟真值" : "查看模拟真值", "truth", state.truth ? "0" : "1", "truth", "aria-pressed=" + String(state.truth))}
 </div>
 <div class="day-controls">
   <div class="date-no">${btn("‹", "day", state.day - 1, "arrow", 'aria-label="前一天" ' + (state.day === 0 ? "disabled" : ""))}
   <b>第 ${state.day + 1} 天</b>${btn("›", "day", state.day + 1, "arrow", 'aria-label="后一天" ' + (state.day === g.config.days - 1 ? "disabled" : ""))}</div>
   <div class="slider"><input type="range" aria-label="回放日期" min="1" max="${g.config.days}" value="${state.day + 1}" id="day-range" aria-valuetext="第 ${state.day + 1} 天">
   <div class="ticks">${trace.map((v, i) => (v ? `<i style="left:${(100 * i) / (trace.length - 1)}%" title="第 ${i + 1} 天 · ${choices[v]}"></i>` : "")).join("")}</div></div>
   <div class="jump">${btn("上次选择", "day", last ?? 0, "text-btn", last == null ? "disabled" : "")}${btn("下次选择", "day", next ?? 0, "text-btn", next == null ? "disabled" : "")}</div>
 </div>
 ${state.truth && secret ? truthBox(data) : ""}</section>`;
}
function truthBox(data) {
  const e = secret.wish[state.day],
    a = data.record;
  const on = a.action !== "off",
    ok = on && a.action === e.mode && Math.abs(a.target - e.target) <= 1;
  const flag = on ? (ok ? "自动执行命中" : e.mode === "off" ? "误开" : "模式或温度偏差") : "当日无自动开机";
  return `<aside class="truth-box"><b>隐藏意愿　${actionLabel(e.mode, e.target)}${e.duration ? " · 使用 " + e.duration * 10 + " 分钟" : ""}</b><span>${flag}</span>
 <small>以下信息只供核验　${secret.change >= 0 ? "偏好在第 " + (secret.change + 1) + " 天改变" : "无永久温度偏好变更"}　·　${secret.fickle >= 0 ? "第 " + (secret.fickle + 1) + " 天改变对自动化的态度" : "自动化态度稳定"}</small></aside>`;
}
function reading(key) {
  const r = house.readings[key];
  if (!r) return null;
  const [unit, scale, every, values, ages] = r,
    age = ages[state.day];
  const n = age < 0 ? null : values[state.day] / scale;
  let label = n == null ? "缺测" : String(n) + (unit === "count" ? " 人" : unit);
  if (n != null) {
    if (unit === "bool") label = n ? "是" : "否";
    if (unit === "index") label = String(n);
    if (unit === "zone")
      label = ["室外", "卧室", "卫浴", "书房", "厨房", "玄关", "阳台", "客厅"][n] || "未知";
    if (unit === "mode") label = ["关闭", "制冷", "制热"][n];
    if (unit === "level") label = n + " 档";
    if (unit === "1/h") label = n + " 次/小时";
    if (unit === "°C") label = n === 0 && key.endsWith(".target") ? "未设温" : fixed(n, 1) + "°C";
    if (unit === "CNY") label = fixed(n, 2) + " 元";
    if (unit === "CNY/kWh") label = fixed(n, 2) + " 元/kWh";
    if (key.endsWith(".clients")) label = n + " 台";
    if (key.endsWith(".weekday")) label = "周" + "一二三四五六日"[n];
    if (key.endsWith(".hour")) label = timeAt(house.at[state.day] - age);
  }
  return { key, unit, n, label, age, every };
}
const measurement = (k) => reading(k)?.label ?? "—";
function fieldRows(room) {
  return Object.keys(house.readings)
    .filter((k) => k.startsWith(room + "."))
    .sort()
    .map((k) => {
      const x = reading(k),
        [, device, attr] = k.split(".");
      return {
        channel: k,
        device: deviceName[device] || device,
        attribute: fieldName(k, device, attr),
        value: x.label,
        age_minutes: x.age >= 0 ? x.age * 10 : null,
        period_minutes: x.every * 10,
      };
    });
}
function roomBlock(name) {
  const temp = measurement(name + ".air.temp");
  const count = reading(name + ".presence.count");
  const occ = count?.n;
  return `<button class="room ${name}" data-set="room" data-value="${name}" aria-pressed="${state.room === name}">
   <span>${rooms[name]}</span>
   <b>${temp}</b>
   <small>${occ == null ? "人数未知" : occ ? occ + " 人" : "无人"}　${measurement(name + ".air.rh")}</small>
   ${occ ? `<i aria-hidden="true" class="occupied"></i>` : ""}
 </button>`;
}
function readoutTable() {
  const room = state.room,
    list = fieldRows(room);
  return `<aside class="panel inspect">${section(rooms[room] + "读数", list.length + " 项 · " + list.filter((r) => r.age_minutes == null).length + " 项暂不可用", csvButton("sensors"))}
 <div class="inspector" tabindex="0" aria-label="读数明细">
 <table><thead><tr><th>设备 / 属性</th><th>当时可见</th><th>距今</th></tr></thead><tbody>${list
   .map(
     (v) => `<tr>
 <th title="${esc(v.channel)}"><small>${v.device}</small>${v.attribute}</th>
 <td class="${v.age_minutes == null ? "absent" : ""}">${v.value}</td><td>${v.age_minutes == null ? "—" : v.age_minutes ? v.age_minutes + " 分" : "当时"}</td>
 </tr>`,
   )
   .join("")}</tbody></table></div></aside>`;
}
function intraday(el) {
  const w = el.clientWidth,
    h = 245,
    left = 38,
    right = w - 20;
  const row = houseDay(),
    intervention = row.plan.interventions[state.day];
  const temp = (k) => house.wave[k][state.day].map((x) => (x === -32768 ? null : x / 10));
  const inside = temp("bedroom.air.temp"),
    outside = temp("outside.station.temp");
  const all = [...inside, ...outside, ...(intervention?.temperature || [])].filter((v) => v != null);
  if (!all.length) {
    el.innerHTML = empty("全天没有有效温度读数");
    return;
  }
  const lo = Math.floor(Math.min(...all) / 5) * 5,
    hi = Math.max(lo + 5, Math.ceil(Math.max(...all) / 5) * 5);
  const X = (i) => left + ((right - left) * i) / 144,
    Y = (v) => h - 33 - ((v - lo) / (hi - lo)) * (h - 60);
  let marks = "";
  const n = 4;
  for (let j = 0; j <= n; j++) {
    const v = lo + ((hi - lo) * j) / n;
    marks += line(left, Y(v), right, Y(v)) + textAt(left - 6, Y(v) + 4, fixed(v, 1), "tick", "end");
  }
  for (let i = 0; i <= 144; i += w < 500 ? 36 : 24) marks += textAt(X(i), h - 8, pad(i / 6) + ":00");
  const x = X(row.at % 144);
  marks += line(x, 24, x, h - 33, "vguide") + textAt(x, 13, timeAt(row.at), "direct", "middle");
  function segments(values, step, role) {
    let block = [];
    for (let i = 0; i <= 144; i += step) {
      if (values[i] != null) block.push([X(i), Y(values[i])]);
      else if (block.length) {
        marks += block.length > 1 ? path(block, "curve " + role) : point(...block[0], 1.5, "node " + role);
        block = [];
      }
    }
  }
  segments(outside, 2, "stat");
  segments(inside, 1, "main");
  if (intervention)
    marks += path(
      intervention.temperature.map((v, i) => [X((row.at % 144) + 1 + i), Y(v)]),
      "curve alt",
    );
  el.innerHTML = svg(w, h, "未干预采样的卧室室温、室外温度和自动化后模拟室温", marks);
}
function householdForecast() {
  const scores = house.predictions[state.task];
  if (!scores) return empty("这户家庭没有足够的有效日完成此项预测。");
  const t = tasks[state.task],
    control = t.control;
  const label = (value) =>
    state.task === "start"
      ? value
        ? "开机"
        : "不开机"
      : state.task === "mode"
        ? value
          ? "制热"
          : "制冷"
        : value + t.unit;
  const prediction = (v) => (["start", "mode"].includes(state.task) ? pct(v) : fixed(v, 1) + t.unit);
  const models = [control, "forest", "tabpfn"];
  return `<section class="panel lower">${section("这一户的 15 条记录", "从训练截止后开始，连续核对 14 个有效日的预测。", select("task", Object.fromEntries(Object.entries(tasks).map(([k, v]) => [k, v.name])), state.task, "任务"))}
 <p>训练日　${scores.train.map((x) => x + 1).join("、")}</p>
 <p class="subtle">${["start", "mode"].includes(state.task) ? (state.task === "mode" ? "模型列显示制热概率。" : "模型列显示开机概率。") : ""}${scores.models.tabpfn.fallback ? "本户 TabPFN 在这项任务回退到常量，历史取值或特征变化不足。" : ""}点击日期查看对应的基准采样。</p>
 ${table(
   ["有效日", "手动观察", ...models.map((m) => labelModel(m, state.task))],
   scores.test.map((d, i) => [
     btn("第 " + (d + 1) + " 天", "day", d, "row-pick"),
     label(scores.actual[i]),
     ...models.map((m) => prediction(scores.models[m].values[i])),
   ]),
 )}
 </section>`;
}
function homeView() {
  const d = houseDay(),
    r = d.record;
  const moment = d.at % 144,
    hasCue = house.eligible[state.day] === "eligible";
  const status = r.reply
    ? choices[r.reply]
    : r.version
      ? "V" + r.version + " 已生效"
      : r.trial
        ? "后台观察"
        : "积累有效记录";
  return (
    hero(
      "02",
      "这一天，家里发生了什么？",
      `${house.key} 有 ${Object.keys(house.readings).length} 项采样字段。房间图显示未干预时的读数，温度图可对照自动开机后的模拟响应。`,
    ) +
    controls(d) +
    `<div class="map-layout">
 <article class="panel map">
 ${section(timeAt(d.at) + "　" + (reason[house.eligible[state.day]] || "基准快照"), hasCue ? "截至首次进入卧室时，按实际接收时间取值。" : "没有有效触发，展示进入信号或 19:00 的参考快照。")}
 <div class="weather">
 ${btn("室外　" + measurement("outside.station.temp") + "　" + measurement("outside.station.rh"), "room", "outside", state.room === "outside" ? "active" : "")}
 ${btn("全屋　" + measurement("home.occupancy.people") + "　" + measurement("home.meter.net"), "room", "home", state.room === "home" ? "active" : "")}
 </div>
 <div class="floor">${["entry", "living", "bedroom", "kitchen", "bath", "study", "balcony"].map(roomBlock).join("")}</div>
 <p class="caption">房间示意，不按实际面积绘制。选择区域查看设备读数。室温、湿度与人数来自各房间传感器。</p>
 </article>
 ${readoutTable()}</div>
 <section class="panel lower">
 ${section("卧室全天温度（°C）", "基准分支按 10 分钟记录，室外每 20 分钟更新。缺测处断线。")}
 <div class="key"><span class="dot main">卧室 · 未干预</span><span class="dot stat">室外</span>${r.action !== "off" ? '<span class="dot alt">自动执行后 · 模拟室温</span>' : ""}</div>
 <div class="figure" data-plot="intraday"></div>
 <div class="strip">
 ${fact("当日方案状态", status, "查看时点 " + timeAt(moment)) + fact("系统动作", r.action === "off" ? "未自动开机" : actionLabel(r.action, r.target), r.version ? "根据 V" + r.version : "没有生效版本") + fact("独立观察", signs[r.origin], r.known_target ? "设定 " + r.known_target + "°C" : "不记录推测理由")}
 </div>
 ${btn("查看当天的方案与证据 ↗", "tab", "service", "solid")}
 </section>` +
    householdForecast()
  );
}
