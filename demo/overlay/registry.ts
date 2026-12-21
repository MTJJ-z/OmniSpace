import type { DeviceRegistryEntry } from "../../../../src/data/device/device_registry";
import type { EntityRegistryEntry } from "../../../../src/data/entity/entity_registry";
import { demoAreasQuanyu } from "./areas";
import { demoEntitiesQuanyu } from "./entities";
import { DEVICE_LINKS, linkedDeviceId } from "./device-links";

export const configEntryId = "qyzl-demo-integration";
export const demoDevicesQuanyu: DeviceRegistryEntry[] = demoAreasQuanyu.slice(0, 4).map(({area_id, name}, index) => {
  const suffix = `0${index + 1}`;
  const id = `qyzl-cyd-${suffix}`;
  return {
    id,
    name: `CYD-${suffix} · ${name}`,
    manufacturer: "全域智联",
    model: "CYD 空间网关（模拟）",
    serial_number: null,
    area_id,
    config_entries: [configEntryId],
    config_entries_subentries: {},
    primary_config_entry: configEntryId,
    connections: [],
    identifiers: [["quanyu_zhilian", id]],
    model_id: null,
    labels: [],
    sw_version: "0.1.4",
    hw_version: null,
    via_device_id: null,
    name_by_user: null,
    disabled_by: null,
    configuration_url: null,
    parent_device_id: null,
    entry_type: null,
    created_at: 0,
    modified_at: 0,
  };
});

demoDevicesQuanyu.push(...DEVICE_LINKS.map((link): DeviceRegistryEntry => {
  const parent = demoDevicesQuanyu.find((device) => device.id === `qyzl-cyd-${link.gateway}`)!;
  const id = linkedDeviceId(link.id);
  return {
    ...parent,
    id,
    name: link.name,
    model: `${link.protocol} · 接入示例`,
    manufacturer: null,
    sw_version: null,
    via_device_id: parent.id,
    identifiers: [["quanyu_zhilian", id]],
  };
}));

export const entityRegistryQuanyu: EntityRegistryEntry[] = demoEntitiesQuanyu().map((entity) => ({
  entity_id: entity.entity_id,
  id: entity.entity_id,
  unique_id: entity.entity_id,
  device_id: entity.device_id ?? null,
  area_id: null,
  config_entry_id: entity.device_id ? configEntryId : null,
  config_subentry_id: null,
  disabled_by: null,
  hidden_by: null,
  name: null,
  icon: null,
  labels: [],
  categories: {},
  entity_category: null,
  has_entity_name: false,
  platform: entity.platform ?? "demo",
  options: null,
  created_at: 0,
  modified_at: 0,
}));

