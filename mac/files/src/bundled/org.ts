// NomadHub's replacement of the organization plugin list: our dashboard page and live cards.
// org.json lists each plugin's manifest and whether it starts on; the desktop
// app's native side reads it too. This file gives each one's code.
import type { PluginManifest, PluginModule } from "../plugins/api";
import type { BundledPlugin } from "../plugins/manager";
import listed from "./org.json";
import * as nomadCard from "./nomad-card/plugin.js";
import * as nomadDashboard from "./nomad-dashboard/plugin.js";

type Listed = Readonly<{ manifest: PluginManifest; enabledByDefault: boolean }>;

/** Each listed plugin's code, by manifest id. */
const modules: Readonly<Record<string, PluginModule>> = {
  "nomadhouse.card": nomadCard,
  "nomadhouse.dashboard": nomadDashboard,
};

/** org.json's plugins with their code; one without code is left out. */
export const orgPlugins: readonly BundledPlugin[] = (
  listed as unknown as readonly Listed[]
).flatMap(({ manifest, enabledByDefault }) => {
  const module = modules[manifest.id];
  if (module) return [{ manifest, module, enabledByDefault }];
  console.error(`Organization plugin ${manifest.id} has no code in org.ts`);
  return [];
});
