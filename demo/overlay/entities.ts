import { DEVICE_LINKS, linkedDeviceId } from "./device-links";
import type { EntityInput } from "../../../../src/fake_data/entities/types";

const gateway = (entity_id: string, state: string, friendly_name: string, device_id?: string, extra = {}): EntityInput => ({
  entity_id,
  state,
  device_id,
  platform: "quanyu_zhilian",
  attributes: { friendly_name, ...extra },
});

export const demoEntitiesQuanyu = (): EntityInput[] => {
  const inputs: EntityInput[] = [
    ...["客厅", "书房", "卧室", "玄关"].map((name, index) => {
      const suffix = `0${index + 1}`;
      return gateway(`binary_sensor.qyzl_cyd_${suffix}_online`, "on", `${name}网关在线`, `qyzl-cyd-${suffix}`, { device_class: "connectivity" });
    }),
    gateway("sensor.qyzl_cyd_01_rssi", "-48", "客厅网关信号", "qyzl-cyd-01", { unit_of_measurement: "dBm", state_class: "measurement", device_class: "signal_strength" }),
    gateway("sensor.qyzl_dispatch_trace", "idle", "全域动作链路", undefined, { icon: "mdi:transit-connection-variant", steps: [] }),
    gateway("sensor.qyzl_last_command", "等待演示操作", "最近动作回执", "qyzl-cyd-01", { icon: "mdi:check-circle-outline" }),
    gateway("light.qyzl_living_room_main", "off", "客厅主灯", "qyzl-cyd-01", { supported_color_modes: ["brightness"], color_mode: "brightness", brightness: 205, icon: "mdi:ceiling-light" }),
    gateway("climate.qyzl_living_room", "off", "客厅空调（双向适配示例）", "qyzl-cyd-01", { hvac_modes: ["off", "cool", "heat"], min_temp: 16, max_temp: 30, current_temperature: 25, temperature: 26, supported_features: 1, icon: "mdi:air-conditioner" }),
    gateway("cover.qyzl_bedroom_curtain", "open", "卧室窗帘", "qyzl-cyd-03", { current_position: 100, device_class: "curtain", supported_features: 15 }),
    gateway("binary_sensor.qyzl_entrance_door", "off", "玄关门磁", "qyzl-cyd-04", { device_class: "door" }),
    gateway("sensor.qyzl_living_room_temperature", "25", "客厅温度", "qyzl-cyd-01", { unit_of_measurement: "°C", device_class: "temperature", state_class: "measurement" }),
    gateway("button.qyzl_ir_power", "unknown", "电视红外电源键", "qyzl-cyd-01", { icon: "mdi:remote-tv" }),
    gateway("binary_sensor.qyzl_wan_online", "on", "模拟外网连接", undefined, { device_class: "connectivity" }),
    gateway("button.qyzl_simulate_wan", "unknown", "模拟外网断开／恢复", undefined, { icon: "mdi:wan" }),
    gateway("sensor.qyzl_ir_acceptance", "待试发", "存量电视红外验收", undefined, { icon: "mdi:clipboard-check-outline" }),
    gateway("button.qyzl_confirm_ir", "unknown", "记录红外现场验证", undefined, { icon: "mdi:check-decagram-outline" }),
    gateway("button.qyzl_simulate_door", "unknown", "模拟玄关开／关门", undefined, { icon: "mdi:door-sliding" }),
    gateway("button.qyzl_simulate_gateway", "unknown", "模拟客厅网关掉线／恢复", undefined, { icon: "mdi:wifi-off" }),
  ];
  return inputs.map((entity) => {
    const link = DEVICE_LINKS.find(({ entities }) => entities.includes(entity.entity_id));
    return link ? { ...entity, device_id: linkedDeviceId(link.id) } : entity;
  });
};

