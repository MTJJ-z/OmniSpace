const MODEL_ENDPOINT = "quanyu_zhilian/spatial_model/get";

class QuanyuSpaceTwinView extends HTMLElement {
  setConfig(config) {
    this.config = config;
  }

  set hass(value) {
    this._hass = value;
    this.updateHouse?.();
    if (!this.shadowRoot) return;
    this.updateSelection();
    this.updateScene();
    if (this.isConnected && !this.model && !this.loading) this.loadModel();
  }

  connectedCallback() {
    if (!this.shadowRoot) this.render();
    if (this.updateHouse) this.loadModel();
    else if (this.model) this.initScene();
    else this.loadModel();
  }

  disconnectedCallback() {
    this.disposeEditor?.();
    this.stopBindings?.();
    if (this.scene) {
      this.scene.dispose();
      this.scene = undefined;
      const canvas = this.$("canvas");
      canvas.replaceWith(canvas.cloneNode());
    }
  }

  render() {
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
      <link rel="stylesheet" href="${new URL("./space-twin-view.css", import.meta.url)}">
      <button class="edition" hidden></button>
      <main class="view" aria-label="HA 空间孪生视图">
        <canvas aria-label="可交互的房间三维模型"></canvas>
        <div class="wash"></div>
        <div class="overlay"></div>
        <header class="top">
          <div class="title">
            <button type="button" class="menu" aria-label="打开 HA 侧边栏" hidden>☰</button>
            <div><span class="eyebrow">全域智联 · Home Assistant</span><h1>空间孪生</h1></div>
          </div>
          <span class="source" role="status">读取空间模型…</span>
        </header>
        <nav class="rooms" aria-label="选择空间"></nav>
        <section class="empty-model" hidden>
          <h2>空间孪生模型尚未配置</h2>
          <p>管理员可通过 <code>quanyu_zhilian/spatial_model/set</code> 导入空间模型 JSON。</p>
        </section>
        <div class="tools" aria-label="三维视角">
          <button type="button" data-view="perspective" aria-pressed="true">立体</button>
          <button type="button" data-view="top" aria-pressed="false">俯视</button>
          <button type="button" data-view="full" aria-pressed="false" hidden>全高墙体</button>
          <button type="button" data-view="room" aria-pressed="false">房间</button>
        </div>
        <section class="references" hidden aria-label="户型与视觉参考">
          <div class="references-title">几何来源与视觉参考</div>
          <div class="reference-grid"></div>
        </section>
        <aside class="selection" aria-live="polite">
          <small>HA 对象关联</small><h2>选择场景中的设备</h2>
          <p>空间模型保存对象与空间的关系；实体实时状态由 Home Assistant 提供。</p>
        </aside>
        <footer class="bottom">
          <span class="help">拖动旋转 · 选择房间 · 点选设备查看 HA 身份和状态</span>
          <span class="disclosure" hidden>演示夹具 · 模拟几何、位置和 HA 状态</span>
          <span class="asset-status" role="status" aria-live="polite"></span>
        </footer>
        <div class="error" hidden></div>
      </main><article class="house" hidden></article>`;
    this.$(".menu").hidden = this.localName !== "quanyu-space-twin-panel";
    this.shadowRoot.addEventListener("click", (event) => this.onClick(event));
  }

  async loadModel() {
    if (this.loading || !this.isConnected || (!this.config?.demo_fixture_url && !this._hass?.callWS)) return;
    this.loading = true;
    try {
      let response;
      if (this.config?.demo_fixture_url) {
        const result = await fetch(this.config.demo_fixture_url, { cache: "no-store" });
        if (!result.ok) throw new Error(`模型夹具读取失败 (${result.status})`);
        const model = await result.json();
        response = {
          response_version: "quanyu.spatial-model-response/v1",
          source: "demo_fixture",
          model,
          ha_snapshot: { areas: {}, devices: {}, entities: {} },
        };
      } else {
        if (!this._hass?.callWS) throw new Error("Home Assistant WebSocket 尚未就绪");
        response = await this._hass.callWS({ type: MODEL_ENDPOINT });
      }
      if (!this.isConnected) return;
      this.stopBindings?.();
      this.disposeEditor?.();
      const editable = response.model.model_id === "quanyu.mercado.editable";
      const physical = response.ha_snapshot?.house?.nodes && (editable || response.model.walls?.length);
      const edition = this.$(".edition");
      edition.hidden = true;
      if (this.scene) {
        this.scene.dispose();
        this.scene = undefined;
        const canvas = this.$(".view canvas");
        canvas.replaceWith(canvas.cloneNode());
      }
      this.$(".house").hidden = !physical;
      this.$(".view").hidden = !!physical;
      if (physical) {
        const {showHouse, watchBindings} = await import("./house-view.js");
        if (!this.isConnected) return;
        this.model = response.model;
        watchBindings(this, response);
        showHouse(this, response);
      } else {
        this.updateHouse = null;
        this.setModel(response);
        if (response.editable_seed) {
          edition.hidden = false;
          edition.removeAttribute("data-return");
          edition.dataset.create = "";
          edition.textContent = "从 Mercado r4 创建可编辑住宅";
          edition.onclick = async () => {
            edition.disabled = true;
            try {
              await this._hass.callWS({type:"quanyu_zhilian/spatial_model/set",
                model:response.editable_seed,expected:response.model});
              this.area = "room:living";
              this.focusId = this.area;
              await this.loadModel();
            } catch (error) {
              edition.textContent = "创建失败 · " + error.message;
            } finally { edition.disabled = false; }
          };
        }
      }
      return response;
    } catch (error) {
      if (this.updateHouse) { this.$(".house [role=status]").textContent = "读取失败 · " + error.message; return; }
      this.$(".view").hidden = false;
      const panel = this.$(".error");
      panel.hidden = false;
      panel.textContent = `空间模型读取失败：${error.message}`;
      this.$(".source").textContent = "模型不可用";
    } finally {
      this.loading = false;
    }
  }

  showOriginal(original) {
    this.stopBindings?.();
    this.disposeEditor?.();
    this.updateHouse = null;
    this.$(".house").hidden = true;
    this.$(".view").hidden = false;
    this.$(".view canvas").hidden = false;
    this.room = this.area.split(":")[1];
    this.currentView = "perspective";
    this.setModel({response_version:"quanyu.spatial-model-response/v1", model:original, ha_snapshot:{}});
    const edition = this.$(".edition");
    edition.removeAttribute("data-create");
    edition.dataset.return = "";
    edition.textContent = "只读原图 · 返回编辑";
    edition.onclick = () => this.loadModel();
    edition.hidden = false;
  }

  setModel(response) {
    if (response?.response_version !== "quanyu.spatial-model-response/v1" || !response.model) {
      throw new Error("服务返回的模型版本无效");
    }
    this.response = response;
    if (response.model.schema_version !== "quanyu.spatial-model/v1") throw new Error("空间模型版本不受支持");
    this.model = response.model;
    this.$(".error").hidden = true;
    const modelRooms = this.model.spaces.filter((space) => space.type === "room");
    const isEmptyProduction = response.source !== "demo_fixture"
      && this.model.metadata?.origin !== "demo_fixture"
      && this.model.spaces.length === 1 && this.model.objects.length === 0
      && this.model.model_id === "quanyu.home.empty.v1";
    this.$(".empty-model").hidden = !isEmptyProduction;
    this.$("canvas").hidden = isEmptyProduction;
    this.$(".rooms").hidden = isEmptyProduction;
    this.$(".tools").hidden = isEmptyProduction;
    const isReferenceFixture = this.model.metadata?.plan_geometry?.tracing?.pdf_sheet === "A5.4"
      || this.model.metadata?.origin === "real_floorplan_reference";
    const showDeviceMarkers = !this.config?.demo_fixture_url;
    this.$(".selection").hidden = isEmptyProduction || !showDeviceMarkers;
    this.$(".help").textContent = showDeviceMarkers
      ? "拖动旋转 · 选择房间 · 点选设备查看 HA 身份和状态"
      : isReferenceFixture
        ? "拖动旋转 · 正交俯视核对户型 · 选择房间查看家具与开口"
        : "拖动旋转 · 选择房间";
    this.$(".help").hidden = isEmptyProduction;
    if (isEmptyProduction) {
      this.$(".source").textContent = "正式空间模型待配置";
      return;
    }
    this.$(".source").textContent = isReferenceFixture
      ? "真实户型参考 · Mercado Type A"
      : response.source === "demo_fixture" || this.model.metadata?.origin === "demo_fixture"
        ? "开发夹具 · HA 状态模拟"
        : "Home Assistant 持久模型";
    this.$(".disclosure").hidden = !(response.source === "demo_fixture" || this.model.metadata?.origin === "demo_fixture" || isReferenceFixture);
    if (isReferenceFixture) {
      const plan = this.model.metadata?.plan_geometry;
      const openingCount = plan?.openings?.length ?? this.model.metadata?.openings?.length ?? 0;
      this.$('[data-view="full"]').hidden = !plan?.revision;
      this.$(".disclosure").textContent = `A5.4 Type A · ${openingCount} 个门洞 · 坐标单位 m`;
      const references = this.$(".references");
      const items = [
        ["/quanyu/residential-reference/floorplan-type-a-original.png", "几何来源 · 原始户型图"],
        ["/quanyu/residential-reference/whole-home.png", "视觉参考 · whole-home"],
        ["/quanyu/residential-reference/public-zone.png", "视觉参考 · public-zone"],
        ["/quanyu/residential-reference/bedrooms.png", "视觉参考 · bedrooms"],
        ["/quanyu/residential-reference/service-rooms.png", "视觉参考 · service-rooms"],
      ];
      references.querySelector(".reference-grid").replaceChildren(...items.map(([src, label]) => {
        const figure = document.createElement("figure");
        const image = document.createElement("img");
        image.src = src;
        image.alt = label;
        const caption = document.createElement("figcaption");
        caption.textContent = label;
        figure.append(image, caption);
        return figure;
      }));
      references.hidden = !this.config?.demo_fixture_url;
    }
    const rooms = modelRooms;
    this.$(".rooms").replaceChildren(...rooms.map((space) => {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.room = space.key;
      button.setAttribute("aria-pressed", String(space.key === (this.room ?? rooms[0]?.key)));
      button.textContent = space.name;
      return button;
    }));
    const overlay = this.$(".overlay");
    overlay.replaceChildren();
    if (showDeviceMarkers) {
      for (const object of this.model.objects) {
        if (object.type === "furniture" && !object.ha?.entity_ids?.length) continue;
        const button = document.createElement("button");
        button.type = "button";
        button.className = "object-marker";
        button.dataset.devicePoint = object.id;
        button.dataset.objectId = object.id;
        button.dataset.at = this.model.spaces.find((space) => space.id === object.space_id)?.key ?? "";
        button.title = object.name;
        button.setAttribute("aria-label", `${object.name} · 查看 HA 对象关联`);
        button.textContent = "•";
        overlay.append(button);
      }
    }
    this.room ??= rooms[0]?.key ?? "01";
    this.initScene();
    this.updateSelection();
  }

  async initScene() {
    if (this.scene || !this.model || this.$("canvas").hidden) return;
    try {
      const { makeTwinScene } = await import("./twin-scene.js");
      const three = await import(this.config?.demo_fixture_url ? "../vendor/three.module.js" : "./three.module.js");
      if (!this.isConnected || this.scene) return;
      this.scene = makeTwinScene(
        three,
        this.$("canvas"),
        this.$(".overlay"),
        this.model,
        (status) => { this.$(".asset-status").textContent = status; },
      );
      this.scene.view(this.currentView ?? "perspective", this.room);
      this.updateScene();
    } catch (error) {
      const panel = this.$(".error");
      panel.hidden = false;
      panel.textContent = `三维场景加载失败：${error.message}`;
    }
  }

  onClick(event) {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.classList.contains("menu")) {
      this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }));
    } else if (button.dataset.room) {
      this.room = button.dataset.room;
      if (this.model.metadata?.plan_geometry?.revision) {
        this.currentView = "room";
        this.$$(".tools button").forEach((item) => item.setAttribute("aria-pressed", String(item.dataset.view === "room")));
      }
      this.$$(".rooms button").forEach((item) => item.setAttribute("aria-pressed", String(item === button)));
      this.scene?.view(this.currentView ?? "perspective", this.room);
      this.updateSelection();
      this.updateScene();
    } else if (button.dataset.view) {
      this.currentView = button.dataset.view;
      this.$$(".tools button").forEach((item) => item.setAttribute("aria-pressed", String(item === button)));
      this.scene?.view(this.currentView, this.room);
      this.updateScene();
    } else if (button.dataset.objectId) {
      this.selectedObject = button.dataset.objectId;
      this.updateSelection();
      this.updateScene();
    }
  }

  updateSelection() {
    if (!this.model || !this.shadowRoot) return;
    const object = this.model.objects.find((item) => item.id === this.selectedObject);
    const panel = this.$(".selection");
    if (!object) {
      panel.querySelector("small").textContent = "HA 对象关联";
      panel.querySelector("h2").textContent = "选择场景中的设备";
      panel.querySelector("p").textContent = "空间模型保存对象与空间的关系；实体实时状态由 Home Assistant 提供。";
      return;
    }
    const parent = this.model.spaces.find((space) => space.id === object.space_id);
    const ha = object.ha;
    const entityIds = Array.isArray(ha?.entity_ids) ? ha.entity_ids : [];
    const states = this.response?.ha_snapshot?.entities ?? {};
    const stateSummary = entityIds.map((id) => {
      const state = this._hass?.states?.[id];
      const current = state
        ? `${state.state}${state.attributes?.unit_of_measurement ? ` ${state.attributes.unit_of_measurement}` : ""}`
        : this._hass?.states ? undefined : states[id]?.state;
      return `${id}: ${current ?? "状态未知"}`;
    }).join(" · ");
    panel.querySelector("h2").textContent = object.name;
    const areaId = ha.area_id ?? parent?.ha.area_id;
    const area = this.response?.ha_snapshot?.areas?.[areaId]?.name ?? areaId;
    panel.querySelector("p").textContent = `${parent?.name ?? object.space_id}${area ? ` · HA 区域 ${area}` : ""} · ${stateSummary}`;
    const small = panel.querySelector("small");
    small.textContent = entityIds.length
      ? `稳定孪生 ID ${object.id} · HA 实体 ${entityIds.join(", ")}`
      : `空间对象 ID ${object.id} · 无 HA 实体关联`;
  }

  updateScene() {
    this.scene?.update(this._hass?.states ?? this.response?.ha_snapshot?.entities ?? {}, this.selectedObject);
  }

  $(selector) { return this.shadowRoot.querySelector(selector); }
  $$(selector) { return [...this.shadowRoot.querySelectorAll(selector)]; }
}

customElements.define("qyzl-space-twin-view", QuanyuSpaceTwinView);

class QuanyuSpaceTwinPanel extends QuanyuSpaceTwinView {}
customElements.define("quanyu-space-twin-panel", QuanyuSpaceTwinPanel);
