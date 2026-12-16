import { describe, expect, it } from "vitest";
import { groupModules } from "./ModulesPage";
import type { ModuleInfo } from "../core/types";

const m = (id: string, name: string, category?: string) => ({ id, name, category, description: `${name} module` }) as unknown as ModuleInfo;
const all = [m("weather", "Weather", "Travel"), m("checklist", "Checklist", "Apps"), m("alerts", "Alerts", "Alerts & notifications"),
  m("trips", "Trips", "Travel"), m("x", "Zeta"), m("control_center", "Control Center", "Apps")];

describe("module manager order", () => {
  it("groups with Apps first and Other last, names A–Z inside", () => {
    expect(groupModules(all, "group").map(([g, l]) => [g, l.map((x) => x.name)])).toEqual([
      ["Apps", ["Checklist", "Control Center"]], ["Alerts & notifications", ["Alerts"]], ["Travel", ["Trips", "Weather"]], ["Other", ["Zeta"]],
    ]);
  });
  it("lists everything A–Z in one list", () => {
    expect(groupModules(all, "az")[0][1].map((x) => x.name)).toEqual(["Alerts", "Checklist", "Control Center", "Trips", "Weather", "Zeta"]);
  });
  it("filters by name or description", () => {
    expect(groupModules(all, "az", "wea")[0][1].map((x) => x.id)).toEqual(["weather"]);
    expect(groupModules(all, "group", "nothing")).toEqual([]);
  });
});
