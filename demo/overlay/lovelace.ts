import { DEVICE_LINKS } from "./device-links";
import type { LovelaceCardConfig } from "../../../../src/data/lovelace/config/card";
import type { LocalizeFunc } from "../../../../src/common/translations/localize";
import { demoLovelaceSections } from "../sections/lovelace";
import type { LovelaceConfig } from "../../../../src/data/lovelace/config/types";

export const quanyuDashboard = {
  id: "quanyu-zhilian",
  url_path: "quanyu-zhilian",
  title: "全域智联",
  icon: "mdi:vector-link",
  require_admin: false,
  show_in_sidebar: true,
  mode: "storage" as const,
};

const heading = (name: string, icon: string) => ({ type: "heading", heading: name, icon });
const tile = (entity: string, feature?: string) => ({
  type: "tile",
  entity,
  ...(feature && { features: [{ type: feature }] }),
});
const link = (name: string, icon: string, navigation_path: string) => ({
  type: "button",
  name,
  icon,
  tap_action: { action: "navigate", navigation_path },
});
const press = (entity: string) => ({
  type: "button",
  entity,
  tap_action: { action: "perform-action", perform_action: "button.press", target: { entity_id: entity } },
  hold_action: { action: "more-info" },
});
const grid = (...cards: LovelaceCardConfig[]) => ({ type: "grid", cards });

export const demoLovelaceQuanyu = (localize: LocalizeFunc): LovelaceConfig => {
  const official = demoLovelaceSections(localize);
  if (!("views" in official)) return { views: [] };
  return {
    ...official,
    views: [...official.views.map((view, index) => index === 0 && view.type === "sections" ? {
      ...view,
      sections: [{ ...grid(link("全域智联 · 打开 3D 空间", "mdi:floor-plan", "/lovelace/spaces")), column_span: 1 }, ...(view.sections ?? [])],
    } : view),
    {
      title: "空间与实体",
      path: "spaces",
      type: "sections",
      max_columns: 3,
      sections: [
        {
          ...grid({ type: "custom:qyzl-space-card", device_links: DEVICE_LINKS, grid_options: { columns: "full", rows: "auto" } }),
          column_span: 3,
        },
        grid(
          heading("客厅 · CYD-01", "mdi:sofa"),
          tile("light.qyzl_living_room_main", "light-brightness"),
          tile("climate.qyzl_living_room"),
          tile("sensor.qyzl_living_room_temperature"),
          press("button.qyzl_ir_power"),
        ),
        grid(
          heading("卧室和玄关", "mdi:door"),
          tile("cover.qyzl_bedroom_curtain", "cover-open-close"),
          tile("binary_sensor.qyzl_entrance_door"),
        ),
        grid(
          heading("HA 设备与区域", "mdi:floor-plan"),
          link("查看集成", "mdi:puzzle", "/config/integrations/integration/quanyu_zhilian"),
          link("区域、楼层与标签", "mdi:floor-plan", "/config/areas"),
        ),
      ],
    },
    {
      title: "网关与诊断",
      path: "gateways",
      type: "sections",
      sections: [
        grid(
          heading("受管网关", "mdi:router-wireless"),
          ...["客厅", "书房", "卧室", "玄关"].flatMap((room, index) => {
            const suffix = `0${index + 1}`;
            return [tile(`binary_sensor.qyzl_cyd_${suffix}_online`), link(`${room}设备详情`, "mdi:router-wireless", `/config/devices/device/qyzl-cyd-${suffix}`)];
          }),
        ),
        grid(
          heading("本地链路诊断", "mdi:stethoscope"),
          tile("sensor.qyzl_cyd_01_rssi"),
          tile("binary_sensor.qyzl_wan_online"),
          press("button.qyzl_simulate_wan"),
          press("button.qyzl_simulate_gateway"),
          { type: "entities", entities: ["sensor.qyzl_last_command"], show_header_toggle: false },
          { type: "markdown", content: "模拟客厅网关掉线后，试着调节客厅主灯或发送红外命令。页面会显示动作拦截。恢复网关后可重新操作。" },
          link("查看集成", "mdi:puzzle", "/config/integrations/integration/quanyu_zhilian"),
        ),
        grid(
          heading("存量设备验收", "mdi:remote-tv"),
          press("button.qyzl_ir_power"),
          tile("sensor.qyzl_ir_acceptance"),
          press("button.qyzl_confirm_ir"),
        ),
      ],
    },
    {
      title: "联动与活动",
      path: "automations",
      type: "sections",
      sections: [
        grid(
          heading("用实体触发自动化", "mdi:home-automation"),
          { type: "markdown", content: "点击「模拟玄关开／关门」。从关门切换为开门时，已启用的回家联动会打开客厅灯并将空调设为 24 °C。通过原生自动化编辑器查看触发器和动作。" },
          press("button.qyzl_simulate_door"),
          tile("binary_sensor.qyzl_entrance_door"),
          tile("light.qyzl_living_room_main"),
          tile("climate.qyzl_living_room"),
          tile("automation.qyzl_arrive_home"),
          tile("automation.qyzl_night_mode"),
          link("编辑回家联动", "mdi:playlist-edit", "/config/automation/edit/qyzl_arrive_home"),
          link("编辑夜间联动", "mdi:weather-night", "/config/automation/edit/qyzl_night_mode"),
        ),
        grid(
          heading("动作回执与活动", "mdi:history"),
          { type: "entities", entities: ["sensor.qyzl_last_command"], show_header_toggle: false },
          { type: "logbook", title: "本次演示活动", hours_to_show: 24, entities: ["sensor.qyzl_last_command", "binary_sensor.qyzl_entrance_door", "binary_sensor.qyzl_cyd_01_online", "light.qyzl_living_room_main"] },
        ),
      ],
    },
  ],
  };
};


