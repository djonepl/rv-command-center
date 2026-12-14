import type { ReactNode } from "react";
import { ChecklistHome } from "./checklist/ChecklistHome";
import { ControlCenterHome } from "./control_center/ControlCenterHome";
import { MaintenancePage } from "./maintenance/MaintenancePage";
import { PropanePage } from "./propane/PropanePage";
import { StaysPage } from "./reservations/StaysPage";
import { SolarPage } from "./tbb_power/SolarPage";
import { TripsPage } from "./trips/TripsPage";

/**
 * Front-end half of the module contract: which pages each module id provides.
 * The server decides whether a module is enabled; the shell only renders pages for
 * enabled modules and shows a "turned off" notice otherwise. Dashboard cards are
 * registered separately in control_center/cards.tsx.
 */
export const modulePages: Record<string, { path: string; element: ReactNode }[]> = {
  control_center: [{ path: "/control-center", element: <ControlCenterHome /> }],
  checklist: [{ path: "/checklist", element: <ChecklistHome /> }],
  reservations: [{ path: "/stays", element: <StaysPage /> }],
  trips: [{ path: "/trips", element: <TripsPage /> }],
  maintenance: [{ path: "/maintenance", element: <MaintenancePage /> }],
  propane: [{ path: "/propane", element: <PropanePage /> }],
  tbb_power: [{ path: "/solar", element: <SolarPage /> }],
};
