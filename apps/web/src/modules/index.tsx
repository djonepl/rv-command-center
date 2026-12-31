import type { ReactNode } from "react";
import { AnnouncementsPage } from "./announcements/AnnouncementsPage";
import { ChecklistHome } from "./checklist/ChecklistHome";
import { ControlCenterHome } from "./control_center/ControlCenterHome";
import { LightingPage } from "./compass/LightingPage";
import { TanksPage } from "./compass/TanksPage";
import { CompassPage } from "./compass/CompassPage";
import { CamerasPage } from "./cameras/CamerasPage";
import { OutletsPage } from "./outlets/OutletsPage";
import { ShoppingPage } from "./shopping/ShoppingPage";
import { MaintenancePage } from "./maintenance/MaintenancePage";
import { PropanePage } from "./propane/PropanePage";
import { Navigate } from "react-router-dom";
import { EquipmentPage } from "./rv_info/EquipmentPage";
import { StaysPage } from "./reservations/StaysPage";
import { TbbPowerPage } from "./tbb_power/TbbPowerPage";
import { TripsPage } from "./trips/TripsPage";
import { InternetPage } from "./network/InternetPage";
import { SensorsPage } from "./smart_devices/SensorsPage";
import { DeviceHealthPage } from "./smart_devices/DeviceHealthPage";
import { EmailReportsPage } from "./email_reports/EmailReportsPage";
import { AwningsPage } from "./awnings/AwningsPage";
import { ControlPage } from "./awnings/ControlPage";
import { CalibrationPage } from "./awnings/CalibrationPage";
import { LoadPage } from "./awnings/LoadPage";
import { WaterPage } from "./water/WaterPage";
import { PresencePage } from "./presence/PresencePage";
import { NotificationsPage } from "./notifications/NotificationsPage";
import { AutomationsPage } from "./automations/AutomationsPage";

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
  // /rv-info is the address before 0.53.0, kept for bookmarks and wall tablets.
  rv_info: [{ path: "/equipment", element: <EquipmentPage /> }, { path: "/rv-info", element: <Navigate to="/equipment" replace /> }],
  propane: [{ path: "/propane", element: <PropanePage /> }],
  // /solar is the 0.9.0 address, kept for bookmarks and wall tablets.
  compass: [{ path: "/lighting", element: <LightingPage /> }, { path: "/tanks", element: <TanksPage /> }, { path: "/compass", element: <CompassPage /> }],
  awnings: [{ path: "/awnings", element: <AwningsPage /> }, { path: "/awnings/calibration", element: <CalibrationPage /> }, { path: "/awnings/load", element: <LoadPage /> }, { path: "/awnings/control", element: <ControlPage /> }],
  water: [{ path: "/water", element: <WaterPage /> }],
  shopping: [{ path: "/shopping", element: <ShoppingPage /> }],
  cameras: [{ path: "/cameras", element: <CamerasPage /> }],
  outlets: [{ path: "/outlets", element: <OutletsPage /> }],
  announcements: [{ path: "/announcements", element: <AnnouncementsPage /> }],
  presence: [{ path: "/presence", element: <PresencePage /> }],
  notifications: [{ path: "/notifications", element: <NotificationsPage /> }],
  email_reports: [{ path: "/email-reports", element: <EmailReportsPage /> }],
  network: [{ path: "/internet", element: <InternetPage /> }],
  smart_devices: [{ path: "/sensors", element: <SensorsPage /> }, { path: "/device-health", element: <DeviceHealthPage /> }],
  automations: [{ path: "/automations", element: <AutomationsPage /> }],
  tbb_power: [{ path: "/tbb-power", element: <TbbPowerPage /> }, { path: "/solar", element: <TbbPowerPage /> }],
};
