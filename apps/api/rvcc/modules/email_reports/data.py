"""What goes into a report: one function per section, each for any period.

A section reads what its module already recorded. It is left out when the module is off or has nothing for
the period; a value that was not measured is never shown as zero. Each section has its own database session
and one that fails is logged and left out, so it can never hold up the rest of the report.

To add a section: write `async def name(c: Ctx) -> Section | None` and list it in WEEKLY and/or STAY.
"""

import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.db import db as database
from rvcc.modules.reservations import timing
from rvcc.modules.reservations.models import Stay

from .render import Bar, Report, Section

log = logging.getLogger("rvcc.email_reports")


@dataclass
class Ctx:
    session: AsyncSession
    registry: object
    start: datetime  # inclusive
    end: datetime  # exclusive, never in the future
    tz: ZoneInfo
    now: datetime
    stay: Stay | None = None

    def on(self, *modules: str) -> bool:
        return all(self.registry.is_enabled(m) for m in modules)

    @property
    def imperial(self) -> bool:
        return self.registry.settings_for("control_center").get("units", "imperial") == "imperial"

    def day(self, at: datetime) -> date:
        return at.astimezone(self.tz).date()

    def days(self) -> list[date]:
        first, last = self.day(self.start), self.day(self.end - timedelta(microseconds=1))
        return [first + timedelta(days=i) for i in range((last - first).days + 1)]


# ---- text helpers --------------------------------------------------------------------------------------------
def fmt_day(d: date, weekday: bool = True) -> str:
    return f"{d:%a, %b} {d.day}" if weekday else f"{d:%b} {d.day}"


def fmt_span(a: date, b: date) -> str:
    end = f"{b.day}, {b.year}" if (a.year, a.month) == (b.year, b.month) else f"{fmt_day(b, False)}, {b.year}"
    start = fmt_day(a, False) + (f", {a.year}" if a.year != b.year else "")
    return f"{start} – {end}" if a != b else f"{fmt_day(a, False)}, {a.year}"


def fmt_time(at: datetime, tz: ZoneInfo) -> str:
    t = at.astimezone(tz)
    return f"{t:%a} {t.hour % 12 or 12}:{t:%M} {t:%p}"


def fmt_bytes(n: float) -> str:
    gb = n / 1e9
    return f"{gb:,.0f} GB" if gb >= 100 else f"{gb:.1f} GB" if gb >= 1 else f"{n / 1e6:.0f} MB"


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# ---- sections ------------------------------------------------------------------------------------------------
async def places(c: Ctx) -> Section | None:
    """Where the RV was (stays, or places found from GPS when there are none) and how far it drove."""
    rows: list[tuple[str, str]] = []
    if c.on("reservations"):
        first, last = c.day(c.start), c.day(c.end - timedelta(microseconds=1))
        stays = (await c.session.execute(select(Stay).where(
            Stay.cancelled_at.is_(None), Stay.arrival_date <= last, Stay.departure_date > first)
            .order_by(Stay.arrival_date))).scalars().all()
        rows = [(s.name, fmt_span(s.arrival_date, s.departure_date)) for s in stays]
    if c.on("trips"):
        from rvcc.modules.trips.models import TrackPoint, TripStop
        from rvcc.modules.trips.tracker import km

        if not rows:
            stops = (await c.session.execute(select(TripStop).where(
                TripStop.source != "demo", TripStop.arrived_at < c.end,
                (TripStop.departed_at.is_(None)) | (TripStop.departed_at > c.start)).order_by(TripStop.arrived_at))).scalars().all()
            rows = [(s.name, "since " + fmt_day(c.day(s.arrived_at)) if s.departed_at is None
                     else fmt_span(c.day(s.arrived_at), c.day(s.departed_at))) for s in stops]
        pts = (await c.session.execute(select(TrackPoint.latitude, TrackPoint.longitude).where(
            TrackPoint.observed_at >= c.start, TrackPoint.observed_at < c.end).order_by(TrackPoint.observed_at))).all()
        dist = sum(km(a[0], a[1], b[0], b[1]) for a, b in zip(pts, pts[1:]))
        if dist >= 8:  # less is a drive around the campground or GPS noise
            rows.append(("Driven", f"about {dist * 0.621371:,.0f} mi" if c.imperial else f"about {dist:,.0f} km"))
    return Section("Where we were", rows) if rows else None


async def stay_info(c: Ctx) -> Section | None:
    s = c.stay
    if s is None:
        return None
    nights = (s.departure_date - s.arrival_date).days
    rows = [("Dates", fmt_span(s.arrival_date, s.departure_date))]
    if s.site:
        rows.append(("Site", s.site))
    if s.hookups:
        rows.append(("Hookups", ", ".join(s.hookups)))
    return Section("The stay", rows, highlight=("Nights", str(nights)))


async def internet(c: Ctx) -> Section | None:
    if not c.on("network"):
        return None
    from rvcc.modules.network.settings import NetworkSettings
    from rvcc.modules.network.tracking import report as r

    s = NetworkSettings.model_validate(c.registry.settings_for("network"))
    ifaces = r.interfaces(s)
    span = (c.end - c.start).total_seconds()
    covered = await r.covered_seconds(c.session, c.start, c.end)
    if covered <= 0:
        return None  # nothing was monitored: unknown, not zero
    open_end = c.end >= c.now
    used = await r.wan_window(c.session, list(ifaces.values()), c.start, c.end, open_end)
    total = sum(sum(v) for v in used.values())
    names = {p: plan.display_name for p, plan in (await r.plans(c.session, s)).items()}
    rows = [("Total", f"{fmt_bytes(total)} ({fmt_bytes(sum(v[0] for v in used.values()))} down, "
                      f"{fmt_bytes(sum(v[1] for v in used.values()))} up)")]
    rows += [(names[p], fmt_bytes(sum(used[i]))) for p, i in ifaces.items() if i in used and sum(used[i])]
    if c.stay is None:
        prev = c.start - (c.end - c.start)
        if await r.covered_seconds(c.session, prev, c.start) >= 0.95 * span:
            before = sum(sum(v) for v in (await r.wan_window(c.session, list(ifaces.values()), prev, c.start)).values())
            if before:
                pct = round(100 * (total - before) / before)
                rows.append(("Compared to the week before", f"{abs(pct)}% {'more' if pct > 0 else 'less'}" if pct else "the same"))
    dev = await r.device_rows(c.session, await r.device_window(c.session, c.start, c.end, open_end), c.now,
                              include_hidden=False, devices_ok=False, owners={})
    items = [f"{d['name']}: {fmt_bytes(d['total_bytes'])}" for d in dev if d["total_bytes"] > 0][:5]
    bars = []
    for b in await r.wan_buckets(c.session, list(ifaces.values()), c.start, c.end, 86400, c.tz):
        n = sum(sum(v) for v in b["bytes"].values())
        known = b["covered_s"] > 0
        bars.append(Bar(fmt_day(c.day(b["start"])), n if known else None, fmt_bytes(n) if known else "no data"))
    note = "Devices are an estimate and don't add up to the total." if items else ""
    if covered < 0.95 * span:
        note = f"Monitored {round(100 * covered / span)}% of the time, so the real use may be higher. {note}".strip()
    return Section("Internet", rows, "Used per day", bars, [f"Top devices: {', '.join(items)}"] if items else [], note,
                   ("Internet used", fmt_bytes(total)))


async def solar(c: Ctx) -> Section | None:
    """Energy per day, added up from the charger's stored power samples. Gaps in the samples count as unknown."""
    if not c.on("tbb_power"):
        return None
    from rvcc.modules.tbb_power import devices as dev
    from rvcc.modules.tbb_power import settings_from
    from rvcc.modules.tbb_power.models import TBBSample

    s = settings_from(c.registry)
    keys = [d.key for d in s.active() if d.kind == dev.SOLAR_CHARGER.key]
    longest = timedelta(seconds=max(600, 5 * s.sample_seconds))
    wh: dict[date, float] = defaultdict(float)
    peak, low_v = 0.0, None
    known = timedelta()
    for key in keys:
        prev = None
        for at, w, unit, v in (await c.session.execute(select(
                TBBSample.at, TBBSample.values["output_power"].as_float(), TBBSample.units["output_power"].as_string(),
                TBBSample.values["battery_voltage"].as_float())
                .where(TBBSample.device_key == key, TBBSample.at >= c.start, TBBSample.at < c.end).order_by(TBBSample.at))).all():
            if v is not None and v > 0:
                low_v = v if low_v is None else min(low_v, v)
            if w is None:
                continue
            w = max(0.0, w) * (1000 if unit == "kW" else 1)
            peak = max(peak, w)
            if prev is not None and at - prev[0] <= longest:
                wh[c.day(prev[0])] += (w + prev[1]) / 2 * (at - prev[0]).total_seconds() / 3600
                known += at - prev[0]
            prev = (at, w)
    if not wh:
        return None
    total = sum(wh.values()) / 1000
    rows = [("Produced", f"about {total:.1f} kWh"), ("Highest output", f"{peak:,.0f} W")]
    if low_v is not None:
        rows.append(("Lowest battery voltage", f"{low_v:.1f} V"))
    bars = [Bar(fmt_day(d), wh.get(d), f"{wh[d] / 1000:.1f} kWh" if d in wh else "no data") for d in c.days()]
    span = (c.end - c.start) * len(keys)
    note = f"The charger was read {round(100 * (known / span))}% of the time, so the real figure may be higher." if known < 0.95 * span else ""
    return Section("Solar", rows, "Produced per day", bars, note=note, highlight=("Solar produced", f"{total:.1f} kWh"))


async def propane(c: Ctx) -> Section | None:
    if not c.on("propane"):
        return None
    from rvcc.modules import propane as pr
    from rvcc.modules.propane import calc
    from rvcc.modules.propane.models import PropaneSample

    s = pr.settings_from(c.registry)
    tanks = s.active_tanks()
    pts: dict[str, list] = {t.key: [] for t in tanks}
    for key, at, pct in (await c.session.execute(select(PropaneSample.tank_key, PropaneSample.at, PropaneSample.percent).where(
            PropaneSample.tank_key.in_(list(pts)), PropaneSample.at >= c.start, PropaneSample.at < c.end)
            .order_by(PropaneSample.at))).all():
        pts[key].append((at, pct))
    days = c.days()
    logged = await pr.logged_refills(c.session, days[0], days[-1])
    if not any(pts.values()) and not logged:
        return None
    used = calc.consumption([calc.TankHistory(t.key, t.location, t.capacity_lb, pts[t.key]) for t in tanks], now=c.end,
                            refill_min_pct=s.refill_min_pct, tz=c.tz.key, window_days=(c.end - c.start).days + 2)
    measured = any(pts.values())
    rows = [("Used", f"about {used['used_lb']:.1f} lb")] if measured else []
    rows += [(f"{t.location} at the end", f"{pts[t.key][-1][1]:.0f}% (about {pts[t.key][-1][1] / 100 * t.capacity_lb:.0f} lb)")
             for t in tanks if pts[t.key]]
    if c.stay is None:
        snap = (await pr.snapshot(c.session, s, ha_enabled=c.on("homeassistant")))["combined"]
        left = calc.days_remaining(snap["remaining_lb"], await pr.estimate(c.session, s, c.tz.key), snap["complete"])
        if left is not None:
            rows.append(("Lasts about", plural(round(left), "more day")))
    paid = calc.cost_summary([(r.cost, r.gallons) for r in logged])
    if paid["cost"] is not None:
        rows.append(("Spent on refills", f"${paid['cost']:,.2f}"))
    known = [(r.tank_key, r.filled_on) for r in logged]
    items = [f"{r['location']} refilled or swapped {fmt_time(r['at'], c.tz)} ({r['from_pct']:.0f}% to {r['to_pct']:.0f}%)"
             for r in used["refills"] if not calc.is_logged(r["tank"], c.day(r["at"]), known)]
    for r in reversed(logged):
        facts = [f"{r.gallons:g} gal" if r.gallons else "", f"${r.cost:,.2f}" if r.cost is not None else "", r.place]
        items.append(f"{r.tank_name} refilled {fmt_day(r.filled_on)}" + "".join(f", {f}" for f in facts if f))
    return Section("Propane", rows, items=items,
                   highlight=("Propane used", f"{used['used_lb']:.1f} lb") if measured else None)


async def tanks(c: Ctx) -> Section | None:
    """Dumps and refills, and the level of each holding tank at the end of the period."""
    if not c.on("compass"):
        return None
    from rvcc.modules import compass
    from rvcc.modules.compass import history, valves
    from rvcc.modules.compass.models import CompassEvent

    s = compass.settings_from(c.registry)
    devs = {d.key: d for d in history.tracked(s) if d.kind == "holding_tank"}
    if not devs:
        return None
    levels = await history.series(c.session, list(devs), c.start, c.end)
    opened = {k for k, ps in (await valves.periods(c.session, list(devs))).items()
              if any(a < c.end and (b is None or b >= c.end) for a, b in ps)}
    rows = [(d.name, f"{levels[k][-1][1]:.0f}%{', valve left open' if k in opened else ''}") for k, d in devs.items() if levels.get(k) and levels[k][-1][1] is not None]
    events = (await c.session.execute(select(CompassEvent).where(
        CompassEvent.device_key.in_(list(devs)), CompassEvent.dismissed.is_(False), CompassEvent.at >= c.start,
        CompassEvent.at < c.end).order_by(CompassEvent.at))).scalars().all()
    items = [f"{devs[e.device_key].name} {'refilled' if e.kind == 'refill' else 'dumped'} {fmt_time(e.at, c.tz)}" for e in events]
    if not rows and not items:
        return None
    return Section("Tanks at the end", rows, items=items)


async def climate(c: Ctx) -> Section | None:
    if not c.on("smart_devices"):
        return None
    from rvcc.modules.smart_devices.models import SmartDevice, SmartSample

    rows = []
    for name, low, high in (await c.session.execute(
            select(SmartDevice.name, func.min(SmartSample.value), func.max(SmartSample.value))
            .join(SmartSample, SmartSample.device_id == SmartDevice.id)
            .where(SmartDevice.enabled.is_(True), SmartSample.metric == "temperature", SmartSample.at >= c.start, SmartSample.at < c.end)
            .group_by(SmartDevice.id).order_by(SmartDevice.position, SmartDevice.name))).all():
        low, high = (v * 9 / 5 + 32 if c.imperial else v for v in (low, high))
        rows.append((name, f"{low:.0f}° to {high:.0f}°{'F' if c.imperial else 'C'}"))
    return Section("Temperatures", rows) if rows else None


async def alerts(c: Ctx) -> Section | None:
    """Warnings and critical alerts, the same alert counted together. Info alerts are left out as noise."""
    if not c.on("alerts"):
        return None
    from rvcc.modules.control_center.models import Alert

    found: dict[str, list[Alert]] = defaultdict(list)
    for a in (await c.session.execute(select(Alert).where(
            Alert.raised_at >= c.start, Alert.raised_at < c.end, Alert.severity.in_(("warning", "critical")))
            .order_by(Alert.raised_at))).scalars():
        found[a.key].append(a)
    if not found:
        return Section("Alerts", items=["No warnings or critical alerts."])
    groups = sorted(found.values(), key=lambda g: (all(a.severity != "critical" for a in g), -len(g)))
    items = []
    for g in groups[:8]:
        worst = next((a for a in g if a.severity == "critical"), g[-1])
        times = fmt_time(g[0].raised_at, c.tz) if len(g) == 1 else f"{len(g)} times"
        still = ", still active" if any(a.cleared_at is None for a in g) else ""
        items.append(f"{'Critical: ' if worst.severity == 'critical' else ''}{worst.title} ({times}{still})")
    if len(groups) > 8:
        items.append(f"and {len(groups) - 8} more")
    return Section("Alerts", items=items)


async def maintenance(c: Ctx) -> Section | None:
    if not c.on("maintenance"):
        return None
    from rvcc.modules.maintenance import service

    s = service.MaintenanceSettings.model_validate(c.registry.settings_for("maintenance"))
    due = service.attention(await service.snapshot(c.session, s, c.day(c.now)))
    return Section("Maintenance to do", items=[f"{d.vehicle.name}: {d.item.name}. {d.detail}." for d in due[:8]]) if due else None


async def coming_up(c: Ctx) -> Section | None:
    if not c.on("reservations"):
        return None
    today = c.day(c.now)
    nxt = (await c.session.execute(select(Stay).where(Stay.cancelled_at.is_(None), Stay.arrival_date >= today)
                                   .order_by(Stay.arrival_date).limit(2))).scalars().all()
    rows = [(s.name, f"{fmt_span(s.arrival_date, s.departure_date)} ({plural((s.departure_date - s.arrival_date).days, 'night')})")
            for s in nxt if c.stay is None or s.id != c.stay.id]
    return Section("Coming up", rows) if rows else None


SectionFn = Callable[[Ctx], Awaitable[Section | None]]
WEEKLY: tuple[SectionFn, ...] = (places, internet, solar, propane, tanks, climate, alerts, maintenance, coming_up)
STAY: tuple[SectionFn, ...] = (stay_info, internet, solar, propane, tanks, climate, alerts, coming_up)


async def collect(fns: tuple[SectionFn, ...], registry, start: datetime, end: datetime, tz: ZoneInfo, now: datetime,
                  stay: Stay | None = None) -> list[Section]:
    start, end = start.astimezone(UTC), end.astimezone(UTC)  # durations are wrong across DST in a local zone
    out = []
    for fn in fns:
        try:
            async with database.session() as session:
                sec = await fn(Ctx(session, registry, start, end, tz, now, stay))
        except Exception:  # noqa: BLE001  (one broken section must not cost the whole report)
            log.exception("report section %s failed; left out", fn.__name__)
            continue
        if sec is not None:
            out.append(sec)
    return out


# ---- reports -------------------------------------------------------------------------------------------------
async def weekly(registry, start: datetime, end: datetime, tz: ZoneInfo, now: datetime) -> Report:
    end = min(end, now)
    span = fmt_span(start.astimezone(tz).date(), (end - timedelta(microseconds=1)).astimezone(tz).date())
    return Report(f"RV weekly report: {span}", "Weekly report", span, await collect(WEEKLY, registry, start, end, tz, now))


async def stay_window(session: AsyncSession, s: Stay, now: datetime, trips_on: bool) -> tuple[datetime, datetime]:
    """From arrival to departure: as the GPS saw them when the trip log linked the place to this stay, else
    check-in to check-out. Never later than now."""
    tm = timing.timing(s.arrival_date, s.departure_date, s.timezone, s.check_in_time, s.check_out_time, now)
    start, end = tm.check_in_at.astimezone(UTC), tm.check_out_at.astimezone(UTC)
    if trips_on:
        from rvcc.modules.trips.models import TripStop

        stops = (await session.execute(select(TripStop.arrived_at, TripStop.departed_at)
                                       .where(TripStop.stay_id == s.id))).all()
        if stops:
            arrived = min(a for a, _ in stops)
            if abs(arrived - start) <= timedelta(days=1):
                start = arrived
            left = [d for _, d in stops]
            if all(left) and timedelta(0) < end - max(left) <= timedelta(days=1):
                end = max(left)
    return start, max(start, min(end, now))


async def stay_report(session: AsyncSession, registry, s: Stay, now: datetime) -> Report:
    tz = ZoneInfo(s.timezone)
    start, end = await stay_window(session, s, now, registry.is_enabled("trips"))
    left = timing.timing(s.arrival_date, s.departure_date, s.timezone, s.check_in_time, s.check_out_time, now).phase == "past"
    sub = f"{fmt_time(start, tz)} to {fmt_time(end, tz)}" + ("" if left else " (so far)")
    sections = await collect(STAY, registry, start, end, tz, now, s) if end > start else []
    return Report(f"Stay report: {s.name}", s.name, sub, sections, empty="This stay hasn't started yet.")
