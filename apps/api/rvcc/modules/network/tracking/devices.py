"""Per-device traffic from BandwidthD intervals, and device identity from DHCP leases and neighbors.

Traffic records are NOT counters: each one is the traffic of one IP in one reporting interval. They
can be read more than once (overlapping imports, late rows, catch-up), so each interval is stored once (unique on router + IP +
interval time) and anything seen again is skipped. Hourly and daily totals are rebuilt from the stored
intervals (never incremented), so importing the same records any number of times changes nothing.

Identity: a device is a MAC address. Which MAC held which IP, and when (first/last seen, from the
archive's identities table), is kept in net_ip_history.
An interval is credited to the device that held the IP at that time. Traffic from before a device was
first seen on an IP is credited to it only within a short backfill window, and only if no other device
held that IP before; anything else stays "unattributed" under its IP address rather than being given
to whichever device has the address now.

Intervals older than the detail retention (minus a day) are refused, so a re-sent old record can never
rebuild an hour whose detail has already been pruned.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import DeviceInterval, IpHistory, NetDevice
from .parse import Identity, Interval
from .zones import Timeline, as_zone, day_bounds, day_label, local_day


ACTIVE_MIN_BYTES = 1000  # an interval with less than this (broadcasts, ARP) is not activity


@dataclass
class DeviceOptions:
    tz: "str | Timeline" = "UTC"
    backfill: timedelta = timedelta(minutes=60)
    grace: timedelta = timedelta(minutes=15)  # an IP still belongs to its last MAC this long after last seen
    detail_days: int = 30
    period_s: float = 201.0  # BandwidthD interval


@dataclass
class DeviceResult:
    imported: int = 0
    duplicates: int = 0
    stale: int = 0
    unattributed: int = 0
    missing_intervals: int = 0
    history_gap_s: float = 0.0
    latest_interval: datetime | None = None
    hours: set[datetime] = field(default_factory=set)
    devices_seen: int = 0


def attribute(rows: list[IpHistory], ts: datetime, opt: DeviceOptions) -> int | None:
    """The device that held this IP at `ts`, or None when that is not known for sure."""
    covering = [r for r in rows if r.first_seen <= ts <= r.last_seen + opt.grace]
    if covering:
        return max(covering, key=lambda r: r.first_seen).device_id
    later = sorted((r for r in rows if r.first_seen > ts), key=lambda r: r.first_seen)
    if later and later[0].first_seen - ts <= opt.backfill:
        nxt = later[0]
        before = [r for r in rows if r.first_seen < nxt.first_seen]
        if all(r.device_id == nxt.device_id for r in before):  # nobody else held the IP before it
            return nxt.device_id
    return None


async def _device_for(session: AsyncSession, mac: str, at: datetime, cache: dict[str, NetDevice]) -> NetDevice:
    if mac in cache:
        return cache[mac]
    dev = (await session.execute(select(NetDevice).where(NetDevice.mac == mac))).scalar_one_or_none()
    if dev is None:
        dev = NetDevice(mac=mac, first_seen=at, last_seen=at, hidden=False, notes="")
        session.add(dev)
        await session.flush()
    cache[mac] = dev
    return dev


async def apply_identities(session: AsyncSession, router_id: str, rows: list[Identity], opt: DeviceOptions
                           ) -> tuple[set[datetime], int]:
    """Devices and the IP history from the archive's identities (DHCP leases, neighbor entries, ...).

    Each (IP, MAC) pair keeps the earliest first_seen and latest last_seen reported for it, so the same
    rows can be applied any number of times. Returns hours whose totals changed because unattributed
    traffic could now be credited, and the number of devices touched."""
    cache: dict[str, NetDevice] = {}
    hours: set[datetime] = set()
    for idn in sorted(rows, key=lambda i: (i.last_seen, i.ip)):
        dev = await _device_for(session, idn.mac, idn.first_seen, cache)
        if idn.first_seen < dev.first_seen:
            dev.first_seen = idn.first_seen
        if idn.last_seen >= dev.last_seen:
            dev.last_seen, dev.last_ip = idn.last_seen, idn.ip
            if idn.name and idn.source != "neighbor":
                dev.hostname = idn.name
        elif dev.last_ip is None:
            dev.last_ip = idn.ip
        if idn.name and not dev.hostname:
            dev.hostname = idn.name
        # An identity sighting (DHCP lease, neighbor cache) is polled every minute whether or not the device
        # is there: it is recorded, but never taken as proof that the device is online (see presence.py).
        if dev.last_identity_at is None or idn.last_seen > dev.last_identity_at:
            dev.last_identity_at = idn.last_seen
        h = (await session.execute(select(IpHistory).where(
            IpHistory.router_id == router_id, IpHistory.ip == idn.ip, IpHistory.mac == idn.mac))).scalar_one_or_none()
        if h is None:
            session.add(IpHistory(router_id=router_id, ip=idn.ip, mac=idn.mac, device_id=dev.id, first_seen=idn.first_seen,
                                  last_seen=idn.last_seen, source=idn.source))
            await session.flush()
            hours |= await _reattribute(session, router_id, idn.ip, idn.first_seen, opt)
            continue
        earlier = idn.first_seen < h.first_seen
        h.first_seen, h.last_seen = min(h.first_seen, idn.first_seen), max(h.last_seen, idn.last_seen)
        if earlier:  # learned that this MAC held the IP earlier than we thought
            await session.flush()
            hours |= await _reattribute(session, router_id, idn.ip, h.first_seen, opt)
    await session.flush()
    return hours, len(cache)


async def _reattribute(session: AsyncSession, router_id: str, ip: str, first_seen: datetime, opt: DeviceOptions) -> set[datetime]:
    """Unattributed intervals of an IP that can now be credited (a device appeared on it)."""
    rows = (await session.execute(select(IpHistory).where(IpHistory.router_id == router_id, IpHistory.ip == ip))).scalars().all()
    orphans = (await session.execute(select(DeviceInterval).where(
        DeviceInterval.router_id == router_id, DeviceInterval.ip == ip, DeviceInterval.device_id.is_(None),
        DeviceInterval.interval_ts >= first_seen - opt.backfill))).scalars().all()
    hours = set()
    active: dict[int, datetime] = {}
    for iv in orphans:
        dev = attribute(list(rows), iv.interval_ts, opt)
        if dev is not None:
            iv.device_id = dev
            hours.add(_hour(iv.interval_ts))
            if iv.sent_bytes + iv.received_bytes >= ACTIVE_MIN_BYTES:
                active[dev] = max(active.get(dev, iv.interval_ts), iv.interval_ts)
    await mark_active(session, active)
    return hours


async def mark_active(session: AsyncSession, active: dict[int, datetime]) -> None:
    """Newest interval with real traffic per device (last network activity)."""
    for dev_id, t in active.items():
        dev = await session.get(NetDevice, dev_id)
        if dev is not None and (dev.last_activity_at is None or t > dev.last_activity_at):
            dev.last_activity_at = t


def _hour(ts: datetime) -> datetime:
    return ts.replace(minute=0, second=0, microsecond=0)


async def ingest(session: AsyncSession, router_id: str, intervals: list[Interval], now: datetime, opt: DeviceOptions,
                 previous_latest: datetime | None = None, extra_hours: set[datetime] | None = None,
                 commit: bool = True) -> DeviceResult:
    """Store BandwidthD intervals (each once) and rebuild the hours they touch, in one transaction."""
    res = DeviceResult()
    hours: set[datetime] = set(extra_hours or ())
    cutoff = now - timedelta(days=opt.detail_days) + timedelta(days=1)
    ips = sorted({iv.ip for iv in intervals})
    history: dict[str, list[IpHistory]] = defaultdict(list)
    if ips:
        for r in (await session.execute(select(IpHistory).where(IpHistory.router_id == router_id,
                                                                IpHistory.ip.in_(ips)))).scalars():
            history[r.ip].append(r)
    new_ts: set[datetime] = set()
    active: dict[int, datetime] = {}
    rows: dict[tuple[str, datetime], dict] = {}
    for iv in intervals:
        if iv.ts < cutoff or iv.ts > now + timedelta(minutes=10):  # too old to rebuild safely / from the future
            res.stale += 1
            continue
        if (iv.ip, iv.ts) in rows:  # the same interval twice in one batch
            res.duplicates += 1
            continue
        rows[(iv.ip, iv.ts)] = dict(router_id=router_id, ip=iv.ip, interval_ts=iv.ts, sent_bytes=iv.sent,
                                    received_bytes=iv.received, device_id=attribute(history.get(iv.ip, []), iv.ts, opt))
    values = list(rows.values())
    for i in range(0, len(values), 1000):
        chunk = values[i:i + 1000]
        inserted = (await session.execute(insert(DeviceInterval).values(chunk).on_conflict_do_nothing(
            constraint="uq_net_device_intervals_interval").returning(DeviceInterval.ip, DeviceInterval.interval_ts,
                                                                     DeviceInterval.device_id, DeviceInterval.sent_bytes,
                                                                     DeviceInterval.received_bytes))).all()
        res.duplicates += len(chunk) - len(inserted)  # already stored: skipped by the unique constraint
        for ip, t, dev, sent, received in inserted:
            if dev is not None and sent + received >= ACTIVE_MIN_BYTES:
                active[dev] = max(active.get(dev, t), t)
            res.imported += 1
            res.unattributed += dev is None
            hours.add(_hour(t))
            new_ts.add(t)
            res.latest_interval = max(res.latest_interval or t, t)
    # Gaps in the interval timeline since the last import (BandwidthD writes one interval per period).
    timeline = sorted(t for t in new_ts if previous_latest is None or t > previous_latest)
    if previous_latest is not None and timeline:
        timeline = [previous_latest, *timeline]
        if (timeline[1] - previous_latest).total_seconds() > 1.5 * opt.period_s:
            res.history_gap_s = (timeline[1] - previous_latest).total_seconds()
    for a, b in zip(timeline, timeline[1:]):
        gap = (b - a).total_seconds()
        if gap > 1.5 * opt.period_s:
            res.missing_intervals += max(0, round(gap / opt.period_s) - 1)
    await mark_active(session, active)
    await session.flush()
    await rebuild_hours(session, router_id, hours, opt.tz)
    res.hours = hours
    if commit:
        await session.commit()
    return res


async def rebuild_hours(session: AsyncSession, router_id: str, hours: set[datetime], tz: "str | Timeline") -> None:
    if not hours:
        return
    hl = sorted(hours)
    await session.execute(text("DELETE FROM net_device_hourly WHERE router_id = :r AND hour = ANY(:h)"),
                          {"r": router_id, "h": hl})
    await session.execute(text(
        "INSERT INTO net_device_hourly (router_id, hour, device_key, device_id, ip, rx_bytes, tx_bytes, intervals) "
        "SELECT router_id, date_trunc('hour', interval_ts, 'UTC') AS h, "
        "  CASE WHEN device_id IS NULL THEN 'ip:' || ip ELSE 'd:' || device_id END AS k, "
        "  device_id, CASE WHEN device_id IS NULL THEN ip END, "
        "  SUM(received_bytes), SUM(sent_bytes), COUNT(*) "
        "FROM net_device_intervals WHERE router_id = :r AND date_trunc('hour', interval_ts, 'UTC') = ANY(:h) "
        "GROUP BY router_id, h, k, device_id, CASE WHEN device_id IS NULL THEN ip END"),
        {"r": router_id, "h": hl})
    z = as_zone(tz)
    for d in sorted({local_day(h, z) for h in hl}):
        await rebuild_daily(session, router_id, d, tz)


async def rebuild_daily(session: AsyncSession, router_id: str, day: date, tz: "str | Timeline") -> None:
    start, end = day_bounds(day, as_zone(tz))
    await session.execute(text("DELETE FROM net_device_daily WHERE router_id = :r AND day = :d"), {"r": router_id, "d": day})
    await session.execute(text(
        "INSERT INTO net_device_daily (router_id, day, device_key, device_id, ip, rx_bytes, tx_bytes, tz) "
        "SELECT router_id, :d, device_key, MAX(device_id), MAX(ip), SUM(rx_bytes), SUM(tx_bytes), :tz "
        "FROM net_device_hourly WHERE router_id = :r AND hour >= :s AND hour < :e GROUP BY router_id, device_key"),
        {"r": router_id, "d": day, "tz": day_label(day, tz), "s": start, "e": end})


async def reconcile_glinet(session: AsyncSession, clients: list[dict], now: datetime) -> int:
    """Names and online flags from the GL.iNet admin API (clients.get_list), when the network module
    reads the router with a password. Only updates devices the collector already knows or adds by MAC."""
    from .parse import clean_hostname, clean_ip, clean_mac

    n = 0
    for c in clients:
        if not isinstance(c, dict):
            continue
        mac = clean_mac(str(c.get("mac", "")))
        if not mac:
            continue
        dev = (await session.execute(select(NetDevice).where(NetDevice.mac == mac))).scalar_one_or_none()
        if dev is None:
            dev = NetDevice(mac=mac, first_seen=now, last_seen=now, hidden=False, notes="")
            session.add(dev)
        alias = clean_hostname(str(c.get("alias") or c.get("name") or ""))
        if alias:
            dev.router_name = alias
        ip = clean_ip(str(c.get("ip", "")))
        if ip:
            dev.last_ip = dev.last_ip or ip
        if c.get("online") in (True, 1, "1", "true"):
            dev.online_at, dev.online_source = now, "glinet"
            dev.last_seen = now
        n += 1
    await session.flush()
    return n


async def merge(session: AsyncSession, source_id: int, target_id: int) -> None:
    """Show `source` (an old MAC of the same device) as part of `target`. Reversible: traffic rows keep
    their own device ids; reports add merged devices to the one they were merged into."""
    await session.execute(update(NetDevice).where(NetDevice.merged_into_id == source_id).values(merged_into_id=target_id))
    await session.execute(update(NetDevice).where(NetDevice.id == source_id).values(merged_into_id=target_id))
