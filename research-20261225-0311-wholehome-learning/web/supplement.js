const collectionLabels = {
  telemetry: "传感器与设备",
  calendar: "日历或电价",
  profile: "家庭配置",
  health: "网关状态",
};
const labelsForUnits = {
  bool: "是 / 否",
  zone: "区域编号",
  mode: "模式编号",
  index: "序号",
  count: "数量",
  level: "档位",
  CNY: "元",
  "CNY/kWh": "元/kWh",
};
function fieldName(key, device, attribute) {
  return key === "home.battery.flow" ? "充放电功率" : attributes[attribute] || attribute;
}
function allFields() {
  const filter = ($("#field-search")?.value || "").trim().toLocaleLowerCase();
  const list = group().directory.fields;
  return list
    .map((c) => ({
      ...c,
      zone_name: rooms[c.room],
      device_name: deviceName[c.device],
      attribute_name: fieldName(c.channel, c.device, c.attribute),
    }))
    .filter((c) =>
      [c.channel, c.zone_name, c.device_name, c.attribute_name, c.unit]
        .join(" ")
        .toLowerCase()
        .includes(filter),
    );
}
function updateFields() {
  const fields = allFields(),
    tableBody = $("#field-body");
  if (!tableBody) return;
  $("#field-size").textContent = comma(fields.length) + " 项";
  $('[data-set="export"][data-value="fields"]').disabled = fields.length === 0;
  tableBody.innerHTML =
    fields
      .map(
        (c) => `<tr>
   <th scope="row">${c.zone_name}　${c.device_name} · ${c.attribute_name}<small>${esc(c.channel)}</small></th>
   <td>${collectionLabels[c.source]}</td><td>${labelsForUnits[c.unit] || esc(c.unit)}</td>
   <td>${comma(c.homes)}</td><td>${comma(c.varying_homes)}</td><td>${c.period_minutes} 分</td>
   <td>${comma(c.observed)}</td><td>${pct(c.missing, 2)}</td></tr>`,
      )
      .join("") || '<tr><td colspan="8">没有匹配的采样字段。可以试试“厨房”或“空调”。</td></tr>';
}
function fieldCatalog() {
  const g = group(),
    d = g.directory;
  return `<section class="panel lower">
  ${section("全屋都采了哪些信号？", comma(d.points) + " 条实际读数，不含网关状态。记录了 " + comma(d.edges.person) + " 条模拟个人指令和 " + comma(d.edges.device) + " 条设备状态变化。", csvButton("fields", "导出所选字段"))}
  <div class="filter"><label for="field-search">按房间、设备或字段搜索</label>
  <input type="search" id="field-search" placeholder="例如 浴霸、温度、pv" autocomplete="off"><span id="field-size" role="status"></span></div>
  <div class="scroll inspector" tabindex="0" aria-label="全屋采样目录">
  <table><thead><tr>${["区域 / 信号", "来源", "单位", "安装户数", "有变化户数", "周期", "有效读数", "缺测率"].map((t) => `<th scope="col">${t}</th>`).join("")}</tr></thead><tbody id="field-body"></tbody></table></div>
  ${hint("缺测率按已安装设备的计划采样次数计算。未安装的设备和非采样时刻不算丢包。有变化户数指同一家庭在观测期内出现过不同值。家庭月预算在户内固定。")}
  </section>`;
}

function populationView() {
  if (!["start", "setpoint"].includes(state.task)) return "";
  const rows = group().population.filter((r) => r.task === state.task);
  const find = (domain, n, method) =>
    rows.find(
      (r) => r.domain === domain && r.n === n && r.method === (method || (n ? "adjusted" : "population")),
    );
  const describe = (r) => (r.n ? "[" + signed(r.lower, 3) + ", " + signed(r.upper, 3) + "]" : "参考值");
  const show = (v) => fixed(v, 3) + (state.task === "setpoint" ? "°C" : "");
  return `<section class="panel lower">
  ${section("本户的记录增加了多少信息？", "先用其他 1,000 户各 15 条历史拟合室温与选择的关系，再用新住户自己的记录校正。以下是补充分析。")}
  <div class="strip">${fact("只用其他家庭", show(find("matched", 0).loss)) + fact("加本户 15 条校正", show(find("matched", 15).loss)) + fact("误用别家的校正值", show(find("matched", 15, "other_adjustment").loss))}</div>
  ${hint("三项均为" + tasks[state.task].loss + "，越低越好。参考家庭与本组采用同一种模拟机制，随机种子独立。")}
  <details id="personal-history"><summary>从 1 条到 15 条，以及参考人群改变后</summary>
  ${table(
    ["本户记录", "同类参考家庭", "变化 95% 区间", "换一组参考家庭", "变化 95% 区间"],
    [0, 1, 3, 5, 10, 15].map((n) => {
      const a = find("matched", n),
        b = find("shifted", n);
      return [n + " 条", fixed(a.loss, 3), describe(a), fixed(b.loss, 3), describe(b)];
    }),
  )}
  <p>参考人群提供 15,000 条历史。按当前室温找最接近的 100 条记录，同距离全部保留。开机取平均频率，设温取中位数。再根据本户过去的预测偏差调整，校正幅度乘以 n / (n + 5)。</p>
  ${hint("只改变前 15 条中可用的最近 n 条，测试日期始终为第 16 至 29 条。区间为相对同列 0 条参考值的误差变化，按目标家庭重采样。更换参考家庭只改变数据生成机制及参考样本。错误配对只用来检查个人信息是否有用。")}
  ${csvButton("population", "导出个人校正对照")}
  </details></section>`;
}
function strata() {
  const g = group();
  if (state.task !== "setpoint") return "";
  const rows = g.personal.filter((r) => r.task === "setpoint" && r.control === "median");
  const find = (model, group) => rows.find((r) => r.model === model && r.group === group);
  const all = find("tabpfn", "all");
  const names = { one_mode: "仅一种模式", both_modes: "两种模式都有", all: "全部家庭" };
  const pivot = (data, labels) =>
    table(
      ["前 15 条的模式", "户数", "中位数", "TabPFN", "TabPFN 胜出户占比"],
      Object.entries(labels).map(([k, label]) => {
        const tab = data.find((r) => r.group === k && r.model === "tabpfn"),
          control = data.find((r) => r.group === k && r.model === "median");
        return [label, comma(tab.homes), fixed(control.loss, 3), fixed(tab.loss, 3), pct(tab.win)];
      }),
    );
  const local = {
    median: "个人中位数",
    indoor5: "室温最接近的 5 次",
    mode_median: "按冷暖模式取中位数",
    routed: "按历史模式数选模型",
    forest: "随机森林",
    tabpfn: "TabPFN",
  };
  const rep = g.replication.filter(
    (r) => r.task === "setpoint" && r.control === "tabpfn" && r.group === "all",
  );
  return `<section class="panel lower">
 ${section("哪些家庭的设温预测改善了？", "对每户分别计算 14 次设温的平均绝对误差（°C），误差更低的一方胜出。")}
 <div class="strip">${fact("TabPFN 胜出", pct(all.win), "与个人中位数比较") + fact("两者持平", pct(all.tie), "误差差值不超过百万分之一度") + fact("个人中位数胜出", pct(1 - all.win - all.tie), "按户比较")}</div>
 ${pivot(rows, names)}
 ${hint("根据训练期真实手动操作中的冷暖模式分组。做设温预测时，不会提前知道当天模式。")}
 <details><summary>后来首次换模式时，误差有多大？</summary>
 ${pivot(rows, { same_mode: "前后同模式", new_mode: "以后出现新模式" })}
 ${hint("此处只拆分训练期仅有一种模式的家庭。事后用测试期的模式解释误差，不能预先据此挑选模型。")}</details>
 ${
   rep.length
     ? `<details><summary>在 ${comma(rep[0].homes)} 户新家庭上复验更简单的统计方法</summary>
 ${table(
   ["方法", "平均误差", "取整后 ±1°C", "减去 TabPFN", "配对 95% 区间"],
   Object.entries(local).map(([k, label]) => {
     const v = rep.find((v) => v.model === k);
     return [
       label,
       fixed(v.loss, 3),
       pct(v.hit),
       k === "tabpfn" ? "—" : signed(v.delta, 3),
       k === "tabpfn" ? "—" : "[" + signed(v.lower, 3) + ", " + signed(v.upper, 3) + "]",
     ];
   }),
 )}
 <p>另取相同生成机制、不同随机种子的家庭。事先固定以室温最接近的 5 次历史设温中位数对比 TabPFN，其他方法用作补充。各户都有 15 次历史，随后预测 14 次。</p>
 ${hint("分模式法按今天室温最接近的历史模式温度中位数选取冷暖，再取该模式的设温中位数。按历史模式数选模型时，两种模式都出现才用 TabPFN。后两种方法额外使用历史操作模式。")}
 </details>`
     : ""
 }</section>`;
}
function breadthDetails(data) {
  const rows = data.pairs.filter((v) => v.task === state.task && v.features === "whole");
  const [lo, hi] = data.installed;
  return `<details id="breadth"><summary>把全屋读数都交给模型，误差会怎样？</summary>
  <p>每户安装或可见的字段有 ${lo} 至 ${hi} 项。在基础 5 项上加入其他可见字段，保留决策当时已经收到且未过期的最近一次读数。缺失值和常量列只根据训练期处理。</p>
  ${table(
    ["模型", "基础 5 项", "加全屋读数", "误差变化", "配对 95% 区间", "加入后更准的户数占比"],
    rows.map((v) => [
      names[v.model],
      fixed(v.core, 3),
      fixed(v.loss, 3),
      signed(v.delta, 3),
      "[" + signed(v.lower, 3) + ", " + signed(v.upper, 3) + "]",
      pct(v.win),
    ]),
  )}
  ${hint("与上表同户、同日配对。变化为全屋输入减去基础 5 项，正值表示误差变大。此项为补充实验，未利用模拟器的隐藏偏好。")}
  ${csvButton("breadth", "导出全屋输入对照")}
  </details>`;
}
function jointView() {
  if (!["start", "setpoint"].includes(state.task)) return "";
  const trial = group().joint,
    hist = trial.activation_histogram;
  const rows = trial.metrics.filter((r) => r.group === "all");
  const always = trial.metrics.find(
    (r) => r.group === "always_start" && r.method === "tabpfn" && r.cut === 0.8,
  );
  const methods = {
    statistics: "个人频率与中位数",
    nearby: "室温近邻与分模式中位数",
    forest: "随机森林",
    tabpfn: "TabPFN",
  };
  return `<section class="panel lower">
  ${section("如果总共只观察 15 次呢？", "统一使用每户前 15 次开机机会。只有开了空调的那几次，才能学到制冷、制热和设温偏好。")}
  <div class="strip">${fact("每次都开机", comma(hist[15] || 0) + " 户") + fact("开过也没开过", comma(trial.homes - (hist[0] || 0) - (hist[15] || 0)) + " 户") + fact("一次都没开", comma(hist[0] || 0) + " 户")}</div>
  <details id="joint"><summary>同时猜对开机、冷暖和设温，有多难？</summary>
  ${always?.actions ? hint("前 15 次全都开机的家庭，开机分数固定为 1。随后 " + comma(always.opportunities) + " 次中，实际开机占 " + pct(always.demand / always.opportunities) + "，TabPFN 组合指令完整命中占 " + pct(always.precision) + "。") : ""}
  <p>在接下来的 ${comma(rows[0].opportunities)} 次机会里，用户有 ${comma(rows[0].demand)} 次手动开机。这里只对照事后记录，没有向用户提出方案或执行动作。</p>
  ${table(
    ["方法", "开机分数门槛", "建议开机", "完整命中", "建议命中率", "需求覆盖率", "建议误开率"],
    rows.map((r) => [
      methods[r.method],
      fixed(r.cut, 1),
      comma(r.actions),
      comma(r.hits),
      pct(r.precision),
      pct(r.coverage),
      pct(r.false_start),
    ]),
  )}
  ${hint("完整命中要求用户实际开机、冷暖正确、设温取整后相差不超过 1°C。命中率和误开率按建议开机次数计算，覆盖率按实际开机次数计算。分数门槛只筛选开机意愿。无开机历史时不建议设温。")}
  ${hint("近邻法用室温最接近的 5 次机会估计开机频率，再按当前室温与历史冷暖模式各自的室温中位数选模式，取该模式的设温中位数。导出表还分列全部开机与有未开机记录的家庭。")}
  ${csvButton("joint", "导出同一批机会的对照")}
  </details></section>`;
}
function uniqueHistories() {
  const rows = group().extra.modes.filter((r) => ["median", "tabpfn"].includes(r.model));
  return `<h3>只看两种选法实际选出不同历史的家庭</h3>
 ${table(
   ["模式", "方法", "户数", "混合", "同模式", "同模式减混合", "95% 区间"],
   rows.map((r) => [
     modes[r.group],
     names[r.model],
     r.different,
     fixed(r.mixed, 3),
     fixed(r.specific, 3),
     signed(r.delta, 3),
     "[" + signed(r.lower, 3) + ", " + signed(r.upper, 3) + "]",
   ]),
 )}
 ${hint("这项事后分析只保留训练日期确实不同、预测日期相同的家庭。数值为设温平均绝对误差（°C）。")}`;
}

function coverageView() {
  const d = group().extra.coverage,
    labels = {
      no_cue: "缺少有效触发",
      no_approval: "无已批准方案",
      not_triggered: "未到触发条件",
      mode_miss: "冷暖不符",
      target_miss: "设温偏差",
      successful: "成功满足",
    };
  return `<section class="panel lower">
 ${section("哪些需求没有被自动化满足？", "固定查看简单统计方案，按全部 " + comma(d.natural) + " 次自然开机需求计算。")}
 <div class="pair-bars funnel">${Object.entries(labels)
   .map(
     ([k, v]) =>
       `<div><span>${v}</span><div class="track"><i style="width:${100 * d.share[k]}%"></i></div><b>${pct(d.share[k], d.share[k] < 0.01 ? 3 : 1)}</b><small>${comma(d.counts[k])} 次</small></div>`,
   )
   .join("")}</div>
 ${hint("每次需求只计入一项。无已批准方案包括首次评审结束前 " + comma(d.no_approval.before_review) + " 次、评审后尚未首次采用 " + comma(d.no_approval.before_accept) + " 次、停用后等待重新批准 " + comma(d.no_approval.after_stop) + " 次。另有 " + comma(d.unwanted) + " 次无需求却开机，单独统计。")}
 ${startupView()}
 ${changeView()}
 ${group().outcomes ? evidenceDetails(group().outcomes) : ""}
 </section>`;
}
function changeView() {
  const shift = group().shift,
    alarms = group().alerts,
    first = shift[0];
  return `<details id="shift"><summary>住户悄悄改变偏好后，旧方案去了哪里？</summary>
    <p>本组有 ${comma(first.changed)} 户被设定为中途改变温度偏好，其中 ${comma(first.active_at_shift)} 户在变化时已有生效方案。下表只跟踪这些家庭当时的版本，记录首次更新或停用。</p>
    ${table(
      ["变化后", "接受更新", "停用原版", "仍保留原版", "原版执行", "原版失误", "没有可见纠正"],
      shift.map((r) => [
        r.days + " 天",
        r.updated + " 户",
        r.stopped + " 户",
        r.retained + " 户",
        comma(r.actions),
        comma(r.misses),
        comma(r.silent_misses),
      ]),
    )}
    ${hint("首日为偏好改变当天。停用后即使重新接受也只计入停用。失误按模拟意愿核对，末列包括仅有系统动作或未收到用户操作记录的失误。用户未解释原因，不能将每次停用都归因于偏好改变。")}
    ${csvButton("shift", "导出偏好变化对照")}
    </details>
    <details id="alerts"><summary>能凭过去的手动纠正，提前发现失误吗？</summary>
    <p>只看同一版本过去 ${alarms.age} 天内最近 ${alarms.depth} 次自动开机。调温或快速关机算一次可见纠正。统计本次开机前就满足条件的执行记录。</p>
    ${table(
      ["过去的纠正", "执行次数", "本次失误率", "95% 区间", "覆盖全部失误的比例", "本次又有纠正"],
      alarms.metrics.map((r) => [
        r.minimum_prior_corrections ? "至少 " + r.minimum_prior_corrections + " 次" : "全部执行",
        comma(r.actions),
        pct(r.risk),
        "[" + pct(r.lower) + ", " + pct(r.upper) + "]",
        pct(r.miss_recall),
        pct(r.visible_rate),
      ]),
    )}
    ${hint("各行从上到下逐步收紧条件，记录会重叠。分母包括首次执行。失误标签来自模拟器，只用于回看。此项没有改变任何方案，也没有向用户发出提醒。")}
    ${csvButton("alerts", "导出纠正与失误统计")}
    </details>`;
}
function startupView() {
  const rows = group().startup;
  const labels = {
    statistics: "默认条件",
    "statistics-n30": "至少 30 天",
    "statistics-n60": "至少 60 天",
    "statistics-precision90": "证据门槛 90%",
    "statistics-checks10": "至少 10 次核验",
    "statistics-days14": "至少验证 14 天",
  };
  return `<details id="startup"><summary>从 15 天延长到 30 或 60 天，会更准吗？</summary>
    <p>针对同一批 ${comma(rows[0].homes)} 户，每次只改变简单统计方案的一项要求。前两项变动同时增加开机机会和同一冷暖模式下的有效记录天数。</p>
    ${table(
      ["试验条件", "年内收到过推送", "首次推送中位日", "60 天内收到", "执行次数", "执行命中率", "需求覆盖率"],
      rows.map((r) => [
        labels[r.method],
        comma(r.ever_offered) + " 户",
        r.first_day_if_offered,
        pct(r.offered_by_60),
        comma(r.actions),
        pct(r.accuracy),
        pct(r.coverage),
      ]),
    )}
    ${hint("默认至少 15 个有效日，再验证至少 7 天、取得至少 6 次可评分的预测，加权支持率达到 80%。中位日只统计收到过推送的家庭，60 天内收到的比例以全部家庭为分母。各行均为事后对照。")}
    ${csvButton("startup", "导出六组启动条件")}
  </details>`;
}
function evidenceDetails(report) {
  const c = report.comparison,
    stages = report.statistics_stages,
    cal = report.statistics_screen_by_version;
  const dates = stages.offered.cumulative;
  const heads = { candidate: "形成候选", offered: "收到推送", approved: "用户接受", executed: "自动开机" };
  const intervals = {
    "80to90": "80% 至不足 90%",
    "90to100": "90% 至不足 100%",
    100: "100%",
    all: "全部版本",
  };
  return `<details><summary>第 15 天有多少户真的用上了自动化？</summary>
 ${table(
   ["截至", "形成候选", "收到推送", "用户接受", "自动开机"],
   dates.map((r, i) => [
     "第 " + r.day + " 天",
     ...Object.keys(heads).map((k) => pct(stages[k].cumulative[i].fraction)),
   ]),
 )}
 ${hint("全体 " + comma(report.households) + " 户中至少达到过该阶段一次的比例，按自然日累计。首次自动开机必须晚于首次同意。")}
 </details>
 <details><summary>外部证据全部支持，就一定能持续命中吗？</summary>
 ${table(
   ["推送前加权命中率", "版本数", "批准前 6 次", "批准后 6 次", "执行满 6 次的中位天数"],
   Object.entries(intervals)
     .filter(([k]) => cal[k])
     .map(([k, label]) => [
       label,
       comma(cal[k].n),
       pct(cal[k].before),
       pct(cal[k].after),
       cal[k].next_six_median_days + " 天",
     ]),
 )}
 ${hint("只分析简单统计方案中前后都具备足够记录的获批版本。两段均用模拟隐藏意愿核验，这里按版本等权，上方对照按家庭等权。小样本组不能代表长期表现。")}
 </details>
 <details><summary>TabPFN 与简单统计满足的是同一批需求吗？</summary>
 <div class="strip">${fact("共同命中", comma(c.both_hit) + " 次", "同一户同一天") + fact("仅简单统计命中", comma(c.only_statistics_hit) + " 次") + fact("仅 TabPFN 命中", comma(c.only_tabpfn_hit) + " 次")}</div>
 <p>共有 ${comma(c.more_for_statistics)} 户使用简单统计时命中次数更多，${comma(c.more_for_tabpfn)} 户使用 TabPFN 时更多，${comma(c.same_hit_count)} 户命中次数相同。两种方法共在 ${comma(c.both_on)} 个家庭日同时触发，其中 ${comma(c.different_command)} 个家庭日选择的指令不同。</p>
 ${hint("对照使用扩展后全部 " + comma(report.households) + " 户，逐日比较同一户在两条模拟分支上首次自动下发的模式与设温，统一按自然开机意愿评分。")}
 </details>`;
}
function impactView() {
  const g = group();
  if (state.plan === "statistics") return "";
  const extended = state.panel === "all" && g.extended.length;
  if (state.panel === "all" && !extended) return "";
  const effects = (extended ? g.extended.filter((r) => r.panel === "full") : g.extra.service).filter(
    (r) => r.plan === state.plan,
  );
  const labels = {
    accuracy: "执行命中率",
    coverage: "需求覆盖率",
    unwanted: "误开率",
    adoption: "用户采用率",
    savings_per_home: "净省操作次数 / 户",
    delta_cost: "电费变化 / 户",
  };
  return `<details><summary>${plans[state.plan]} 和简单统计相差多少？</summary>
 ${table(
   ["指标", "简单统计", "本方案", "差异", "配对 95% 区间"],
   effects.map((r) => {
     const rate = !["delta_cost", "savings_per_home"].includes(r.metric);
     const fmt = (v) => (rate ? pct(v) : fixed(v, 2));
     const diff = (v) => signed(v * (rate ? 100 : 1), 2);
     return [
       labels[r.metric],
       fmt(r.statistics),
       fmt(r.arm),
       diff(r.delta),
       "[" + diff(r.lower) + ", " + diff(r.upper) + "]",
     ];
   }),
 )}
 ${hint("差异为本方案减去简单统计，前四项单位为百分点。按户配对重采样，每次重新计算全组累计比率。净省操作不计审阅成本，电费按模拟电价计算，单位为元。")}
 </details>`;
}
