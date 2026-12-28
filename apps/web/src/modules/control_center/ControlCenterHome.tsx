import { Link, NavLink, Route, Routes, useLocation, useSearchParams } from "react-router-dom";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { AlertsPage } from "./AlertsPage";
import { DashboardPage } from "./Dashboard";
import { useControlCenterLiveSync } from "./data";
import { EquipmentPage } from "./EquipmentPage";
import { RvSizeChip } from "../rv_info/RvSizeChip";
import { PageHeader } from "../../core/PageHeader";

export function ControlCenterHome() {
  useControlCenterLiveSync();
  const me = useMe().data!;
  const loc = useLocation();
  const [params, setParams] = useSearchParams();
  const onDashboard = loc.pathname.replace(/\/$/, "") === "/control-center";
  const customizing = params.get("customize") === "1";
  return (
    <section>
      <PageHeader title="Control Center">
        {onDashboard && !customizing && <RvSizeChip />}
        <nav className="tabs" aria-label="Control Center sections">
          <NavLink to="/control-center" end>Dashboard</NavLink>
          <NavLink to="/control-center/alerts">Alerts</NavLink>
          {atLeast(me.role, "admin") && <NavLink to="/control-center/equipment">Equipment</NavLink>}
        </nav>
        {onDashboard && (
          <button onClick={() => setParams(customizing ? {} : { customize: "1" })}>{customizing ? "Done" : "Customize"}</button>
        )}
        <Link className="button-link" to="/kiosk">Wall display</Link>
      </PageHeader>
      <Routes>
        <Route index element={<DashboardPage />} />
        <Route path="alerts" element={<AlertsPage />} />
        {atLeast(me.role, "admin") && <Route path="equipment" element={<EquipmentPage />} />}
      </Routes>
    </section>
  );
}
