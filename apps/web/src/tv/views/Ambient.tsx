import { useLocationNow, useWeather } from "../../modules/control_center/data";
import { useOn, useTick, useTv, useUnits } from "../context";
import { Battery, Drop, Logo, Thermometer, WeatherArt } from "../icons";
import { pct, placeText, powerSummary, tankRows, weatherSummary } from "../model";
import { useInside, usePowerInfo, useTanks } from "./Home";

/** The RV's local time and date, wherever the TV thinks it is. */
export function useClock(everyMs = 1_000) {
  const now = new Date(useTick(everyMs));
  const tz = useLocationNow(useOn()("location")).data?.timezone;
  const fmt = (o: Intl.DateTimeFormatOptions) => {
    try { return now.toLocaleString("en-US", { ...o, timeZone: tz }); } catch { return now.toLocaleString("en-US", o); }
  };
  return { time: fmt({ hour: "numeric", minute: "2-digit" }), day: fmt({ weekday: "short", month: "short", day: "numeric" }), long: fmt({ weekday: "long", month: "long", day: "numeric" }), now, tz };
}

export function AmbientView({ url, onWake }: { url: string | null; onWake: () => void }) {
  const on = useOn();
  const units = useUnits();
  const { prefs } = useTv();
  const { time, long } = useClock();
  const weather = useWeather(on("weather")).data;
  const w = weatherSummary(weather, units);
  const place = placeText(useLocationNow(on("location")).data);
  const inside = useInside();
  const { info } = usePowerInfo();
  const power = powerSummary(info);
  const fresh = tankRows(useTanks().tanks).find((r) => r.type === "fresh");
  return (
    <div className={`tv-ambient ${prefs.ambientStyle}`} onPointerDown={onWake} role="img" aria-label={`${time}, ${long}`}>
      {prefs.ambientStyle === "photo" && url && <img key={url} src={url} alt="" />}
      <div className="tv-ambient-shade" />
      <div className="tv-ambient-body">
        <div className="tv-brand"><Logo /><strong>RVCC</strong></div>
        <div className="tv-ambient-clock"><time>{time}</time><span>{long}</span></div>
        <div className="tv-ambient-place">
          <span>{place ?? "Location unavailable"}</span>
          <div>{w.main !== "—" && <WeatherArt condition={weather?.condition} night={weather?.is_day === false} outline />}<strong>{w.main}</strong><span>{w.sub}</span></div>
        </div>
        <div className="tv-ambient-stats">
          <span><Thermometer hue="gold" />Inside <b>{inside.text}</b>{inside.stale && <small>last known</small>}</span>
          <i /><span><Battery hue="gold" />Battery <b>{power.main}</b>{info.socStale && <small>old</small>}</span>
          <i /><span><Drop hue="cream" />Fresh <b>{pct(fresh?.value ?? null)}</b></span>
        </div>
      </div>
    </div>
  );
}
