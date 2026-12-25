const $ = (s) => document.querySelector(s);
const number = new Intl.NumberFormat("zh-CN");
const comma = (n) => (n == null ? "—" : number.format(n));
const pct = (n, d = 1) => (n == null ? "—" : (100 * n).toFixed(d) + "%");
const fixed = (n, d = 2) => (n == null ? "—" : Number(n).toFixed(d));
const signed = (n, d = 2) => (n == null ? "—" : (n > 0 ? "+" : "") + fixed(n, d));
const esc = (v) =>
  String(v)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const pad = (n) => String(n).padStart(2, "0");
const timeAt = (tick) =>
  tick == null || tick < 0 ? "—" : pad(Math.floor((tick % 144) / 6)) + ":" + pad((tick % 6) * 10);
const names = {
  mean: "历史均值",
  median: "中位数",
  mode: "众数",
  last: "最近一次",
  decay: "近期加权",
  linear: "正则回归",
  tree: "决策树",
  forest: "随机森林",
  boost: "梯度提升树",
  knn: "近邻",
  mlp: "小型神经网络",
  tabpfn: "TabPFN",
};
const plans = {
  statistics: "简单统计",
  core: "回归 · 基础特征",
  linear: "回归 · 已复核",
  novel: "回归 · 限制重复",
  strict: "回归 · 严格门槛",
  forest: "随机森林",
  tabpfn: "TabPFN",
};
const choices = {
  accept: "接受方案",
  decline: "拒绝方案",
  accept_update: "接受更新",
  reject_update: "保留原方案",
  reject_original: "拒绝原方案并停用",
  disable: "主动停用",
};
const modes = { off: "不开机", cool: "制冷", heat: "制热" };
const tasks = {
  start: {
    name: "是否开机",
    title: "开机概率误差",
    loss: "Brier 分数",
    measure: "开机准确率",
    places: 3,
    unit: "",
    control: "mean",
    detail:
      "卧室空调已关闭，住户傍晚首次进入卧室。预测随后 30 分钟内是否手动开机。Brier 分数是概率与实际 0 或 1 之差的平方均值，分类阈值为 50%。",
  },
  mode: {
    name: "冷暖模式",
    title: "制热概率误差",
    loss: "Brier 分数",
    measure: "模式准确率",
    places: 3,
    unit: "",
    control: "mean",
    detail:
      "仅选实际开机的有效日。预测住户选择制热的概率，低于 50% 判为制冷。只有一种模式的历史将回退为常量。",
  },
  setpoint: {
    name: "设定温度",
    title: "设温平均绝对误差",
    loss: "平均绝对误差",
    measure: "取整后 ±1°C",
    places: 3,
    unit: "°C",
    control: "median",
    detail:
      "只在用户实际设温的有效日评分。模型预测前看不到当天开机模式。平均误差用连续预测值计算，命中率则先按 1°C 挡位四舍五入。",
  },
  duration: {
    name: "使用时长",
    title: "使用时长平均绝对误差",
    loss: "平均绝对误差",
    measure: "误差 ≤10 分钟",
    places: 2,
    unit: " 分钟",
    control: "median",
    detail:
      "用户开机后至手动关机的时长。只评价能完整观察起止操作的使用段，中断和无法确认关机时间的记录不计为零。",
  },
  reach: {
    name: "达温耗时",
    title: "达温时间误差",
    loss: "平均绝对误差",
    measure: "误差 ≤10 分钟",
    places: 2,
    unit: " 分钟",
    control: "median",
    detail:
      "仅在连续观测到室温第一次进入设定值 ±1°C 的使用段评分。未达温、读数中断和关机时间未知的情况都不进入此项。",
  },
};
const titles = { compare: "模型对照", home: "全屋回放", service: "方案记录", method: "实验口径" };
const reason = {
  eligible: "有效触发",
  prior_uncertain: "无法确认首次进入",
  zone_unknown: "住户位置未知",
  no_live_entry: "未收到实时进入信号",
  ac_offline: "空调离线",
  not_confirmed_off: "无法确认空调已关",
  conflict: "温度计冲突",
  stale_temp: "室温读数过期",
  lost_log: "操作日志不完整",
  ambiguous_state: "设备状态不确定",
  missing_target: "设温缺失",
  start: "手动开机",
  no_start: "有机会但未开机",
};
const signs = {
  manual: "手动开机",
  no_start: "未开机",
  adjust: "手动改温",
  quick_stop: "很快手动关机",
  policy_only: "无独立反馈",
  unobserved: "无可用反馈",
};
const tabs = (key, items, selected, label, cls = "") =>
  `<div class="tabs ${cls}" role="group" aria-label="${label}">${Object.entries(items)
    .map(
      ([k, s]) =>
        `<button data-set="${key}" data-value="${esc(k)}" aria-pressed="${k === selected}">${esc(s)}</button>`,
    )
    .join("")}</div>`;
const select = (key, items, selected, label) =>
  `<label class="select"><span>${label}</span><select data-pick="${key}">${Object.entries(items)
    .map(([k, v]) => `<option value="${esc(k)}" ${selected === k ? "selected" : ""}>${esc(v)}</option>`)
    .join("")}</select></label>`;
const labelModel = (model, task) =>
  model === "mean" && ["start", "mode"].includes(task) ? "历史频率" : names[model];
const btn = (label, set, value, cls = "text-btn", other = "") =>
  `<button class="${cls}" data-set="${set}" data-value="${esc(value)}" ${other}>${label}</button>`;
const csvButton = (key, title = "导出 CSV") => btn(title + " ↓", "export", key, "export");
const actionLabel = (mode, target) => (mode && mode !== "off" ? modes[mode] + " " + target + "°C" : "不开机");
const ruleLabel = (rule) =>
  `室温 ${rule.mode === "cool" ? "≥" : "≤"} ${rule.trigger}°C 时，${actionLabel(rule.mode, rule.target)}`;
const group = () => catalog.groups[state.cohort];
const rawMetric = (r, task = state.task) =>
  task === "setpoint" ? pct(r.rounded_within_one) : pct(r.accuracy);
const scoreLabel = (value, task = state.task, precise = true) =>
  fixed(value, precise ? tasks[task].places : 2) + tasks[task].unit;
const fact = (title, value, note = "") =>
  `<div class="fact"><div>${title}</div><strong>${value}</strong>${note ? `<small>${note}</small>` : ""}</div>`;
const hint = (text) => `<div class="hint">${text}</div>`;
const empty = (message) => `<div class="empty">${esc(message)}</div>`;
function table(labels, rows, cls = "") {
  return `<div class="scroll" tabindex="0" aria-label="可横向查看完整数据表"><table class="${cls}"><thead><tr>${labels.map((h) => `<th scope="col">${h}</th>`).join("")}</tr></thead><tbody>${rows.map((row) => `<tr>${row.map((value, i) => (i ? `<td>${value}</td>` : `<th scope="row">${value}</th>`)).join("")}</tr>`).join("")}</tbody></table></div>`;
}
const hero = (num, title, subtitle, aside = "") =>
  `<div class="hero"><div><div class="eyebrow">${num}　/　${state.cohort === "year" ? "年度实验" : "异分布盲测"}　·　合成家庭</div><h1>${title}</h1><p>${subtitle}</p></div>${aside}</div>`;
const section = (title, sub = "", control = "") =>
  `<div class="section-head"><div><h2>${title}</h2>${sub ? `<p>${sub}</p>` : ""}</div>${control}</div>`;
function svg(w, h, title, marks) {
  return `<svg role="img" class="plot" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" xmlns="http://www.w3.org/2000/svg"><title>${esc(title)}</title>${marks}</svg>`;
}
const sf = (v) => Number(v.toFixed(2));
const textAt = (x, y, value, cls = "tick", anchor = "middle") =>
  `<text x="${sf(x)}" y="${sf(y)}" text-anchor="${anchor}" class="${cls}">${esc(value)}</text>`;
const line = (x1, y1, x2, y2, cls = "rail") =>
  `<line x1="${sf(x1)}" x2="${sf(x2)}" y1="${sf(y1)}" y2="${sf(y2)}" class="${cls}"/>`;
const point = (x, y, r, cls) => `<circle cx="${sf(x)}" cy="${sf(y)}" r="${r}" class="${cls}"/>`;
const path = (points, cls) =>
  `<path d="${points.map(([x, y], i) => (i ? "L" : "M") + sf(x) + "," + sf(y)).join(" ")}" fill="none" class="${cls}"/>`;
function download(rows, file) {
  const keys = [...new Set(rows.flatMap((r) => Object.keys(r)))];
  const cell = (x) => '"' + String(x ?? "").replaceAll('"', '""') + '"';
  const csv = [keys, ...rows.map((r) => keys.map((k) => r[k]))]
    .map((r) => r.map(cell).join(","))
    .join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = state.cohort + "-" + file + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}
