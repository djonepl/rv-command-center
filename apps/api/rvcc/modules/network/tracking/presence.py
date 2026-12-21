"""Is a device on the network right now? Online / Recently active / Offline / Unknown.

What counts as evidence:
  router      the GL.iNet client list (clients.get_list, read by the network module every poll): the
              router's own view of who is connected, with live rates. Reliable when the poll is fresh.
  traffic     a BandwidthD interval with real traffic (>= devices.ACTIVE_MIN_BYTES) credited to the device.
What does not: identity sightings (DHCP leases, neighbor caches). The archive polls those every minute
whether or not the device is there, so a lease "seen 30 s ago" proves nothing. They are shown
separately as "last identity observation".

  online    the router lists it online in a fresh poll, or it moved traffic in the last two
            BandwidthD intervals (about 7 minutes)
  recent    it was online or active in the last 30 minutes
  offline   no evidence for 30 minutes while at least one source is working
  unknown   no working source (router not read, device import stale) and no recent evidence
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import CollectorStatus, NetDevice
from .parse import clean_hostname, clean_ip, clean_mac

RECENT = timedelta(minutes=30)
ROUTER_FRESH = timedelta(seconds=120)
STATES = ("online", "recent", "offline", "unknown")
LABELS = {"online": "Online", "recent": "Recently active", "offline": "Offline", "unknown": "Unknown"}


@dataclass
class Sources:
    router_at: datetime | None  # last successful read of the router's client list
    devices_ok: bool  # the device import is working
    period_s: float = 201.0

    def router_fresh(self, now: datetime) -> bool:
        return self.router_at is not None and now - self.router_at <= ROUTER_FRESH


def state(d: NetDevice, now: datetime, src: Sources) -> tuple[str, str]:
    """(state, why) for one device."""
    online_window = timedelta(seconds=max(2 * src.period_s, 300))
    act = d.last_activity_at
    if src.router_fresh(now) and d.router_online:
        return "online", "connected (router)"
    if act is not None and now - act <= online_window:
        return "online", "traffic in the last few minutes"
    seen = max((t for t in (act, d.router_seen_at) if t is not None), default=None)
    if seen is not None and now - seen <= RECENT:
        return "recent", "active in the last 30 minutes"
    if src.router_fresh(now) or src.devices_ok:
        return "offline", "not connected" if src.router_fresh(now) else "no traffic for 30 minutes"
    return "unknown", "no presence source is working"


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
            dev.router_seen_at = dev.online_at = now
            dev.online_source = "router"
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
