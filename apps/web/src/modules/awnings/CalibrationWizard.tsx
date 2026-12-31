import { useEffect, useRef } from "react";
import { errorMessage } from "../../core/api";
import { Modal } from "../smart_devices/DeviceViews";
import { AwningPicture, useAwningClock } from "./Views";
import { basisText, consistencyText, MOTOR, QUALITY, secs, stopwatch, useWizard, slowness } from "./data";
import type { Awning, Direction, Wizard, WizardAction } from "./types";

const STEPS: [Wizard["step"][], string][] = [[["confirm_retracted"], "Retracted"], [["extend", "confirm_extended"], "Extend"], [["retract"], "Retract"], [["review"], "Check"]];
const PROBLEM: Record<string, string> = {
  wrong_direction: "The awning moved the other way, so this measurement cannot be used.",
  interrupted: "The motor status was lost while it moved, so this measurement cannot be used.",
  not_seen: "RVCC did not see the whole movement, so this measurement cannot be used.",
};

function Runs({ label, runs, result }: { label: string; runs: number[]; result: Wizard["result"][Direction] }) {
  if (!runs.length || !result) return null;
  const q = QUALITY[result.quality];
  return (
    <div className="aw-runs">
      <strong>{label}: {secs(result.seconds, 2)}</strong>
      <span className="small muted">Measured now: {runs.map((r) => secs(r, 2)).join(", ")}. {basisText(result)}.</span>
      <span className="small">Consistency: {consistencyText(result)}. Calibration confidence: {q.label}.</span>
      {result.review > 0 && <span className="small notice">{result.review === 1 ? "One measurement looks" : `${result.review} measurements look`} different from the others. See Compare measurements on the Awnings page.</span>}
    </div>
  );
}

/** Four guided steps. RVCC only watches the motor status: the person moves the awning with the factory controls. */
export function CalibrationWizard({ a, onClose }: { a: Awning; onClose: () => void }) {
  const act = useWizard(a.key), w = a.wizard;
  const now = useAwningClock(!!w), started = useRef(false);
  useEffect(() => { if (!started.current && !w) { started.current = true; act.mutate({ action: "start" }); } }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const go = (action: WizardAction, then?: () => void, replace = false) => act.mutate({ action, replace }, { onSuccess: then });
  const running = !!w?.running_since, elapsed = (w?.seconds ?? 0) + (running ? Math.max(0, now - Date.parse(w!.running_since!)) / 1000 : 0);
  const measuring = w?.step === "extend" || w?.step === "retract";
  const bad = w && [w.result.extend, w.result.retract].some((r) => r?.quality === "inconsistent");
  const changed = w ? ([["Extending", w.alone.extend], ["Retracting", w.alone.retract]] as const).filter(([, x]) => x?.differs && x.change_pct !== null) : [];
  return (
    <Modal title={`Calibrate ${a.name}`} onClose={onClose}>
      {w && (
        <ol className="aw-steps">
          {STEPS.map(([, label], i) => {
            const at = STEPS.findIndex(([x]) => x.includes(w.step));
            return <li key={label} className={i < at ? "done" : i === at ? "on" : ""} aria-current={i === at ? "step" : undefined}>{label}</li>;
          })}
        </ol>
      )}
      {!w ? <p className="muted">{act.isError ? "" : "Starting…"}</p> : w.step === "confirm_retracted" ? (
        <>
          <AwningPicture a={{ ...a, status: "estimated_retracted", position: 0 }} now={now} />
          <p>Go outside and look at the awning. Retract it with the factory controls if it is not all the way in.</p>
          <p className="small muted">Calibrate on a calm day, keep people clear of the awning, and stay at the switch while it moves.</p>
          <button type="button" className="primary" disabled={act.isPending || a.status === "moving"} onClick={() => go("reached")}>I see it: fully retracted</button>
        </>
      ) : w.step === "confirm_extended" ? (
        <>
          <p>Extend the awning all the way with the factory controls, and look at it. The retraction is measured from there.</p>
          <button type="button" className="primary" disabled={act.isPending || a.status === "moving"} onClick={() => go("reached")}>I see it: fully extended</button>
        </>
      ) : measuring ? (
        <>
          <p>{w.step === "extend" ? "Now hold the factory switch to extend the awning all the way." : "Now hold the factory switch to retract the awning all the way."} RVCC times the motor by itself. Hold it without a pause if you can: an interrupted run counts only when there is no other.</p>
          <div className={`aw-watch ${running ? "on" : ""}`} role="timer" aria-live="off">
            <strong>{stopwatch(elapsed)}</strong><span>Motor: {MOTOR[a.motor] ?? a.motor}{w.parts > 1 && ` · ${w.parts} pushes`}</span>
          </div>
          {w.problem && <p className="error" role="alert">{PROBLEM[w.problem]}</p>}
          <div className="row">
            {!w.problem && (
            <button type="button" className="primary" disabled={act.isPending || running || w.seconds <= 0} onClick={() => go("reached")}>
              I see it: fully {w.step === "extend" ? "extended" : "retracted"}
            </button>
            )}
            <button type="button" disabled={act.isPending || running} onClick={() => go("again")}>Measure this step again</button>
          </div>
          <p className="small muted">Release the switch when the awning reaches its end, or the time comes out too long.</p>
        </>
      ) : (
        <>
          <Runs label="Extend" runs={w.cycles.extend} result={w.result.extend} />
          <Runs label="Retract" runs={w.cycles.retract} result={w.result.retract} />
          {changed.length > 0 && (
            <p className="small notice">
              {changed.map(([name, x]) => `${name} took ${slowness(x!.change_pct!)} than the time in use.`).join(" ")}{" "}
              {w.replace ? "The runs of this calibration agree, so it can take the place of the earlier ones. Those stay in the list and can be counted again."
                : "Measure another cycle now: two alike ones without a pause can take the place of the earlier measurements."}
            </p>
          )}
          {w.replace && changed.length > 0 ? null : bad ? <p className="error">The cycles differ too much for a good estimate. Measure another one, and check that the awning always travelled all the way.</p>
            : <p className="small muted">{[w.result.extend, w.result.retract].some((r) => r && r.quality !== "high") ? "Three alike cycles without a pause make the estimate reliable. Earlier sessions count too." : "That is enough for a reliable estimate."}</p>}
          <div className="row">
            {w.replace && <button type="button" className={changed.length ? "primary" : ""} disabled={act.isPending} onClick={() => go("finish", onClose, true)}>Use only this calibration</button>}
            <button type="button" className={w.replace && changed.length ? "" : "primary"} disabled={act.isPending} onClick={() => go("finish", onClose)}>{w.replace ? "Combine with earlier ones" : "Save travel times"}</button>
            <button type="button" disabled={act.isPending} onClick={() => go("cycle")}>Measure another cycle</button>
          </div>
        </>
      )}
      {act.isError && <p className="error small" role="alert">{errorMessage(act.error)}</p>}
      {w && (
        <p className="small muted aw-wz-foot">
          Closing this window keeps the calibration open. <button type="button" className="link" onClick={() => go("cancel", onClose)}>Cancel the calibration</button>
        </p>
      )}
    </Modal>
  );
}
