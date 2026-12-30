import { useEffect, useRef } from "react";
import { useSearchParams } from "react-router-dom";
import { errorMessage } from "../../core/api";
import { PageHeader } from "../../core/PageHeader";
import { useCCSettings, useControlCenterLiveSync } from "../control_center/data";
import { useEquipmentSpecs } from "./rig";
import { RigTab } from "./RigTab";
import { RvTab } from "./RvTab";
import { TruckTab } from "./TruckTab";
import { WeightsTab } from "./WeightsTab";

const TABS = [["rv", "RV"], ["truck", "Truck"], ["rig", "Combined Rig"], ["weights", "Weight Records"]] as const;

export function EquipmentPage() {
  useControlCenterLiveSync();
  const [params, setParams] = useSearchParams();
  const tab = TABS.find(([k]) => k === params.get("tab"))?.[0] ?? "rv";
  const q = useEquipmentSpecs(), units = useCCSettings().data?.units ?? "imperial";
  const tabs = useRef<HTMLElement>(null);
  useEffect(() => { // on phones the last tabs are outside the screen
    const nav = tabs.current, on = nav?.querySelector<HTMLElement>("a.active");
    if (nav && on) nav.scrollLeft = on.offsetLeft - nav.offsetLeft - (nav.clientWidth - on.offsetWidth) / 2;
  }, [tab]);
  return (
    <section className="eq-page">
      <PageHeader title="Equipment" />
      <nav ref={tabs} className="tabs net-tabs" aria-label="Equipment sections">
        {TABS.map(([k, label]) => (
          <a key={k} href={`?tab=${k}`} className={tab === k ? "active" : ""} aria-current={tab === k ? "page" : undefined}
            onClick={(e) => { e.preventDefault(); setParams(k === "rv" ? {} : { tab: k }); }}>{label}</a>
        ))}
      </nav>
      {tab === "rv" ? <RvTab /> : !q.data ? <p className={q.isError ? "error" : "muted"}>{q.isError ? errorMessage(q.error) : "Loading…"}</p> : (
        <>
          {tab === "truck" && <TruckTab e={q.data} units={units} />}
          {tab === "rig" && <RigTab e={q.data} units={units} />}
          {tab === "weights" && <WeightsTab e={q.data} units={units} />}
        </>
      )}
    </section>
  );
}
