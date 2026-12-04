export const DEVICE_LINKS = [
  { id: "living-light", gateway: "01", name: "客厅主灯", protocol: "Zigbee", entities: ["light.qyzl_living_room_main"] },
  { id: "living-ac", gateway: "01", name: "客厅空调", protocol: "局域网双向适配", entities: ["climate.qyzl_living_room"] },
  { id: "living-sensor", gateway: "01", name: "客厅温度计", protocol: "Zigbee", entities: ["sensor.qyzl_living_room_temperature"] },
  { id: "living-ir", gateway: "01", name: "电视红外发射器", protocol: "单向红外", entities: ["button.qyzl_ir_power"] },
  { id: "bedroom-curtain", gateway: "03", name: "卧室窗帘", protocol: "Zigbee", entities: ["cover.qyzl_bedroom_curtain"] },
  { id: "entrance-contact", gateway: "04", name: "玄关门磁", protocol: "Zigbee", entities: ["binary_sensor.qyzl_entrance_door"] },
];

export const gatewayEntity = (suffix: string) => `binary_sensor.qyzl_cyd_${suffix}_online`;
export const linkedDeviceId = (id: string) => `qyzl-device-${id}`;
