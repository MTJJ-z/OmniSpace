export const rooms = { "01": "客厅", "02": "书房", "03": "卧室", "04": "玄关", "05": "厨房" };

// Existing furniture is kept at its original scale and placed farther from the hall.
export const roomOffsets = { "01": [-1.25, 1.3], "02": [-1, -1.35], "03": [0, -1.35], "04": [-1.72, 1.36] };

export const spaceDevices = [
  { id: "light.qyzl_living_room_main", room: "01", name: "客厅主灯", anchor: [-3.91, 1.49, 3.2] },
  { id: "climate.qyzl_living_room", room: "01", name: "客厅空调", anchor: [-3, 1.47, 1.59] },
  { id: "sensor.qyzl_living_room_temperature", room: "01", name: "客厅温度计", anchor: [-6.56, .81, 1.68] },
  { id: "button.qyzl_ir_power", room: "01", name: "电视红外发射器", anchor: [-3.68, .64, 1.84] },
  { id: "light.floor_lamp", room: "01", name: "落地灯", anchor: [-6.78, 1.7, 4.65], native: true },
  { id: "light.living_room_spotlights", room: "01", name: "客厅射灯", anchor: [-4.8, 1.57, 3.02], native: true },
  { id: "media_player.living_room_nest_mini", room: "01", name: "Nest Mini 音箱", anchor: [-6.06, .71, 2.44], native: true },
  { id: "sensor.living_room_humidity", room: "01", name: "客厅湿度计", anchor: [-7.42, 1.05, 2.55], native: true },
  { id: "light.study_spotlights", room: "02", name: "书房射灯", anchor: [-5.15, 1.67, -2.78], native: true },
  { id: "media_player.study_nest_hub", room: "02", name: "Nest Hub 智能屏", anchor: [-3.42, 1.34, -4.4], native: true },
  { id: "sensor.standing_desk_height", room: "02", name: "升降桌高度", anchor: [-5.75, .96, -4.04], native: true },
  { id: "cover.qyzl_bedroom_curtain", room: "03", name: "卧室窗帘", anchor: [3.6, 1.75, -5.05] },
  { id: "binary_sensor.qyzl_entrance_door", room: "04", name: "玄关门磁", anchor: [1.6, 1.89, 5.31] },
  { id: "light.kitchen_spotlights", room: "05", name: "厨房射灯", anchor: [5.65, 1.68, 2.5], native: true },
  { id: "light.worktop_spotlights", room: "05", name: "台面射灯", anchor: [6.68, 1.42, 2.04], native: true },
  { id: "binary_sensor.kitchen_motion", room: "05", name: "厨房人体传感器", anchor: [4.67, 1.15, 1.13], native: true },
  { id: "binary_sensor.fridge_door", room: "05", name: "冰箱门磁", anchor: [7.24, 1.81, 4.49], native: true },
  { id: "media_player.kitchen_nest_audio", room: "05", name: "Nest Audio 音箱", anchor: [6.83, 1.21, 3.68], native: true },
];
