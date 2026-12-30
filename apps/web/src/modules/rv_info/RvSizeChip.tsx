import { Link } from "react-router-dom";
import { useCCSettings } from "../control_center/data";
import { size, useRvInfo } from "./data";

/** The RV's height and length at the top of the dashboard and wall display. Tap for all the specs. */
export function RvSizeChip({ kiosk = false }: { kiosk?: boolean }) {
  const info = useRvInfo().data;
  const units = useCCSettings().data?.units ?? "imperial";
  if (!info?.show_on_dashboard || (info.height_in === null && info.length_in === null)) return null;
  return (
    <Link to="/equipment" className={`ri-chip ${kiosk ? "ri-chip-kiosk" : ""}`} title="Equipment: size, weights and tanks">
      {info.height_in !== null && <span><small>RV height</small><strong>{size(info.height_in, units)}</strong></span>}
      {info.length_in !== null && <span><small>{info.height_in === null ? "RV length" : "Length"}</small><strong>{size(info.length_in, units)}</strong></span>}
    </Link>
  );
}
