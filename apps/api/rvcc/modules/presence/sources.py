"""Collecting what RVCC already knows about the phones. Nothing here asks the router, the controller or a phone anything:
it reads what the network, UniFi and Home Assistant modules stored during their normal work."""

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.modules.control_center import telemetry
from rvcc.modules.homeassistant import connection_info
from rvcc.modules.homeassistant.models import HAEntity
from rvcc.modules.network.tracking import presence as net
from rvcc.modules.network.tracking.models import CollectorStatus, NetDevice

from .detect import Sighting

# Names half the campground's phones have. They never identify one.
_GENERIC = re.compile(r"^(i-?phone|i-?pad|android|phone|mobile|galaxy|pixel|unknown|localhost|\*)?[-_ ]?\d{0,2}$|^android[-_][0-9a-f]+$", re.I)
_PHONE = re.compile(r"iphone|phone|pixel|galaxy|android|oneplus|motorola|\bsm-", re.I)
_GPS = ("gps",)


def is_private(mac: str) -> bool:
    """A made-up address (iPhone: Private Wi-Fi Address), which can change."""
    return bool(int(mac[:2], 16) & 2)


def telling(name: str | None) -> str | None:
    """A name that can recognise one phone, or None."""
    n = (name or "").strip().lower()
    return None if not n or _GENERIC.match(n) or re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", n) else n


@dataclass
class Network:
    unifi_at: datetime | None = None  # set only while the controller reports and an access point is online
    router_at: datetime | None = None
    ha: bool = False
    wifi: dict[str, dict] = field(default_factory=dict)  # mac -> UniFi client
    devices: dict[str, NetDevice] = field(default_factory=dict)  # mac -> what the network module knows
    owner: dict[str, str] = field(default_factory=dict)  # mac -> the mac it was merged into
    trackers: dict[str, HAEntity] = field(default_factory=dict)

    def working(self) -> dict[str, bool]:
        return {"unifi": self.unifi_at is not None, "router": self.router_at is not None}

    def names(self, mac: str) -> list[str]:
        d, c = self.devices.get(mac), self.wifi.get(mac)
        return [n for n in (d.hostname if d else None, d.router_name if d else None, c.get("name") if c else None) if n]

    def sightings(self, mac: str, now: datetime) -> list[Sighting]:
        out = []
        if self.unifi_at is not None and mac in self.wifi:
            out.append(Sighting("unifi", self.unifi_at, link="unifi"))
        d = self.devices.get(mac)
        if d is None:
            return out
        if self.router_at is not None and d.router_online:
            radio = net.connection.get(mac, "")
            own = bool(radio) and not re.search(r"cable|lan|wired|eth", radio, re.I)
            out.append(Sighting("router", self.router_at, link="router" if own else None, weak=not own))
        nb = net.neighbor(d)
        if nb is not None and nb[0] == "REACHABLE" and now - nb[1] < net.NEIGHBOR_FRESH:
            out.append(Sighting("neighbor", nb[1]))
        if d.last_activity_at is not None and d.last_activity_at <= now:
            out.append(Sighting("traffic", d.last_activity_at, current=False))
        return out

    def tracker(self, entity_id: str | None, now: datetime) -> list[Sighting]:
        e = self.trackers.get(entity_id or "")
        return [Sighting("ha", now)] if self.ha and e is not None and e.present and e.state == "home" else []

    def everything(self, macs: list[str], entity_id: str | None, now: datetime) -> list[Sighting]:
        family = set(macs) | {m for m, into in self.owner.items() if into in macs}
        return [x for m in family for x in self.sightings(m, now)] + self.tracker(entity_id, now)

    def connected(self, mac: str, now: datetime) -> bool:
        return any(x.current for x in self.sightings(mac, now))


async def read(session: AsyncSession, registry, now: datetime) -> Network:
    n = Network()
    if registry.is_enabled("unifi"):
        row = (await telemetry.latest(session, ["unifi.status"])).get("unifi.status")
        v = telemetry.view("unifi.status", row, now)
        if row is not None and v.status in ("live", "demo") and isinstance(v.value, dict) and v.value.get("aps_online"):
            n.unifi_at = min(row.observed_at, now)
            n.wifi = {c["mac"]: c for c in (row.raw or {}).get("clients") or [] if c.get("mac") and not c.get("wired")}
    if registry.is_enabled("network"):
        every = timedelta(seconds=max(net.ROUTER_FRESH.total_seconds(), 4 * int(registry.settings_for("network").get("poll_seconds") or 15)))
        at = (await session.execute(select(CollectorStatus.last_success_at).where(CollectorStatus.source == "router")
                                    .order_by(CollectorStatus.last_success_at.desc().nulls_last()).limit(1))).scalar()
        if at is not None and now - at <= every:
            n.router_at = min(at, now)
        rows = (await session.execute(select(NetDevice).where(NetDevice.mac.is_not(None), or_(
            NetDevice.router_online.is_(True), NetDevice.last_seen > now - timedelta(days=60))))).scalars().all()
        n.devices = {d.mac: d for d in rows}
        ids = {d.id: d.mac for d in rows}
        n.owner = {d.mac: ids[d.merged_into_id] for d in rows if d.merged_into_id in ids}
    if registry.is_enabled("homeassistant"):
        n.ha = (await connection_info(session, registry))["state"] == "connected"
        n.trackers = {e.entity_id: e for e in (await session.execute(select(HAEntity).where(
            HAEntity.domain == "device_tracker", HAEntity.present.is_(True)))).scalars()}
    return n


def new_addresses(n: Network, devices: list, now: datetime) -> dict:
    """Phones that came back with an address nobody knows: {device id: mac}. Only by a name that is really theirs."""
    known = {m for d in devices for m in d.macs} | {m for m, into in n.owner.items() for d in devices if into in d.macs}
    by_name: dict[str, set] = {}
    for d in devices:
        for name in {telling(d.hostname), *(telling(x) for m in d.macs for x in n.names(m))} - {None}:
            by_name.setdefault(name, set()).add(d.id)
    out: dict = {}
    for mac in {*n.wifi, *n.devices} - known:
        if not is_private(mac) or not n.connected(mac, now):
            continue
        hits = set().union(*(by_name.get(telling(x), set()) for x in n.names(mac)), set())
        if len(hits) == 1:
            out[next(iter(hits))] = mac
    return out


def candidates(n: Network, taken: set[str], now: datetime) -> dict:
    """What an admin can choose from: likely phones first, connected ones first."""
    items = []
    for mac in {*n.wifi, *n.devices} - taken - set(n.owner):
        d, names = n.devices.get(mac), n.names(mac)
        if d is not None and d.hidden:
            continue
        name = (d.name if d else None) or next((x for x in names if x != mac), None)
        seen = max((x.at for x in n.sightings(mac, now)), default=d.last_seen if d else None)
        items.append({"mac": mac, "name": name, "private": is_private(mac), "connected": n.connected(mac, now), "last_seen": seen,
                      "likely": bool(_PHONE.search(" ".join([name or "", *names, (d.category or "") if d else ""])))})
    items.sort(key=lambda x: (not x["likely"], not x["connected"], (x["name"] or "~").lower(), x["mac"]))
    return {"devices": items, "trackers": [
        {"entity_id": e.entity_id, "name": e.friendly_name or e.entity_id, "state": e.state,
         "gps": (e.attributes or {}).get("source_type") in _GPS} for e in sorted(n.trackers.values(), key=lambda e: e.entity_id)]}
