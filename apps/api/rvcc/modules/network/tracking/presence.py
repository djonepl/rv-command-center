"""Is a device on the network right now? Online / Recently active / Offline / Unknown.

What counts as evidence:
  neighbor    the collector's neighbor_presence table (the router's ARP/neighbor states, refreshed every
              60 s): a MAC-matched REACHABLE entry observed less than 150 s ago means connected now.
  router      the GL.iNet client list (clients.get_list, read by the network module every poll), when fresh.
  traffic     a BandwidthD interval with nonzero traffic credited to the device.
What does not: identity sightings (DHCP leases, identity polling). The archive records those every minute
whether or not the device is there, so they are shown separately as "last identity observation".

  online    REACHABLE in the neighbor table (< 150 s), or listed online in a fresh router poll
  recent    no live reachability, but nonzero traffic in the last 7 minutes
  offline   reliable disconnection evidence only: a fresh FAILED neighbor entry for this device
  unknown   anything else (STALE, DELAY, PROBE, old observations, no source). STALE alone is not offline.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import CollectorStatus, NetDevice
from .parse import clean_hostname, clean_ip, clean_mac

NEIGHBOR_FRESH = timedelta(seconds=150)
RECENT_TRAFFIC = timedelta(minutes=7)
IDENTITY_CURRENT = timedelta(minutes=10)  # how current an IP's owner must be to credit it a MAC-less FAILED entry
ROUTER_FRESH = timedelta(seconds=120)
NB = "nb:"  # online_source prefix for neighbor observations; online_at holds the observation time
# How the router's last list said each device is connected ("2.4G", "5G", "cable", ...). Only kept in memory, for Household presence.
connection: dict[str, str] = {}
STATES = ("online", "recent", "offline", "unknown")
LABELS = {"online": "Online", "recent": "Recently active", "offline": "Offline", "unknown": "Unknown"}


@dataclass
class Sources:
    router_at: datetime | None  # last successful read of the router's client list
    devices_ok: bool  # the device import is working
    period_s: float = 201.0

    def router_fresh(self, now: datetime) -> bool:
        return self.router_at is not None and now - self.router_at <= ROUTER_FRESH


def neighbor(d: NetDevice) -> tuple[str, datetime] | None:
    """The device's latest neighbor observation: (STATE, observed_at)."""
    if d.online_at is None or not (d.online_source or "").startswith(NB):
        return None
    return d.online_source[len(NB):], d.online_at


def state(d: NetDevice, now: datetime, src: Sources) -> tuple[str, str]:
    """(state, why) for one device."""
    nb = neighbor(d)
    fresh = nb is not None and now - nb[1] < NEIGHBOR_FRESH
    if fresh and nb[0] == "REACHABLE":
        return "online", "reachable (router neighbor table)"
    if src.router_fresh(now) and d.router_online:
        return "online", "connected (router client list)"
    act = d.last_activity_at
    if act is not None and now - act <= RECENT_TRAFFIC:
        return "recent", "traffic in the last 7 minutes"
    if fresh and nb[0] == "FAILED":
        return "offline", "not answering (neighbor lookup failed)"
    if fresh:
        return "unknown", f"neighbor state {nb[0]}, no recent traffic"
    return "unknown", "no current evidence"


async def apply_neighbors(session: AsyncSession, rows: list[tuple] | None) -> dict | None:
    """Apply neighbor_presence rows (ip, mac, state, observed_at). None = the archive has no such table.

    Entries with a MAC are matched by MAC. A FAILED entry without a MAC is credited only when exactly one
    device currently holds that IP (its identity seen in the last 10 minutes); otherwise it is ignored.
    """
    if rows is None:
        return None
    devs = list((await session.execute(select(NetDevice).where(NetDevice.merged_into_id.is_(None)))).scalars())
    by_mac = {d.mac: d for d in devs if d.mac}
    best: dict[int, tuple[str, datetime]] = {}
    newest = None
    counts = {"rows": 0, "matched": 0, "reachable": 0, "unmatched_failed": 0}

    def better(a: tuple[str, datetime], b: tuple[str, datetime] | None) -> bool:
        if b is None:
            return True
        # A current REACHABLE wins over any other state for the same device (it may hold several IPs)
        ra, rb = a[0] == "REACHABLE", b[0] == "REACHABLE"
        return (ra, a[1]) > (rb, b[1])

    for ip, mac, st, observed in rows:
        counts["rows"] += 1
        try:
            at = datetime.fromtimestamp(int(observed), UTC)
        except (TypeError, ValueError, OverflowError, OSError):
            continue
        st = str(st or "").strip().upper()[:13]
        if not st:
            continue
        newest = max(newest or at, at)
        mac = clean_mac(str(mac or ""))
        dev = by_mac.get(mac) if mac else None
        if dev is None and not mac and st == "FAILED":
            ip = clean_ip(str(ip or ""))
            holders = [d for d in devs if ip and d.last_ip == ip and d.last_identity_at is not None
                       and at - d.last_identity_at <= IDENTITY_CURRENT]
            dev = holders[0] if len(holders) == 1 else None
            if dev is None:
                counts["unmatched_failed"] += 1
        if dev is None:
            continue
        counts["matched"] += 1
        counts["reachable"] += st == "REACHABLE"
        if better((st, at), best.get(dev.id)):
            best[dev.id] = (st, at)
    for d in devs:
        if d.id in best:
            st, at = best[d.id]
            if d.online_at is None or not (d.online_source or "").startswith(NB) or at >= d.online_at:
                d.online_source, d.online_at = NB + st, at
    await session.commit()
    return {**counts, "newest": int(newest.timestamp()) if newest else None}


def _items(clients) -> list[dict]:
    items = (clients or {}).get("clients") if isinstance(clients, dict) else clients
    return [c for c in items if isinstance(c, dict)] if isinstance(items, list) else []


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


async def update_from_router(session: AsyncSession, clients, now: datetime, router_id: str = "main") -> dict | None:
    """Apply the router's client list. Returns {"listed", "online"} or None when the list is missing."""
    items = _items(clients)
    if not items and not isinstance(clients, (dict, list)):
        return None
    online_macs: set[str] = set()
    connection.clear()
    for c in items:
        mac = clean_mac(str(c.get("mac", "")))
        if not mac:
            continue
        online = str(c.get("online", True)).lower() not in ("false", "0", "none")
        dev = (await session.execute(select(NetDevice).where(NetDevice.mac == mac))).scalar_one_or_none()
        if dev is None:
            if not online:
                continue
            dev = NetDevice(mac=mac, first_seen=now, last_seen=now, hidden=False, notes="")
            session.add(dev)
        alias = clean_hostname(str(c.get("alias") or c.get("name") or ""))
        if alias:
            dev.router_name = alias
        ip = clean_ip(str(c.get("ip", "")))
        if ip and online:
            dev.last_ip = ip
        dev.router_online = online
        if online:
            online_macs.add(mac)
            connection[mac] = str(c.get("iface") or "")[:20]
            dev.router_seen_at = now
            if _num(c.get("rx")) + _num(c.get("tx")) > 500:  # bytes per second right now
                dev.last_activity_at = now
    # Devices the router no longer lists are not connected
    await session.execute(update(NetDevice).where(NetDevice.router_online.is_(True),
                                                  NetDevice.mac.not_in(online_macs or {""})).values(router_online=False))
    await session.execute(insert(CollectorStatus).values(
        router_id=router_id, source="router", state="ok", consecutive_failures=0, runs=0, imported=0, duplicates=0,
        malformed=0, stale_skipped=0, missing_intervals=0, meta={}).on_conflict_do_nothing())
    st = (await session.execute(select(CollectorStatus).where(CollectorStatus.router_id == router_id,
                                                              CollectorStatus.source == "router"))).scalar_one()
    st.state, st.last_success_at, st.last_attempt_at, st.heartbeat_at = "ok", now, now, now
    st.runs += 1
    st.meta = {"listed": len(items), "online": len(online_macs)}
    await session.commit()
    return st.meta
