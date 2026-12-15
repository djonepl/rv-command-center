import { useEffect, useState } from "react";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useCCSettings, useControlCenterLiveSync } from "../control_center/data";
import { useNow } from "../tbb_power/cards";
import { CameraMap } from "./CameraMap";
import { CameraTile, SyncHeader, Viewer } from "./CameraTile";
import { useCameras, useCapture } from "./data";
import { PageHeader, SettingsButton } from "../../core/PageHeader";

export function CamerasPage() {
  useControlCenterLiveSync();
  const me = useMe().data!;
  const imperial = (useCCSettings().data?.units ?? "imperial") === "imperial";
  const q = useCameras();
  const now = useNow(15_000);
  const [msg, setMsg] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const cap = useCapture(setMsg);
  const data = q.data;
  useEffect(() => {
    if (data && location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView({ block: "start" });
    // Only once the cameras are on screen (links from floorplan icons).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [Boolean(data)]);
  const viewing = open ? data?.cameras.find((c) => c.key === open) : undefined;
  const anyCapturable = data?.cameras.some((c) => c.capture.can_capture);
  const haDown = data && !["connected"].includes(data.ha.state);

  return (
    <section className="cam-page">
      <PageHeader title="Security & Cameras">
        {atLeast(me.role, "admin") && <SettingsButton to="/settings/modules#cameras" />}
        {data?.settings.capture_enabled && (
          <button type="button" disabled={!anyCapturable || data.capture_all_running || cap.all.isPending} onClick={() => cap.all.mutate()}
            title="Asks each camera for a new picture, one after another. Uses some battery.">
            {data.capture_all_running ? "Capturing all…" : "Capture all"}
          </button>
        )}
      </PageHeader>
      {!data ? <p className="muted">{q.isError ? "Cameras unavailable." : "Loading…"}</p> : (
        <>
          {haDown && <p className="notice small">Home Assistant is not connected ({data.ha.state.replace(/_/g, " ")}). Showing the last images and states received.</p>}
          <SyncHeader data={data} />
          {msg && <p className="notice small" role="alert">{msg}</p>}
          {data.cameras.length === 0 ? <div className="tile"><p>No cameras set up.</p><p className="muted small">Add Blink cameras under Modules › Security &amp; Cameras.</p></div> : (
            <div className="cam-grid">
              {data.cameras.map((c) => (
                <CameraTile key={c.key} c={c} imperial={imperial} now={now} onOpen={() => setOpen(c.key)}
                  capturing={cap.one.isPending && cap.one.variables === c.key} onCapture={() => cap.one.mutate(c.key)} />
              ))}
            </div>
          )}
          <p className="muted small">
            Images are the last ones Blink sent; Home Assistant's cached state is checked every {data.settings.check_seconds} s without waking the cameras.
            Capture asks a camera for a new picture (uses battery) and watches up to {data.settings.capture_timeout_seconds} s for it; Blink can take minutes, so the regular refresh keeps looking after that. No live video or recordings.
          </p>
          {(data.floorplan || atLeast(me.role, "admin")) && (
            <div className="tile">
              <h3>CAMERAS ON THE FLOORPLAN</h3>
              <CameraMap data={data} admin={atLeast(me.role, "admin")} onError={setMsg} />
            </div>
          )}
        </>
      )}
      {viewing && viewing.image.available && <Viewer c={viewing} now={now} onClose={() => setOpen(null)} />}
    </section>
  );
}
