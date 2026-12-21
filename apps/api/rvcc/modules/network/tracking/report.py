"""Reports over the tracking tables: periods, WAN usage per provider, device usage, plans, stays.

WAN numbers come only from the Starlink and Cellular interfaces. LAN, Guest and Tailscale are reported
separately as informational and are never added to internet use. Device numbers are an estimate from
BandwidthD and are never added to WAN numbers.

Days are local to the reporting zone timeline (the RV's zone at the time, see zones.Timeline). While hourly rows exist for a day, the day is summed from them
(correct in any zone, also right after a zone change); older days come from the daily table.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..settings import NetworkSettings
from .models import CollectorStatus, CoverageHourly, DataPlan, DeviceDaily, DeviceHourly, IpHistory, NetDevice, WanDaily, WanHourly, WanSample, WanState
from .zones import cycle_start, day_bounds, day_label, local_day, next_cycle_start, zone

PROVIDERS = ("starlink", "cellular")
DEFAULT_NAMES = {"starlink": "Starlink", "cellular": "Cellular"}
PERIODS = ("today", "yesterday", "7d", "30d", "month", "prev_month", "cycle", "custom")
CATEGORIES = ["Phones", "Tablets", "Computers", "TVs / Streaming", "Gaming", "Smart Home", "Cameras",
              "Network Infrastructure", "Servers", "Other"]


def interfaces(s: NetworkSettings) -> dict[str, str]:
    """provider -> router interface (only these count as internet use)."""
    return {"starlink": s.starlink_interface.strip(), "cellular": s.cellular_interface.strip()}


def info_interfaces(s: NetworkSettings) -> list[tuple[str, str]]:
    wan = set(interfaces(s).values())
    out = []
    for part in s.info_interfaces.split(","):
        iface, _, name = part.strip().partition("=")
        if iface.strip() and iface.strip() not in wan:
            out.append((iface.strip(), name.strip() or iface.strip()))
    return out


# ---- periods ---------------------------------------------------------------------------------
@dataclass
class Period:
    key: str
    label: str
    start: date  # first local day (inclusive)
    end: date  # last local day (inclusive)
    start_at: datetime | None = None  # exact window (last hour / 6 h / 24 h / a stay), else whole days
    end_at: datetime | None = None


def resolve_period(key: str, today: date, *, cycle_day: int = 1, start: date | None = None,
                   end: date | None = None) -> Period:
    if key == "today":
        return Period(key, "Today", today, today)
    if key == "yesterday":
        y = today - timedelta(days=1)
        return Period(key, "Yesterday", y, y)
    if key == "7d":
        return Period(key, "Last 7 days", today - timedelta(days=6), today)
    if key == "30d":
        return Period(key, "Last 30 days", today - timedelta(days=29), today)
    if key == "month":
        return Period(key, "This month", today.replace(day=1), today)
    if key == "prev_month":
        last = today.replace(day=1) - timedelta(days=1)
        return Period(key, "Previous month", last.replace(day=1), last)
    if key == "cycle":
        return Period(key, "Current billing cycle", cycle_start(today, cycle_day), today)
    if key == "custom":
        if start is None or end is None:
            raise ValueError("A custom range needs a start and an end date.")
        if end < start:
            start, end = end, start
        if (end - start).days > 3660:
            raise ValueError("Pick a range of at most ten years.")
        return Period(key, "Custom range", start, end)
    raise ValueError(f"Unknown period {key!r}.")


def days_in(p: Period) -> list[date]:
    return [p.start + timedelta(days=i) for i in range((p.end - p.start).days + 1)]


WINDOW_HOURS = {"1h": 1, "6h": 6, "24h": 24}


def bucket_seconds(span_s: float) -> int:
    """Adaptive chart resolution for an exact window."""
    for limit, step in ((2 * 3600, 60), (12 * 3600, 300), (36 * 3600, 900), (8 * 86400, 3600)):
        if span_s <= limit:
            return step
    return 86400


async def wan_buckets(session: AsyncSession, ifaces: list[str], start: datetime, end: datetime, step: int,
                      z=None) -> list[dict]:
    """Bytes per interface in buckets of `step` seconds (86400 = local days of z), with how much of each
    bucket was monitored, so a gap in monitoring is never shown as zero use."""
    edges: list[datetime] = []
    if step >= 86400 and z is not None:
        d = local_day(start, z)
        while True:
            a, b = day_bounds(d, z)
            edges.append(max(a, start))
            if b >= end:
                break
            d += timedelta(days=1)
        edges.append(end)
    else:
        t = datetime.fromtimestamp(int(start.timestamp()) // step * step, UTC)
        while t < end:
            edges.append(max(t, start))
            t += timedelta(seconds=step)
        edges.append(end)
    out = [{"start": a, "end": b, "bytes": {i: [0, 0] for i in ifaces}, "covered_s": 0.0} for a, b in zip(edges, edges[1:])]
    if not out:
        return out

    def slot(t: datetime) -> int | None:
        lo, hi = 0, len(out) - 1
        while lo <= hi:
            m = (lo + hi) // 2
            if t < out[m]["start"]:
                hi = m - 1
            elif t >= out[m]["end"]:
                lo = m + 1
            else:
                return m
        return None

    if step < 3600:  # raw samples (kept 7 days): each delta in the bucket of its sample time
        rows = (await session.execute(select(WanSample.interface, WanSample.sample_ts, WanSample.delta_rx, WanSample.delta_tx,
                                             WanSample.elapsed_s).where(
            WanSample.interface.in_(ifaces), WanSample.sample_ts > start, WanSample.sample_ts <= end))).all()
        seen: dict[datetime, float] = {}
        for iface, t, rx, tx, el in rows:
            k = slot(t - timedelta(microseconds=1))
            if k is None:
                continue
            out[k]["bytes"][iface][0] += rx or 0
            out[k]["bytes"][iface][1] += tx or 0
            if el and el <= 600:
                seen[t] = max(seen.get(t, 0.0), el)
        for t, el in seen.items():
            k = slot(t - timedelta(microseconds=1))
            if k is not None:
                out[k]["covered_s"] += el
    else:
        h0 = start.replace(minute=0, second=0, microsecond=0)
        for iface, hour, rx, tx in (await session.execute(select(
                WanHourly.interface, WanHourly.hour, WanHourly.rx_bytes, WanHourly.tx_bytes).where(
                WanHourly.interface.in_(ifaces), WanHourly.hour >= h0, WanHourly.hour < end))).all():
            for b in out[max(0, (slot(max(hour, start)) or 0)):]:
                if b["start"] >= hour + timedelta(hours=1):
                    break
                f = _overlap(hour, b["start"], b["end"])
                b["bytes"][iface][0] += int(rx * f)
                b["bytes"][iface][1] += int(tx * f)
        for hour, secs in (await session.execute(select(CoverageHourly.hour, CoverageHourly.covered_s).where(
                CoverageHourly.hour >= h0, CoverageHourly.hour < end))).all():
            for b in out[max(0, (slot(max(hour, start)) or 0)):]:
                if b["start"] >= hour + timedelta(hours=1):
                    break
                b["covered_s"] += min(secs, 3600.0) * _overlap(hour, b["start"], b["end"])
    for b in out:
        span = max((b["end"] - b["start"]).total_seconds(), 1.0)
        b["coverage_pct"] = round(min(100.0, 100 * b["covered_s"] / span), 1)
    return out


async def day_coverage(session: AsyncSession, first: date, last: date, z) -> dict[date, float]:
    """Monitored share of each local day (0..100)."""
    start, _ = day_bounds(first, z)
    _, end = day_bounds(last, z)
    out: dict[date, float] = defaultdict(float)
    for hour, secs in (await session.execute(select(CoverageHourly.hour, CoverageHourly.covered_s).where(
            CoverageHourly.hour >= start, CoverageHourly.hour < end))).all():
        out[local_day(hour, z)] += min(float(secs or 0), 3600.0)
    res = {}
    d = first
    while d <= last:
        a, b = day_bounds(d, z)
        res[d] = round(min(100.0, 100 * out.get(d, 0.0) / max((b - a).total_seconds(), 1.0)), 1)
        d += timedelta(days=1)
    return res


# ---- WAN -------------------------------------------------------------------------------------
async def _hourly_floor(session: AsyncSession, table) -> datetime | None:
    return (await session.execute(select(func.min(table.hour)))).scalar()


async def split_days(session: AsyncSession, hourly, daily, first: date, last: date, z: ZoneInfo
                     ) -> tuple[date | None, date | None]:
    """Which days come from hourly rows and which from daily rows.
    Returns (first day summed from hourly, last day taken from daily); either can be None.

    Days fully covered by hourly rows use them (right in any zone). Days before the oldest hourly row
    use daily rows. The day of the oldest hourly row is partly covered when older hours were pruned:
    it uses its daily row if one was built in this zone, otherwise its hours."""
    floor = (await session.execute(select(func.min(hourly.hour)))).scalar()
    if floor is None:
        return None, last  # no hourly rows at all: only daily rows can exist
    d = max(first, local_day(floor, z))
    if day_bounds(d, z)[0] < floor and d <= last:
        built = (await session.execute(select(func.count()).select_from(daily).where(
            daily.day == d, daily.tz == day_label(d, z)))).scalar()
        if built:
            d += timedelta(days=1)
    hourly_from = d if d <= last else None
    daily_to = min(last, d - timedelta(days=1)) if d > first else None
    return hourly_from, daily_to


async def wan_by_day(session: AsyncSession, ifaces: list[str], first: date, last: date, z: ZoneInfo
                     ) -> dict[date, dict[str, list[int]]]:
    """{local day: {interface: [rx, tx]}} for first..last inclusive."""
    out: dict[date, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    if not ifaces:
        return out
    hourly_from, daily_to = await split_days(session, WanHourly, WanDaily, first, last, z)
    if hourly_from is not None:
        start, _ = day_bounds(hourly_from, z)
        _, end = day_bounds(last, z)
        for iface, hour, rx, tx in (await session.execute(
                select(WanHourly.interface, WanHourly.hour, WanHourly.rx_bytes, WanHourly.tx_bytes)
                .where(WanHourly.interface.in_(ifaces), WanHourly.hour >= start, WanHourly.hour < end))).all():
            d = local_day(hour, z)
            out[d][iface][0] += rx
            out[d][iface][1] += tx
    if daily_to is not None:
        for iface, day, rx, tx in (await session.execute(
                select(WanDaily.interface, WanDaily.day, WanDaily.rx_bytes, WanDaily.tx_bytes)
                .where(WanDaily.interface.in_(ifaces), WanDaily.day >= first, WanDaily.day <= daily_to))).all():
            out[day][iface][0] += rx
            out[day][iface][1] += tx
    return out


async def wan_window(session: AsyncSession, ifaces: list[str], start: datetime, end: datetime,
                     open_end: bool = False) -> dict[str, list[int]]:
    """Bytes per interface between two moments, from hourly rows (partial hours pro rata).
    open_end: `end` is now, so the current hour counts whole (all of its bytes are before now)."""
    out: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    if end <= start or not ifaces:
        return out
    h0 = start.replace(minute=0, second=0, microsecond=0)
    rows = (await session.execute(select(WanHourly.interface, WanHourly.hour, WanHourly.rx_bytes, WanHourly.tx_bytes)
                                  .where(WanHourly.interface.in_(ifaces), WanHourly.hour >= h0, WanHourly.hour < end))).all()
    for iface, hour, rx, tx in rows:
        frac = _overlap(hour, start, end + timedelta(hours=1) if open_end else end)
        out[iface][0] += int(rx * frac)
        out[iface][1] += int(tx * frac)
    return out


def _overlap(hour: datetime, start: datetime, end: datetime) -> float:
    a, b = max(hour, start), min(hour + timedelta(hours=1), end)
    return max(0.0, (b - a).total_seconds() / 3600)


async def throughput(session: AsyncSession, ifaces: dict[str, str], start: datetime, end: datetime) -> dict:
    """Mbps over time per provider. Up to 2 days: 5-minute averages of raw samples; longer: hourly averages."""
    span = (end - start).total_seconds()
    out: dict[str, list] = {p: [] for p in ifaces}
    rev = {v: k for k, v in ifaces.items()}
    if span <= 2 * 86400:
        bucket = 300
        rows = (await session.execute(text(
            "SELECT interface, to_timestamp(floor(extract(epoch FROM sample_ts) / :b) * :b) AS t, "
            "SUM(delta_rx) AS rx, SUM(delta_tx) AS tx, SUM(elapsed_s) AS secs, MAX(rx_bps) AS mrx "
            "FROM net_wan_samples WHERE interface = ANY(:i) AND sample_ts >= :s AND sample_ts < :e "
            "AND kind IN ('normal', 'reset') AND elapsed_s > 0 GROUP BY interface, t ORDER BY t"),
            {"b": bucket, "i": list(ifaces.values()), "s": start, "e": end})).all()
        res = "5 min"
    else:
        rows = (await session.execute(text(
            "SELECT interface, hour AS t, rx_bytes AS rx, tx_bytes AS tx, seconds AS secs, max_rx_bps AS mrx "
            "FROM net_wan_hourly WHERE interface = ANY(:i) AND hour >= :s AND hour < :e ORDER BY hour"),
            {"i": list(ifaces.values()), "s": start, "e": end})).all()
        res = "1 hour"
    for iface, t, rx, tx, secs, mrx in rows:
        if not secs:
            continue
        rx, tx, secs, mrx = float(rx or 0), float(tx or 0), float(secs), float(mrx or 0)  # SUM() of BIGINT is numeric
        out[rev[iface]].append([int(t.timestamp() * 1000), round(rx * 8 / secs / 1e6, 2), round(tx * 8 / secs / 1e6, 2),
                                round((mrx or 0) / 1e6, 1)])
    return {"resolution": res, "series": out}


# ---- plans -----------------------------------------------------------------------------------
async def plans(session: AsyncSession, s: NetworkSettings) -> dict[str, DataPlan]:
    rows = {p.provider: p for p in (await session.execute(select(DataPlan))).scalars()}
    for p in PROVIDERS:
        if p not in rows:
            rows[p] = DataPlan(provider=p, display_name=DEFAULT_NAMES[p], cycle_day=s.usage_cycle_day, allowance_gb=None,
                               unlimited=True, warn_pcts=[75, 90, 100], monthly_cost=None, overage_cost_per_gb=None,
                               overage_note="", daily_alert_gb=None)
    return rows


def plan_dict(p: DataPlan) -> dict:
    return {"provider": p.provider, "display_name": p.display_name, "cycle_day": p.cycle_day, "allowance_gb": p.allowance_gb,
            "unlimited": p.unlimited, "warn_pcts": sorted(p.warn_pcts or []), "monthly_cost": p.monthly_cost,
            "overage_cost_per_gb": p.overage_cost_per_gb, "overage_note": p.overage_note, "daily_alert_gb": p.daily_alert_gb,
            "initial_used_gb": p.initial_used_gb,
            "initial_used_cycle": p.initial_used_cycle.isoformat() if p.initial_used_cycle else None,
            "billing_tz": p.billing_tz or ""}


MIN_HISTORY_S = 86400  # averages and projections need at least 24 monitored hours


def plan_math(used: int, start: date, nxt: date, now: datetime, z, allowance_gb: float | None,
              unlimited: bool, overage_cost_per_gb: float | None = None, *, offset_gb: float = 0.0,
              covered_s: float | None = None, rolling_bytes: int | None = None, rolling_covered_s: float | None = None,
              monitoring_start: datetime | None = None, monthly_cost: float | None = None) -> dict:
    """Used / remaining / projection for one billing cycle (decimal GB).

    used = bytes measured this cycle; offset_gb = what the provider counted before monitoring began.
    Averages divide by monitored time (covered_s), never by calendar days, and need 24 monitored hours.
    The projection uses the last 7 days' monitored average (rolling), else the whole cycle's.
    covered_s None = coverage unknown (treated as fully monitored, for callers without coverage data).
    """
    start_dt, _ = day_bounds(start, z)
    end_dt, _ = day_bounds(nxt, z)
    total_days = (nxt - start).days
    elapsed_s = max((now - start_dt).total_seconds(), 1.0)
    left_days = max((end_dt - now).total_seconds() / 86400, 0.0)
    measured_gb = used / 1e9
    used_gb = measured_gb + (offset_gb or 0.0)
    cov = elapsed_s if covered_s is None else min(covered_s, elapsed_s)
    enough = cov >= MIN_HISTORY_S
    avg = measured_gb / (cov / 86400) if enough else None
    roll = None
    if rolling_bytes is not None and rolling_covered_s and rolling_covered_s >= MIN_HISTORY_S:
        roll = (rolling_bytes / 1e9) / (rolling_covered_s / 86400)
    rate = roll if roll is not None else avg
    projected = used_gb + rate * left_days if rate is not None else None
    mon_from = max(start_dt, monitoring_start) if monitoring_start else start_dt
    partial = (monitoring_start is not None and monitoring_start > start_dt) or (covered_s is not None and cov < 0.95 * elapsed_s)
    out = {"cycle_start": start.isoformat(), "cycle_end": (nxt - timedelta(days=1)).isoformat(), "days_in_cycle": total_days,
           "days_remaining": round(left_days, 1), "used_gb": round(used_gb, 3), "measured_gb": round(measured_gb, 3),
           "offset_gb": round(offset_gb or 0.0, 3),
           "daily_avg_gb": round(avg, 3) if avg is not None else None,
           "rolling7_avg_gb": round(roll, 3) if roll is not None else None,
           "projected_gb": round(projected, 2) if projected is not None else None,
           "insufficient_history": not enough, "monitored_hours": round(cov / 3600, 1),
           "coverage_pct": round(min(100.0, 100 * cov / elapsed_s), 1), "monitoring_start": mon_from.isoformat(),
           "partial": partial,
           "remaining_gb": None, "pct": None, "recommended_daily_gb": None,
           "projected_overage_gb": None, "projected_overage_cost": None,
           "cost_per_gb": round(monthly_cost / used_gb, 2) if monthly_cost and used_gb >= 0.1 else None,
           "projected_cost_per_gb": round(monthly_cost / projected, 2) if monthly_cost and projected and projected >= 0.1 else None}
    if allowance_gb and not unlimited:
        remaining = allowance_gb - used_gb
        out.update(remaining_gb=round(remaining, 3), pct=round(100 * used_gb / allowance_gb, 1),
                   recommended_daily_gb=round(max(remaining, 0) / max(left_days, 1 / 24), 3) if left_days > 0 else 0.0)
        if projected is not None:
            over = max(0.0, projected - allowance_gb)
            out["projected_overage_gb"] = round(over, 2)
            if overage_cost_per_gb:
                out["projected_overage_cost"] = round(over * overage_cost_per_gb, 2)
    return out


async def monitoring_start(session: AsyncSession) -> datetime | None:
    """When WAN monitoring began: the first monitored hour, else the first stored sample."""
    first = (await session.execute(select(func.min(CoverageHourly.hour)).where(CoverageHourly.covered_s > 0))).scalar()
    if first is None:
        first = (await session.execute(select(func.min(WanHourly.hour)))).scalar()
    return first


async def covered_seconds(session: AsyncSession, start: datetime, end: datetime) -> float:
    rows = (await session.execute(select(CoverageHourly.hour, CoverageHourly.covered_s).where(
        CoverageHourly.hour >= start.replace(minute=0, second=0, microsecond=0), CoverageHourly.hour < end))).all()
    total = 0.0
    for hour, secs in rows:
        total += min(secs, 3600.0) * _overlap(hour, start, end)  # partial hours pro rata
    return total


def billing_zone(p: DataPlan, z):
    from .zones import Timeline

    name = (p.billing_tz or "").strip()
    if name:
        zz = zone(name)
        if zz.key == name:
            return Timeline.fixed(zz)
    return z


async def plan_status(session: AsyncSession, s: NetworkSettings, now: datetime) -> list[dict]:
    from . import connections, timeline

    z = await timeline.load(session, s)
    ifaces = interfaces(s)
    mon = await monitoring_start(session)
    out = []
    for prov, p in (await plans(session, s)).items():
        bz = billing_zone(p, z)
        today = local_day(now, bz)
        start = cycle_start(today, p.cycle_day)
        nxt = next_cycle_start(start, p.cycle_day)
        start_dt, _ = day_bounds(start, bz)
        w = (await wan_window(session, [ifaces[prov]], start_dt, now, open_end=True)).get(ifaces[prov], [0, 0])
        rx, tx = w
        covered = await covered_seconds(session, start_dt, now)
        rw = (await wan_window(session, [ifaces[prov]], now - timedelta(days=7), now, open_end=True)).get(ifaces[prov], [0, 0])
        r_cov = await covered_seconds(session, now - timedelta(days=7), now)
        offset = p.initial_used_gb if p.initial_used_gb and p.initial_used_cycle == start else 0.0
        math = plan_math(rx + tx, start, nxt, now, bz, p.allowance_gb, p.unlimited, p.overage_cost_per_gb,
                         offset_gb=offset, covered_s=covered, rolling_bytes=rw[0] + rw[1], rolling_covered_s=r_cov,
                         monitoring_start=mon, monthly_cost=p.monthly_cost)
        days = await wan_by_day(session, [ifaces[prov]], start, today, bz)
        peak = max(((d, sum(v.get(ifaces[prov], [0, 0]))) for d, v in days.items()), key=lambda x: x[1], default=None)
        hist = await connections.history(session, max(start_dt, mon or start_dt), now, now)
        share = connections.active_share(hist, max(start_dt, mon or start_dt), now)
        tracked = sum(share.values())
        out.append({**plan_dict(p), "interface": ifaces[prov], "down_bytes": rx, "up_bytes": tx,
                    "billing_tz_effective": bz.key, **math,
                    "peak_day": {"date": peak[0].isoformat(), "gb": round(peak[1] / 1e9, 3)} if peak and peak[1] else None,
                    "active_pct": round(100 * share.get(prov, 0.0) / tracked, 1) if tracked else None,
                    "active_hours": round(share.get(prov, 0.0) / 3600, 1) if tracked else None})
    return out


async def collector_status(session: AsyncSession) -> dict[str, CollectorStatus]:
    return {r.source: r for r in (await session.execute(select(CollectorStatus))).scalars()}


def status_dict(st: CollectorStatus | None, now: datetime) -> dict | None:
    if st is None:
        return None
    return {"state": st.state, "last_attempt_at": st.last_attempt_at, "last_success_at": st.last_success_at,
            "last_error_at": st.last_error_at, "last_error": st.last_error, "consecutive_failures": st.consecutive_failures,
            "runs": st.runs, "imported": st.imported, "duplicates": st.duplicates, "malformed": st.malformed,
            "stale_skipped": st.stale_skipped, "missing_intervals": st.missing_intervals,
            "latest_interval_ts": st.latest_interval_ts, "last_duration_ms": st.last_duration_ms, "meta": st.meta or {},
            "age_seconds": round((now - st.last_success_at).total_seconds()) if st.last_success_at else None}


def _ts(v) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(v), UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _collector_health(health: dict, kind: str) -> tuple[str | None, datetime | None]:
    """The archive collector's own ok_at for WAN or device collection (its source names, matched loosely)."""
    words = ("wan",) if kind == "wan" else ("client", "device", "traffic", "bandwidth", "lan")
    for name, ok_at in (health or {}).items():
        if any(w in name.lower() for w in words) and not (kind != "wan" and "wan" == name.lower()):
            return name, _ts(ok_at)
    return None, None


def health(st: dict[str, CollectorStatus], now: datetime, s: NetworkSettings) -> dict:
    """Independent indicators: WAN collection, device collection, archive availability, Postgres sync,
    last successful import and the latest traffic interval. Each: state ok | stale | error | unknown."""
    stale_min = s.alert_collector_minutes or 5
    dev_stale_min = s.alert_stale_minutes or 30
    arc = st.get("archive")
    meta = (arc.meta or {}) if arc else {}
    hl = meta.get("health") or {}

    def age(t: datetime | None) -> int | None:
        return round((now - t).total_seconds()) if t else None

    def judge(t: datetime | None, minutes: float) -> str:
        if t is None:
            return "unknown"
        return "ok" if (now - t).total_seconds() <= minutes * 60 else "stale"

    wan_st, dev_st, sync = st.get("wan"), st.get("devices"), st.get("sync")
    wan_name, wan_ok = _collector_health(hl, "wan")
    dev_name, dev_ok = _collector_health(hl, "devices")
    wan_latest = wan_st.latest_interval_ts if wan_st else None
    newest_wan = wan_ok or (_ts(meta.get("latest_wan_ts")) if meta.get("latest_wan_ts") else None) or wan_latest
    traffic_latest = dev_st.latest_interval_ts if dev_st else None
    archive_state = "unknown" if arc is None else ("ok" if arc.state == "ok" else "error")
    wan_state = judge(newest_wan, stale_min)
    dev_state = judge(dev_ok or traffic_latest, dev_stale_min)
    # Why the archive isn't fine, in one word: missing | permission | sqlite (can't read it), stale (readable,
    # but the collector stopped writing), ok.
    if archive_state == "error":
        reason = meta.get("error_kind") or "sqlite"
    elif archive_state == "ok" and "stale" in (wan_state, dev_state):
        reason = "stale"
    else:
        reason = archive_state

    def lag(archive_ts, imported: datetime | None) -> int | None:
        a = _ts(archive_ts) if archive_ts else None
        if a is None or imported is None:
            return None
        return max(0, round((a - imported).total_seconds()))

    return {
        "wan_collection": {"state": wan_state, "at": newest_wan, "age_s": age(newest_wan),
                           "source": wan_name or "newest WAN sample"},
        "device_collection": {"state": dev_state, "at": dev_ok or traffic_latest,
                              "age_s": age(dev_ok or traffic_latest), "source": dev_name or "newest traffic interval"},
        "archive": {"state": archive_state, "at": arc.last_success_at if arc else None,
                    "error": arc.last_error if arc and arc.state != "ok" else None,
                    "read_mode": meta.get("read_mode"), "path": meta.get("path"), "health": hl, "reason": reason,
                    "kind": meta.get("error_kind") if archive_state == "error" else None,
                    "warnings": meta.get("warnings") or []},
        "sync": {"state": "unknown" if sync is None else ("ok" if sync.state == "ok" else "error"),
                 "at": sync.last_success_at if sync else None, "error": sync.last_error if sync and sync.state != "ok" else None,
                 "behind": (sync.meta or {}).get("behind") if sync else None,
                 # How far Postgres is behind the archive's newest row (seconds; 0 = caught up)
                 "lag_s": {"wan": lag(meta.get("latest_wan_ts"), wan_latest),
                           "devices": lag(meta.get("latest_traffic_ts"), traffic_latest)}},
        "last_import": {"at": sync.last_success_at if sync else None, "age_s": age(sync.last_success_at if sync else None),
                        "state": judge(sync.last_success_at if sync else None, stale_min)},
        "latest_wan": {"at": wan_latest, "age_s": age(wan_latest)},
        "latest_interval": {"at": traffic_latest, "age_s": age(traffic_latest),
                            "state": judge(traffic_latest, dev_stale_min + 2 * s.bandwidthd_interval_seconds / 60)},
        "stale": archive_state != "ok" or judge(sync.last_success_at if sync else None, stale_min) != "ok",
    }


def health_summary(h: dict) -> dict:
    """One line for the Overview: ok, or which parts need attention."""
    names = {"wan_collection": "WAN collection", "device_collection": "Device collection", "archive": "Archive database",
             "sync": "PostgreSQL sync", "last_import": "Last import", "latest_interval": "Latest traffic interval"}
    bad = [{"key": k, "name": n, "state": h[k]["state"], "detail": h[k].get("error")}
           for k, n in names.items() if h.get(k, {}).get("state") in ("error", "stale")]
    unknown = all(h.get(k, {}).get("state") == "unknown" for k in names)
    state = "unknown" if unknown else ("error" if any(b["state"] == "error" for b in bad) else "warning" if bad else "ok")
    return {"state": state, "problems": bad}


async def live_series(session: AsyncSession, ifaces: dict[str, str], start: datetime, end: datetime) -> dict:
    """Download/upload Mbps per provider from each WAN sample (about every 30 s) in [start, end]."""
    rev = {v: k for k, v in ifaces.items()}
    out: dict[str, list] = {p: [] for p in ifaces}
    for iface, t, rx, tx in (await session.execute(select(WanSample.interface, WanSample.sample_ts, WanSample.rx_bps,
                                                          WanSample.tx_bps).where(
            WanSample.interface.in_(list(ifaces.values())), WanSample.sample_ts >= start, WanSample.sample_ts <= end)
            .order_by(WanSample.sample_ts))).all():
        if rx is None and tx is None:
            continue
        out[rev[iface]].append([int(t.timestamp() * 1000), round((rx or 0) / 1e6, 2), round((tx or 0) / 1e6, 2)])  # bits/s
    return {"series": out, "from": start, "to": end}


# ---- devices ---------------------------------------------------------------------------------
async def device_totals(session: AsyncSession, first: date, last: date, z: ZoneInfo) -> dict[str, list]:
    """{device_key: [rx, tx, device_id, ip]} for local days first..last."""
    out: dict[str, list] = {}
    hourly_from, daily_to = await split_days(session, DeviceHourly, DeviceDaily, first, last, z)
    if hourly_from is not None:
        start, _ = day_bounds(hourly_from, z)
        _, end = day_bounds(last, z)
        for key, dev, ip, rx, tx in (await session.execute(
                select(DeviceHourly.device_key, DeviceHourly.device_id, DeviceHourly.ip,
                       func.sum(DeviceHourly.rx_bytes), func.sum(DeviceHourly.tx_bytes))
                .where(DeviceHourly.hour >= start, DeviceHourly.hour < end)
                .group_by(DeviceHourly.device_key, DeviceHourly.device_id, DeviceHourly.ip))).all():
            e = out.setdefault(key, [0, 0, dev, ip])
            e[0] += int(rx)
            e[1] += int(tx)
    if daily_to is not None:
        for key, dev, ip, rx, tx in (await session.execute(
                select(DeviceDaily.device_key, DeviceDaily.device_id, DeviceDaily.ip,
                       func.sum(DeviceDaily.rx_bytes), func.sum(DeviceDaily.tx_bytes))
                .where(DeviceDaily.day >= first, DeviceDaily.day <= daily_to)
                .group_by(DeviceDaily.device_key, DeviceDaily.device_id, DeviceDaily.ip))).all():
            e = out.setdefault(key, [0, 0, dev, ip])
            e[0] += int(rx)
            e[1] += int(tx)
    return out


async def device_intervals_window(session: AsyncSession, start: datetime, end: datetime) -> dict[str, list]:
    """{device_key: [rx, tx, device_id, ip]} from the BandwidthD intervals themselves (exact for short windows)."""
    from .models import DeviceInterval

    out: dict[str, list] = {}
    for dev, ip, rx, tx in (await session.execute(select(
            DeviceInterval.device_id, DeviceInterval.ip, func.sum(DeviceInterval.received_bytes), func.sum(DeviceInterval.sent_bytes))
            .where(DeviceInterval.interval_ts > start, DeviceInterval.interval_ts <= end)
            .group_by(DeviceInterval.device_id, DeviceInterval.ip))).all():
        key = f"d:{dev}" if dev is not None else f"ip:{ip}"
        e = out.setdefault(key, [0, 0, dev, None if dev is not None else ip])
        e[0] += int(rx or 0)
        e[1] += int(tx or 0)
    return out


async def device_window(session: AsyncSession, start: datetime, end: datetime, open_end: bool = False) -> dict[str, list]:
    out: dict[str, list] = {}
    h0 = start.replace(minute=0, second=0, microsecond=0)
    for key, dev, ip, hour, rx, tx in (await session.execute(
            select(DeviceHourly.device_key, DeviceHourly.device_id, DeviceHourly.ip, DeviceHourly.hour,
                   DeviceHourly.rx_bytes, DeviceHourly.tx_bytes).where(DeviceHourly.hour >= h0, DeviceHourly.hour < end))).all():
        frac = _overlap(hour, start, end + timedelta(hours=1) if open_end else end)
        e = out.setdefault(key, [0, 0, dev, ip])
        e[0] += int(rx * frac)
        e[1] += int(tx * frac)
    return out


DEFAULT_GROUPS = ("Personal", "Computers", "Gaming", "Media", "IoT", "Security", "Infrastructure", "Guests")
UNGROUPED = "Ungrouped"  # shown for devices without a group; never stored


def group_names(custom) -> list[str]:
    """The default groups, then any custom names in use."""
    extra = sorted({g for g in custom if g and g not in DEFAULT_GROUPS and g != UNGROUPED}, key=str.lower)
    return [*DEFAULT_GROUPS, *extra]


def display_name(d: NetDevice) -> str:
    return d.name or d.router_name or d.hostname or (f"Device {d.mac[-8:]}" if d.mac else "Unknown device")


def canonical(devs: dict[int, NetDevice]) -> dict[int, int]:
    out = {}
    for i, d in devs.items():
        cur, seen = d, set()
        while cur.merged_into_id and cur.merged_into_id in devs and cur.id not in seen:
            seen.add(cur.id)
            cur = devs[cur.merged_into_id]
        out[i] = cur.id
    return out


def _latest(*ts):
    return max((t for t in ts if t is not None), default=None)


def presence_of(members: list[NetDevice], now: datetime, src) -> dict:
    """Presence of a device and the MACs merged into it: the best evidence of any of them."""
    from . import presence

    order = {k: i for i, k in enumerate(presence.STATES)}
    best = min((presence.state(m, now, src) for m in members), key=lambda x: order[x[0]])
    return {"status": best[0], "status_label": presence.LABELS[best[0]], "status_reason": best[1],
            "last_activity_at": _latest(*(m.last_activity_at for m in members)),
            "last_identity_at": _latest(*(m.last_identity_at for m in members)),
            "router_seen_at": _latest(*(m.router_seen_at for m in members)),
            "router_online": any(m.router_online for m in members) if src.router_fresh(now) else None}


def online_state(d: NetDevice, now: datetime, devices_ok: bool) -> str:
    """Kept for callers outside the device list: presence without the router's client list."""
    from . import presence

    return presence.state(d, now, presence.Sources(None, devices_ok))[0]


async def device_rows(session: AsyncSession, totals: dict[str, list], now: datetime, *, include_hidden: bool,
                      devices_ok: bool, owners: dict, src=None) -> list[dict]:
    from . import presence, vendor

    src = src or presence.Sources(None, devices_ok)
    devs = {d.id: d for d in (await session.execute(select(NetDevice))).scalars()}
    canon = canonical(devs)
    agg: dict[str, dict] = {}
    for key, (rx, tx, dev_id, ip) in totals.items():
        if dev_id is not None and dev_id in devs:
            cid = canon[dev_id]
            k = f"d:{cid}"
        else:
            k = key
        e = agg.setdefault(k, {"rx": 0, "tx": 0, "ip": ip})
        e["rx"] += rx
        e["tx"] += tx
    for d in devs.values():  # devices with no traffic in the period still show (offline history)
        if canon[d.id] == d.id:
            agg.setdefault(f"d:{d.id}", {"rx": 0, "tx": 0, "ip": d.last_ip})
    tracked = sum(e["rx"] + e["tx"] for e in agg.values()) or 0
    merged_macs: dict[int, list[str]] = defaultdict(list)
    members: dict[int, list[NetDevice]] = defaultdict(list)
    for d in devs.values():
        members[canon[d.id]].append(d)
        if d.mac:
            merged_macs[canon[d.id]].append(d.mac)
    rows = []
    for k, e in agg.items():
        total = e["rx"] + e["tx"]
        if k.startswith("d:"):
            d = devs[int(k[2:])]
            if d.hidden and not include_hidden:
                continue
            rows.append({"key": k, "id": d.id, "name": display_name(d), "custom_name": d.name, "hostname": d.hostname,
                         "router_name": d.router_name, "icon": d.icon, "category": d.category,
                         "owner_id": str(d.owner_id) if d.owner_id else None, "owner": owners.get(d.owner_id),
                         "group": d.group_name, "hidden": d.hidden, "mac": d.mac, "macs": sorted(merged_macs.get(d.id, [])),
                         "ip": d.last_ip, "last_seen": d.last_seen, **presence_of(members[d.id], now, src),
                         "vendor": vendor.vendor(d.mac), "randomized_mac": vendor.randomized(d.mac), "notes": d.notes or "",
                         "download_bytes": e["rx"], "upload_bytes": e["tx"], "total_bytes": total,
                         "pct": round(100 * total / tracked, 1) if tracked else 0.0, "unattributed": False})
        else:
            rows.append({"key": k, "id": None, "name": f"Unknown device ({e['ip']})", "custom_name": None, "hostname": None,
                         "router_name": None, "icon": None, "category": None, "owner_id": None, "owner": None, "group": None,
                         "hidden": False, "mac": None, "macs": [], "ip": e["ip"], "status": "unknown",
                         "status_label": "Unknown", "status_reason": "no MAC address known for this IP", "last_seen": None,
                         "last_activity_at": None, "last_identity_at": None, "router_seen_at": None, "router_online": None,
                         "vendor": None, "randomized_mac": False, "notes": "",
                         "download_bytes": e["rx"], "upload_bytes": e["tx"], "total_bytes": total,
                         "pct": round(100 * total / tracked, 1) if tracked else 0.0, "unattributed": True})
    rows.sort(key=lambda r: (-r["total_bytes"], r["name"].lower()))
    return rows


async def device_history(session: AsyncSession, device_id: int, first: date, last: date, z: ZoneInfo) -> dict:
    devs = {d.id: d for d in (await session.execute(select(NetDevice))).scalars()}
    canon = canonical(devs)
    ids = [i for i, c in canon.items() if c == device_id]
    keys = [f"d:{i}" for i in ids]
    by_day: dict[date, list[int]] = defaultdict(lambda: [0, 0])
    hourly_from, daily_to = await split_days(session, DeviceHourly, DeviceDaily, first, last, z)
    if hourly_from is not None:
        start, _ = day_bounds(hourly_from, z)
        _, end = day_bounds(last, z)
        for hour, rx, tx in (await session.execute(select(DeviceHourly.hour, DeviceHourly.rx_bytes, DeviceHourly.tx_bytes)
                                                   .where(DeviceHourly.device_key.in_(keys), DeviceHourly.hour >= start,
                                                          DeviceHourly.hour < end))).all():
            d = local_day(hour, z)
            by_day[d][0] += rx
            by_day[d][1] += tx
    if daily_to is not None:
        for day, rx, tx in (await session.execute(select(DeviceDaily.day, DeviceDaily.rx_bytes, DeviceDaily.tx_bytes).where(
                DeviceDaily.device_key.in_(keys), DeviceDaily.day >= first, DeviceDaily.day <= daily_to))).all():
            by_day[day][0] += rx
            by_day[day][1] += tx
    days = []
    d = first
    while d <= last:
        rx, tx = by_day.get(d, [0, 0])
        days.append({"date": d.isoformat(), "download_bytes": rx, "upload_bytes": tx, "total_bytes": rx + tx})
        d += timedelta(days=1)
    ips = (await session.execute(select(IpHistory).where(IpHistory.device_id.in_(ids)).order_by(IpHistory.first_seen.desc())
                                 .limit(100))).scalars().all()
    total = sum(x["total_bytes"] for x in days)
    active = [x for x in days if x["total_bytes"]]
    # Average only over days the device existed, so a phone first seen yesterday isn't diluted over 30 days.
    seen = min((devs[i].first_seen for i in ids if devs[i].first_seen), default=None)
    since = max(first, local_day(seen, z)) if seen else first
    counted = [x for x in days if x["date"] >= since.isoformat()] or days
    return {"days": days, "total_bytes": total, "download_bytes": sum(x["download_bytes"] for x in days),
            "upload_bytes": sum(x["upload_bytes"] for x in days),
            "daily_avg_bytes": round(sum(x["total_bytes"] for x in counted) / len(counted)) if counted else 0,
            "active_day_avg_bytes": round(total / len(active)) if active else 0,
            "ip_history": [{"ip": r.ip, "mac": r.mac, "first_seen": r.first_seen, "last_seen": r.last_seen, "source": r.source}
                           for r in ips],
            "merged": [{"id": i, "mac": devs[i].mac, "name": display_name(devs[i])} for i in ids if i != device_id]}


async def wan_live(session: AsyncSession, s: NetworkSettings, now: datetime, wan_seconds: float = 30) -> dict:
    ifaces = interfaces(s)
    rows = {r.interface: r for r in (await session.execute(select(WanState).where(
        WanState.interface.in_([*ifaces.values(), *(i for i, _ in info_interfaces(s))])))).scalars()}
    out = {}
    for prov, iface in ifaces.items():
        r = rows.get(iface)
        fresh = r is not None and (now - r.sample_ts).total_seconds() <= max(120, 4 * wan_seconds)
        out[prov] = {"interface": iface, "state": r.state if r else None, "seen": r is not None,
                     "down_mbps": round((r.rx_bps or 0) / 1e6, 2) if fresh else None,
                     "up_mbps": round((r.tx_bps or 0) / 1e6, 2) if fresh else None,
                     "rx_errors": r.rx_errors if r else None, "tx_errors": r.tx_errors if r else None,
                     "sample_at": r.sample_ts if r else None}
    return out


def utcnow() -> datetime:
    return datetime.now(UTC)
