import { rooms, spaceDevices } from "./space-layout.js";
const ids = {
  light: "light.qyzl_living_room_main",
  ac: "climate.qyzl_living_room",
  curtain: "cover.qyzl_bedroom_curtain",
  door: "binary_sensor.qyzl_entrance_door",
  arrive: "automation.qyzl_arrive_home",
  night: "automation.qyzl_night_mode",
  trace: "sensor.qyzl_dispatch_trace",
  wan: "binary_sensor.qyzl_wan_online",
  ir: "button.qyzl_ir_power",
  acceptance: "sensor.qyzl_ir_acceptance",
};
const roomButtons = (attribute) => Object.entries(rooms).map(([id, room]) =>
  `<button type="button" ${attribute}="${id}" aria-pressed="false"><i></i>${room}<small></small></button>`).join("");
const roomDevices = Object.fromEntries(Object.keys(rooms).map((room) => [room,
  spaceDevices.filter((device) => device.room === room).map((device, index) => ({ ...device, pin: index + 1 }))
]));
const officialDevices = new Map(spaceDevices.filter((device) => device.native).map((device) => [device.id, device]));
const statusLabels = { running: "调度中", done: "已回执", blocked: "已拦截", partial: "部分完成", idle: "等待触发" };
const empty = (state) => !state || ["unknown", "unavailable"].includes(state.state);

class QuanyuSpaceCard extends HTMLElement {
  setConfig(config) {
    this.deviceLinks = config.device_links ?? [];
    this.spacePreview = config.space_preview === true;
    if (this.shadowRoot) {
      this.renderMode();
      this.refresh();
    }
  }

  getCardSize() { return 8; }

  set hass(value) {
    this._hass = value;
    if (this.isConnected && this.shadowRoot) this.refresh();
  }

  connectedCallback() {
    if (!this.shadowRoot) this.init();
    this.refresh();
    this.loadScene();
  }

  disconnectedCallback() {
    if (!this.scene) return;
    this.scene.dispose();
    this.scene = undefined;
    const canvas = this.$("canvas");
    canvas.replaceWith(canvas.cloneNode());
  }

  $(selector) { return this.shadowRoot.querySelector(selector); }

  init() {
    this.room = "01";
    this.userRoom = "04";
    this.scenario = "local";
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
      <link rel="stylesheet" href="${new URL("./space-card.css", import.meta.url)}">
      <ha-card class="${this.spacePreview ? "preview" : ""}">
        <header>
          <div>
            <h2>${this.spacePreview ? "空间模型预览" : "全域智联 · 空间控制"}</h2>
            <p>${this.spacePreview ? "独立浏览房间几何与空间布局。" : "在 Home Assistant 里查看房间、控制设备、追踪 CYD 网关执行结果。"}</p>
          </div>
          <span class="badge">${this.spacePreview ? "演示模型 · 模拟数据" : "浏览器模拟"}</span>
        </header>
        <div class="workspace">
          <div class="visual">
            <div class="stage">
              <div class="viewport" aria-label="住宅 3D 场景">
                <canvas aria-hidden="true"></canvas>
                <div class="overlay">${roomButtons("data-room")}${Object.values(roomDevices).flat().map(({ id, room, name, pin }) =>
                  `<button type="button" class="hotspot" data-device-point="${id}" data-entity="${id}" data-at="${room}" title="${name}" aria-label="${name}" hidden>${pin}</button>`).join("")}</div>
                <div class="fallback" hidden>${roomButtons("data-select")}</div>
              </div>
              <div class="stage-tools">
                <span class="stage-network"><b>${this.spacePreview ? "空间模型" : "HA 本地控制"}</b><span id="scene-wan">${this.spacePreview ? "演示几何 · 模拟位置" : ""}</span></span>
                <div class="stage-actions" aria-label="视角">
                  <button type="button" data-view="perspective" aria-pressed="true">立体</button>
                  <button type="button" data-view="top" aria-pressed="false">俯视</button>
                  <button type="button" data-view="room" aria-pressed="false">房间特写</button>
                </div>
              </div>
              <footer class="stage-footer"><span>${this.spacePreview ? "拖动旋转 · 选择房间 · 切换视角" : "拖动旋转 · 点房间移动蓝色小人"}</span><span class="legend"><i></i> 在线 <i class="warm"></i> 调度 <i class="lost"></i> 离线</span></footer>
            </div>
            <nav class="room-picker" aria-label="选择房间">${roomButtons("data-select")}</nav>
            <small class="avatar-status"><i></i><span id="avatar-location" role="status">用户在玄关</span></small>
          </div>
          <aside class="inspector">
            <div class="inspector-head"><h3 id="room-name"></h3><span class="badge" id="gateway-status"></span></div>
            <div class="room-links"><a id="gateway-link" class="gateway-link"></a><small id="device-count"></small></div>
            <div id="device-list" class="device-list"></div>
            
            <p class="inspector-hint">点设备名打开 HA 实体详情。房间特写中的编号对应设备列表。</p>
          </aside>
        </div>
        <p class="preview-note" hidden>当前房间几何、家具和设备锚点均为演示数据；此视图不代表已接入持久空间孪生模型、真实测绘几何或现场定位。</p>
        <a class="preview-back" href="/lovelace/spaces" hidden>返回空间与实体 ↗</a>
        <section class="dispatch" aria-labelledby="dispatch-heading">
          <div class="dispatch-head"><h3 id="dispatch-heading">场景验证</h3></div>
          <nav class="scenarios" aria-label="选择演示场景">
            <button type="button" data-scenario="local" aria-pressed="true"><strong>本地联动</strong><small>断开外网，再触发开门</small></button>
            <button type="button" data-scenario="fault" aria-pressed="false"><strong>单网关掉线</strong><small>看哪些动作还能执行</small></button>
            <button type="button" data-scenario="retrofit" aria-pressed="false"><strong>存量电视改造</strong><small>红外试发，记录人工验收</small></button>
          </nav>
          <div class="scenario-panel">
            <div id="scenario-copy" aria-live="polite"></div>
            <div class="tools" data-panel="local">
              <button type="button" data-action="wan"></button>
              <button type="button" class="primary" data-action="door"></button>
              <button type="button" data-action="night">运行夜间联动</button>
            </div>
            <div class="tools" data-panel="fault" hidden>
              <button type="button" data-action="gateway"></button>
              <button type="button" class="primary" data-action="night">运行夜间联动</button>
            </div>
            <div class="tools" data-panel="retrofit" hidden>
              <button type="button" class="primary" data-action="ir">试发电视电源键</button>
              <button type="button" data-action="confirm-ir">记录现场响应</button>
            </div>
          </div>
          <div class="trace-heading" aria-live="polite"><strong id="trace-title"></strong><span class="badge" id="trace-status"></span></div>
          <div class="trace" aria-label="执行步骤"></div>
          <p class="notice" aria-live="polite" hidden></p>
          <div class="native-links"><a href="/config/automation/edit/qyzl_arrive_home">编辑回家规则 ↗</a><a href="/lovelace/automations">HA 联动与活动 ↗</a></div>
        </section>
      </ha-card>`;
    this.renderMode();
    this.shadowRoot.addEventListener("click", (event) => this.onClick(event));
  }

  renderMode() {
    if (!this.shadowRoot) return;
    const preview = this.spacePreview === true;
    this.$("ha-card").classList.toggle("preview", preview);
    this.$("h2").textContent = preview ? "空间模型预览" : "全域智联 · 空间控制";
    this.$("header p").textContent = preview ? "独立浏览房间几何与空间布局。" : "在 Home Assistant 里查看房间、控制设备、追踪 CYD 网关执行结果。";
    this.$("header .badge").textContent = preview ? "演示模型 · 模拟数据" : "浏览器模拟";
    this.$(".stage-network b").textContent = preview ? "空间模型" : "HA 本地控制";
    this.$("#scene-wan").textContent = preview ? "演示几何 · 模拟位置" : "";
    this.$(".stage-footer > span").textContent = preview ? "拖动旋转 · 选择房间 · 切换视角" : "拖动旋转 · 点房间移动蓝色小人";
    this.$(".preview-note").hidden = !preview;
    this.$(".preview-back").hidden = !preview;
  }

  async loadScene() {
    if (this.scene || this.loading) return;
    this.loading = true;
    try {
      const { makeScene } = await import("./space-scene.js");
      if (this.isConnected) {
        this.scene = makeScene(this.$("canvas"), this.$(".overlay"), (room) => {
          this.$("#avatar-location").textContent = `用户在${rooms[room]}`;
        });
        this.scene.moveUser(this.userRoom);
        this.scene.view(this.$('[data-view][aria-pressed="true"]').dataset.view, this.room);
        this.refresh();
      }
    } catch (error) {
      console.warn("QYZL 3D unavailable", error);
      if (!this.isConnected) return;
      this.$(".stage").classList.add("no-webgl");
      this.$(".fallback").hidden = false;
      this.$(".stage-footer span").textContent = "3D 不可用 · 可在平面图选择房间";
    } finally {
      this.loading = false;
    }
  }

  moreInfo(id) {
    this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: id }, bubbles: true, composed: true }));
  }

  isOnline(room) { return this._hass?.states[`binary_sensor.qyzl_cyd_${room}_online`]?.state === "on"; }

  async call(domain, service, entity, data = {}) {
    if (!this._hass || this.pending) return;
    this.pending = true;
    this.setNotice("");
    this.refresh();
    try {
      await this._hass.callService(domain, service, data, { entity_id: entity });
    } catch (error) {
      this.setNotice(error?.message || "指令未完成，请查看链路回执。");
    } finally {
      this.pending = false;
      this.refresh();
    }
  }

  setNotice(message) {
    this.$(".notice").textContent = message;
    this.$(".notice").hidden = !message;
  }

  onClick(event) {
    const button = event.target.closest("button");
    if (!button) return;
    const { room, select, view, entity, action, scenario, target } = button.dataset;
    if (room || select) {
      this.room = room || select;
      if (this.room !== this.userRoom) {
        this.userRoom = this.room;
        this.$("#avatar-location").textContent = this.scene ? `用户前往${rooms[this.room]}` : `用户在${rooms[this.room]}`;
        this.scene?.moveUser(this.room);
      }
      this.scene?.view(this.$('[data-view][aria-pressed="true"]').dataset.view, this.room);
      this.refresh();
    } else if (scenario) {
      this.scenario = scenario;
      if (scenario === "retrofit") {
        this.room = "01";
        this.scene?.view(this.$('[data-view][aria-pressed="true"]').dataset.view, this.room);
      }
      this.refresh();
    } else if (view) {
      for (const option of this.shadowRoot.querySelectorAll("[data-view]")) {
        option.setAttribute("aria-pressed", String(option === button));
      }
      this.scene?.view(view, this.room);
      this.refresh();
    } else if (entity) {
      this.moreInfo(entity);
    } else if (action === "native-light") {
      this.call("light", this._hass.states[target]?.state === "on" ? "turn_off" : "turn_on", target);
    } else if (action === "door") {
      this.call("button", "press", "button.qyzl_simulate_door");
    } else if (action === "wan") {
      this.call("button", "press", "button.qyzl_simulate_wan");
    } else if (action === "confirm-ir") {
      this.call("button", "press", "button.qyzl_confirm_ir");
    } else if (action === "gateway") {
      this.call("button", "press", "button.qyzl_simulate_gateway");
    } else if (action === "night") {
      this.call("automation", "trigger", ids.night);
    } else if (action === "light") {
      this.call("light", "toggle", ids.light);
    } else if (action === "ac") {
      const cooling = this._hass.states[ids.ac]?.state === "cool";
      this.call("climate", "set_hvac_mode", ids.ac, { hvac_mode: cooling ? "off" : "cool" });
    } else if (action === "curtain") {
      const opened = this._hass.states[ids.curtain]?.state !== "closed";
      this.call("cover", opened ? "close_cover" : "open_cover", ids.curtain);
    } else if (action === "ir") {
      this.call("button", "press", ids.ir);
    }
  }

  describe(id, state) {
    if (id === ids.ir) return "电视状态未知";
    if (empty(state)) return "状态未知";
    if (id === ids.light) return state.state === "on" ? `已开 · ${Math.round((state.attributes.brightness ?? 255) / 255 * 100)}%` : "已关";
    if (id === ids.ac) {
      if (state.state === "off") return "已关";
      return `${{ cool: "制冷", heat: "制热" }[state.state] ?? state.state} · ${state.attributes.temperature} °C`;
    }
    if (id === ids.curtain) {
      return { opening: "开启中", closing: "关闭中", closed: "已合上" }[state.state] ?? `已打开 · ${state.attributes.current_position ?? 100}%`;
    }
    if (id === ids.door) return state.state === "on" ? "已开" : "已关";
    if (officialDevices.has(id)) {
      if (id.startsWith("light.")) return state.state === "on" ? "已开" : "已关";
      if (id === "binary_sensor.fridge_door") return state.state === "on" ? "冰箱门打开" : "冰箱门关闭";
      if (id === "binary_sensor.kitchen_motion") return state.state === "on" ? "检测到活动" : "无活动";
      if (id.startsWith("media_player.")) return { playing: "播放中", paused: "已暂停", idle: "空闲", off: "已关", on: "已开", standby: "待机" }[state.state] ?? state.state;
    }
    return `${state.state} ${state.attributes.unit_of_measurement ?? ""}`.trim();
  }

  control(id, state) {
    if (id === ids.light) return ["light", state?.state === "on" ? "关灯" : "开灯"];
    if (id === ids.ac) return ["ac", state?.state === "cool" ? "关闭制冷" : "打开制冷"];
    if (id === ids.curtain) return ["curtain", state?.state === "closed" ? "打开" : "合上"];
    if (id === ids.ir) return ["ir", "发射红外"];
    if (officialDevices.has(id) && id.startsWith("light.")) return ["native-light", state?.state === "on" ? "关灯" : "开灯"];
    return [];
  }

  refresh() {
    if (!this._hass) return;
    const states = this._hass.states;
    const trace = states[ids.trace];
    const steps = trace?.attributes.steps ?? [];
    const busy = this.pending || trace?.state === "running";
    const active = steps.find((step) => step.status === "running")?.gateway;
    const failed = steps.find((step) => step.status === "blocked")?.gateway;
    const used = new Set(steps.map((step) => step.gateway));
    const open = states[ids.door]?.state === "on";
    const hasGateway = this.room !== "05";
    const online = this.isOnline(this.room);
    const summaries = {
      "01": states[ids.light]?.state === "on" ? this.describe(ids.light, states[ids.light]).replace("已开 · ", "灯 ") : "灯关",
      "02": states["light.study_spotlights"]?.state === "on" ? "灯开" : "灯关",
      "05": states["light.kitchen_spotlights"]?.state === "on" ? "灯开" : "灯关",
      "03": states[ids.curtain]?.state === "closed" ? "帘关" : states[ids.curtain]?.state === "closing" ? "帘关闭中" : "帘开",
      "04": open ? "门开" : "门关",
    };
    const focused = this.$('[data-view="room"]').getAttribute("aria-pressed") === "true";
    const activeDevice = steps.find((step) => step.status === "running")?.entity;
    for (const pin of this.shadowRoot.querySelectorAll("[data-device-point]")) {
      pin.hidden = !focused || pin.dataset.at !== this.room;
      const id = pin.dataset.devicePoint;
      const unavailable = officialDevices.has(id) ? empty(states[id]) : !online;
      pin.dataset.status = id === activeDevice ? "active" : unavailable ? "offline" : "online";
    }
    for (const button of this.shadowRoot.querySelectorAll("button[data-room], button[data-select]")) {
      const id = button.dataset.room || button.dataset.select;
      if (button.dataset.room) button.hidden = focused;
      button.setAttribute("aria-pressed", String(id === this.room));
      button.dataset.status = id !== "05" && !this.isOnline(id) ? "offline" : id === active ? "active" : used.has(id) ? "used" : "online";
      button.querySelector("small").textContent = id !== "05" && !this.isOnline(id) ? "离线" : summaries[id];
    }
    this.$("#room-name").textContent = rooms[this.room];
    const status = this.$("#gateway-status");
    status.textContent = hasGateway ? (online ? "网关在线" : "网关离线") : "HA 官方设备";
    status.dataset.status = hasGateway ? (online ? "done" : "blocked") : "";
    const gateway = this.$("#gateway-link");
    gateway.hidden = !hasGateway;
    gateway.href = hasGateway ? `/config/devices/device/qyzl-cyd-${this.room}` : "";
    gateway.textContent = hasGateway ? `CYD-${this.room} 网关详情 ↗` : "";
    const devices = roomDevices[this.room].map((device) => ({
      ...device, link: this.deviceLinks.find((link) => link.entities[0] === device.id),
    }));
    const added = this.deviceLinks.filter((link) => link.gateway === this.room && !devices.some((device) => device.id === link.entities[0]));
    for (const link of added) devices.push({ id: link.entities[0], name: link.name, link });
    this.$("#device-count").textContent = `${devices.length} 个设备`;
    const list = this.$("#device-list");
    // Reuse device rows across state reports so keyboard focus stays on the control.
    const listKey = JSON.stringify(devices);
    if (this.listKey !== listKey) {
      this.listKey = listKey;
      list.replaceChildren(...devices.map((device) => this.createDeviceRow(device)));
    }
    devices.forEach(({ id, native }, index) => {
      const row = list.children[index];
      const state = this.describe(id, states[id]);
      row.querySelector(".device-status").textContent = native || online ? state : `上次状态 · ${state}`;
      const control = row.querySelector("[data-action]");
      if (control) {
        control.textContent = this.control(id, states[id])[1];
        control.disabled = Boolean(busy || (native && empty(states[id])));
      }
    });
    const wanOnline = states[ids.wan]?.state === "on";
    const gatewayOnline = this.isOnline("01");
    const acceptance = states[ids.acceptance]?.state ?? "待试发";
    const scenarioCopy = {
      local: !gatewayOnline ? "客厅网关仍离线。可在「单网关掉线」恢复，再验证外网断开时的本地联动。" : wanOnline ? "外网在线。断开外网后，开门验证 HA 和 CYD 能否在局域网内完成回家联动。"
        : "外网已断开，局域网仍在线。开门后查看客厅灯和空调的回执。",
      fault: gatewayOnline ? "让客厅 CYD-01 掉线，再运行夜间联动，观察卧室 CYD-03 的回执。"
        : "客厅 CYD-01 离线。夜间规则会记录关灯失败，再尝试通过 CYD-03 合上卧室窗帘。",
      retrofit: {
        "待试发": "保留原电视，通过 CYD-01 红外适配器试发电源键，再由现场人员确认响应。",
        "待现场确认": "网关已确认发射。模拟现场人员看到电视响应后，可记录本次验收。",
        "人工已确认": "已记录人工验收；电视实时开关状态仍未知。再次试发会开启一轮新验证。",
      }[acceptance],
    };
    const scenarioMessage = this.$("#scenario-copy");
    const message = scenarioCopy[this.scenario] ?? "";
    if (scenarioMessage.textContent !== message) scenarioMessage.textContent = message;
    if (!this.spacePreview) {
      this.$("#scene-wan").textContent = wanOnline ? "外网在线" : "外网断开";
      this.$("#scene-wan").dataset.online = String(wanOnline);
    }
    this.$('[data-action="door"]').textContent = open ? "模拟关门" : "模拟开门";
    this.$('[data-action="wan"]').textContent = wanOnline ? "模拟断开外网" : "恢复外网";
    this.$('[data-action="gateway"]').textContent = gatewayOnline ? "模拟客厅网关掉线" : "恢复客厅网关";
    for (const option of this.shadowRoot.querySelectorAll("[data-scenario]")) {
      option.setAttribute("aria-pressed", String(option.dataset.scenario === this.scenario));
    }
    for (const panel of this.shadowRoot.querySelectorAll("[data-panel]")) {
      panel.hidden = panel.dataset.panel !== this.scenario;
    }
    for (const control of this.shadowRoot.querySelectorAll(".tools button")) {
      control.disabled = Boolean(busy || (control.dataset.action === "confirm-ir" && acceptance !== "待现场确认"));
    }
    const traceTitle = this.$("#trace-title");
    const title = trace?.attributes.title ?? "等待动作";
    if (traceTitle.textContent !== title) traceTitle.textContent = title;
    const traceStatus = this.$("#trace-status");
    traceStatus.dataset.status = trace?.state ?? "idle";
    const label = statusLabels[traceStatus.dataset.status] ?? statusLabels.idle;
    if (traceStatus.textContent !== label) traceStatus.textContent = label;
    this.renderTrace(steps, states[ids.arrive]?.state === "on");
    this.scene?.update({
      states,
      level: states[ids.light]?.state === "on" ? (states[ids.light].attributes.brightness ?? 255) / 255 : 0,
      cooling: states[ids.ac]?.state === "cool",
      open,
      curtain: (states[ids.curtain]?.attributes.current_position ?? 100) / 100,
      online: (id) => this.isOnline(id), used, active, failed,
      room: this.room,
      device: activeDevice,
      irSent: states[ids.ir]?.state,
      inbound: steps[0]?.entity === ids.door ? steps[0].gateway : undefined,
    });
  }

  createDeviceRow({ id, name, pin, link }) {
    const row = document.createElement("div");
    row.className = "device-row";
    row.innerHTML = `<div class="device-meta"><button class="device-name" type="button"></button><small class="device-status"></small><small class="device-source"></small></div><div class="device-buttons"></div>`;
    const nameButton = row.querySelector("button");
    nameButton.dataset.entity = id;
    const nameText = document.createElement("span");
    nameText.textContent = link?.name ?? name;
    nameButton.append(nameText);
    nameButton.title = "打开 HA 实体详情";
    if (pin) {
      const number = document.createElement("span");
      number.className = "device-number";
      number.textContent = pin;
      number.setAttribute("aria-hidden", "true");
      nameButton.prepend(number);
    }
    row.querySelector(".device-source").textContent = link?.protocol ?? "HA 官方 Demo";
    if (link) {
      const deviceLink = document.createElement("a");
      deviceLink.href = `/config/devices/device/qyzl-device-${link.id}`;
      deviceLink.setAttribute("aria-label", `${link.name} · HA 设备详情`);
      deviceLink.textContent = "↗";
      row.querySelector(".device-buttons").append(deviceLink);
    }
    const [action] = this.control(id);
    if (action) {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.action = action;
      button.dataset.target = id;
      row.querySelector(".device-buttons").prepend(button);
    }
    return row;
  }

  renderTrace(steps, enabled) {
    const trace = this.$(".trace");
    const key = JSON.stringify([steps, enabled]);
    if (key === this.traceKey) return;
    this.traceKey = key;
    const preview = [
      { label: "玄关门磁 → CYD-04", detail: "开门后上报实体状态", status: "idle" },
      { label: "HA 编排", detail: enabled ? "回家规则已启用" : "回家规则已禁用", status: "idle" },
      { label: "CYD-01 → 客厅设备", detail: "主灯与空调执行后回传状态", status: "idle" },
    ];
    trace.replaceChildren(...(steps.length ? steps : preview).map((step) => {
      const item = document.createElement("div");
      item.className = "step";
      item.dataset.status = step.status;
      item.innerHTML = `<i></i><div><strong></strong><small></small></div>`;
      item.querySelector("strong").textContent = step.label;
      item.querySelector("small").textContent = step.detail;
      return item;
    }));
  }
}

customElements.define("qyzl-space-card", QuanyuSpaceCard);
class QuanyuSpacePreviewCard extends QuanyuSpaceCard {
  setConfig(config) {
    super.setConfig({ ...config, space_preview: true });
  }
}
customElements.define("qyzl-space-preview-card", QuanyuSpacePreviewCard);
