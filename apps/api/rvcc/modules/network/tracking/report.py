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
from .models import CollectorStatus, DataPlan, DeviceDaily, DeviceHourly, IpHistory, NetDevice, WanDaily, WanHourly, WanState
from .zones import cycle_start, day_bounds, day_label, local_day, next_cycle_start, zone

PROVIDERS = ("starlink", "cellular")
DEFAULT_NAMES = {"starlink": "Starlink", "cellular": "Cellular"}
PERIODS = ("today", "yesterday", "7d", "30d", "month", "prev_month", "cycle", "custom")
CATEGORIES = ["Phones", "Tablets", "Computers", "TVs / Streaming", "Gaming", "Smart Home", "Cameras",
              "Network Infrastructure", "Servers", "Other"]
ONLINE_SECONDS = 240  # neighbor entries arrive every ~60 s via the archive, imported every 30 s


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
            "overage_cost_per_gb": p.overage_cost_per_gb, "overage_note": p.overage_note, "daily_alert_gb": p.daily_alert_gb}


def plan_math(used: int, start: date, nxt: date, now: datetime, z: ZoneInfo, allowance_gb: float | None,
              unlimited: bool, overage_cost_per_gb: float | None = None) -> dict:
    """Used / remaining / projection for one billing cycle (decimal GB)."""
    start_dt, _ = day_bounds(start, z)
    end_dt, _ = day_bounds(nxt, z)
    total_days = (nxt - start).days
    elapsed_days = max((now - start_dt).total_seconds() / 86400, 1 / 24)
    left_days = max((end_dt - now).total_seconds() / 86400, 0.0)
    used_gb = used / 1e9
    avg = used_gb / max(elapsed_days, 1.0) if elapsed_days >= 1 else used_gb
    projected = used_gb + (used_gb / elapsed_days) * left_days
    out = {"cycle_start": start.isoformat(), "cycle_end": (nxt - timedelta(days=1)).isoformat(), "days_in_cycle": total_days,
           "days_remaining": round(left_days, 1), "used_gb": round(used_gb, 3), "daily_avg_gb": round(avg, 3),
           "projected_gb": round(projected, 2), "remaining_gb": None, "pct": None, "recommended_daily_gb": None,
           "projected_overage_gb": None, "projected_overage_cost": None}
    if allowance_gb and not unlimited:
        remaining = allowance_gb - used_gb
        out.update(remaining_gb=round(remaining, 3), pct=round(100 * used_gb / allowance_gb, 1),
                   recommended_daily_gb=round(max(remaining, 0) / max(left_days, 1 / 24), 3) if left_days > 0 else 0.0)
        over = max(0.0, projected - allowance_gb)
        out["projected_overage_gb"] = round(over, 2)
        if overage_cost_per_gb:
            out["projected_overage_cost"] = round(over * overage_cost_per_gb, 2)
    return out


async def plan_status(session: AsyncSession, s: NetworkSettings, now: datetime) -> list[dict]:
    from . import timeline

    z = await timeline.load(session, s)
    today = local_day(now, z)
    ifaces = interfaces(s)
    out = []
    for prov, p in (await plans(session, s)).items():
        start = cycle_start(today, p.cycle_day)
        nxt = next_cycle_start(start, p.cycle_day)
        days = await wan_by_day(session, [ifaces[prov]], start, today, z)
        rx = sum(v[ifaces[prov]][0] for v in days.values())
        tx = sum(v[ifaces[prov]][1] for v in days.values())
        out.append({**plan_dict(p), "interface": ifaces[prov], "down_bytes": rx, "up_bytes": tx,
                    **plan_math(rx + tx, start, nxt, now, z, p.allowance_gb, p.unlimited, p.overage_cost_per_gb)})
    return out


# ---- collector status ------------------------------------------------------------------------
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


def online_state(d: NetDevice, now: datetime, devices_ok: bool) -> str:
    if d.online_at and (now - d.online_at).total_seconds() <= ONLINE_SECONDS:
        return "online"
    return "offline" if devices_ok else "unknown"


async def device_rows(session: AsyncSession, totals: dict[str, list], now: datetime, *, include_hidden: bool,
                      devices_ok: bool, owners: dict) -> list[dict]:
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
    for d in devs.values():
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
                         "ip": d.last_ip, "status": online_state(d, now, devices_ok), "last_seen": d.last_seen,
                         "download_bytes": e["rx"], "upload_bytes": e["tx"], "total_bytes": total,
                         "pct": round(100 * total / tracked, 1) if tracked else 0.0, "unattributed": False})
        else:
            rows.append({"key": k, "id": None, "name": f"Unknown device ({e['ip']})", "custom_name": None, "hostname": None,
                         "router_name": None, "icon": None, "category": None, "owner_id": None, "owner": None, "group": None,
                         "hidden": False, "mac": None, "macs": [], "ip": e["ip"], "status": "unknown", "last_seen": None,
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
