import type { DemoConfig } from "../types";
import { demoAutomationsSections } from "../sections/automations";
import { demoEntitiesSections } from "../sections/entities";
import { demoAreasQuanyu } from "./areas";
import { demoEntitiesQuanyu } from "./entities";
import { quanyuAutomations } from "./automations";
import { demoLovelaceQuanyu } from "./lovelace";

export const demoQuanyu: DemoConfig = {
  authorName: "Home Assistant + 全域智联",
  authorUrl: "https://www.home-assistant.io",
  name: "全域智联",
  description: "Home Assistant 官方 Demo 内容，加上全域智联的受管网关与空间实体扩展。",
  lovelace: demoLovelaceQuanyu,
  entities: (localize) => [...demoEntitiesSections(localize), ...demoEntitiesQuanyu()],
  areas: demoAreasQuanyu,
  automations: [...demoAutomationsSections, ...quanyuAutomations],
  theme: { theme: "default", dark: false },
};

// Kept available for downstream overlays that want to compose the official
// section entities with the QYZL entities without modifying the source demo.
export const demoEntitiesQuanyuWithOfficial = (localize: Parameters<typeof demoEntitiesSections>[0]) => [
  ...demoEntitiesSections(localize),
  ...demoEntitiesQuanyu(),
];
