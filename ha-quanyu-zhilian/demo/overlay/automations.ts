import type { DemoAutomation } from "../types";

export const quanyuAutomations: DemoAutomation[] = [
  {
    entityId: "automation.qyzl_arrive_home",
    config: {
      id: "qyzl_arrive_home",
      alias: "全域智联 · 回家联动",
      description: "玄关门磁开启时，跨房间打开客厅灯并设置空调。",
      triggers: [{ trigger: "state", entity_id: "binary_sensor.qyzl_entrance_door", to: "on" }],
      actions: [
        { action: "light.turn_on", target: { entity_id: "light.qyzl_living_room_main" }, data: { brightness_pct: 75 } },
        { action: "climate.set_temperature", target: { entity_id: "climate.qyzl_living_room" }, data: { temperature: 24, hvac_mode: "cool" } },
      ],
      mode: "single",
    },
  },
  {
    entityId: "automation.qyzl_night_mode",
    config: {
      id: "qyzl_night_mode",
      alias: "全域智联 · 夜间联动",
      description: "在演示中手动运行。关闭客厅灯并合上卧室窗帘。客厅关灯失败时继续尝试卧室合帘。",
      triggers: [{ trigger: "time", at: "23:00:00" }],
      actions: [
        { action: "light.turn_off", target: { entity_id: "light.qyzl_living_room_main" }, continue_on_error: true },
        { action: "cover.close_cover", target: { entity_id: "cover.qyzl_bedroom_curtain" } },
      ],
      mode: "single",
    },
  },
];

