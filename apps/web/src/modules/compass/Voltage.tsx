import { useModules } from "../../core/hooks";
import { useCompass } from "./data";

/** The Compass controller's DC voltage, shown next to TBB readings but always as its own, separate source. */
export function CompassVoltage() {
  const on = useModules().data?.find((m) => m.id === "compass")?.enabled ?? false;
  const q = useCompass(on);
  const v = q.data?.devices.find((d) => d.kind === "dc_voltage");
  if (!on || !v) return null;
  return (
    <p className="small muted cp-volt" title={`${v.entity_id}: measured by the Lippert controller, not by TBB`}>
      Compass DC voltage <strong>{v.available && v.value != null ? `${v.value.toFixed(2)} ${v.unit ?? "V"}` : "unavailable"}</strong> · separate source
    </p>
  );
}
