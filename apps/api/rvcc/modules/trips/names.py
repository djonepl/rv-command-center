"""Keeps the places in the trip log and the reservations under Stays on one name.

A place belongs to a stay when they are within a mile of each other (setting) and the dates fit:
  - the RV arrived during the stay (or the evening before), or slept there on one of its nights.
    The departure day does not count: on moving day the RV arrives at the *next* campground.
  - A stay without a map location can only be matched by its dates. It gets one place at most, the one
    the RV stayed at longest, and never replaces a name someone typed.

A linked place always carries the stay's name (extra.stay_name is that name as last copied, to tell a stay
that was renamed from a place that was). Renaming either one renames both; "keep a separate name" (extra.separate) takes a place out of this. The name a place had
before is kept in extra.own_name and comes back when its stay is cancelled or moved elsewhere.

sync() can run any number of times with the same result: after every change to a stay or a place, and
with each check of the GPS (a stay that begins while the RV is already parked there).
"""

import math
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.modules.reservations.models import Stay

from .models import TripStop

KM_PER_MILE = 1.609344
MATCH_MILES = 1.0
OLD_LINK_KM = 5.0  # links made by versions before 0.47 reached this far; they stay unless something fits better


def km(a_lat: float, a_lon: float, b_lat: float, b_lon: float) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a_lat, a_lon, b_lat, b_lon))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(min(1.0, h)))


def coords_name(lat: float, lon: float) -> str:
    return f"{lat:.4f}, {lon:.4f}"


def gps_name(p: TripStop) -> str:
    """What the place is called without a stay or a person naming it."""
    a = p.address or {}
    return (a.get("spot") or a.get("label") or coords_name(p.latitude, p.longitude))[:160]


def _carries(p: TripStop, linked: Stay | None) -> bool:
    """Is the place's name the one it got from its stay (also when the stay was renamed since)?"""
    return linked is not None and p.name == ((p.extra or {}).get("stay_name") or linked.name)


def _typed(p: TripStop, linked: Stay | None) -> bool:
    """Did a person choose this name? Then only a stay at this very spot replaces it."""
    if _carries(p, linked):
        return False
    if p.source == "manual" or (p.extra or {}).get("typed"):
        return True
    a = p.address or {}
    known = {a.get("spot"), a.get("label"), coords_name(p.latitude, p.longitude), (p.extra or {}).get("own_name")}
    return p.name not in known


def _dates(p: TripStop, st: Stay) -> tuple[date, date | None]:
    zone = ZoneInfo(st.timezone)
    return p.arrived_at.astimezone(zone).date(), p.departed_at.astimezone(zone).date() if p.departed_at else None


def nights_shared(p: TripStop, st: Stay, now: datetime) -> int:
    """Nights of the stay the RV spent at the place, up to now."""
    came, left = _dates(p, st)
    left = left or now.astimezone(ZoneInfo(st.timezone)).date()
    return max(0, (min(left, st.departure_date) - max(came, st.arrival_date)).days)


def _far(p: TripStop, st: Stay) -> float | None:
    if st.latitude is None or st.longitude is None:
        return None
    return km(p.latitude, p.longitude, st.latitude, st.longitude)


def _here(p: TripStop, stays: list[Stay], now: datetime, miles: float) -> Stay | None:
    """The stay at this spot whose dates fit best."""
    found = []
    for st in stays:
        far = _far(p, st)
        if far is None or far > miles * KM_PER_MILE:
            continue
        came, _ = _dates(p, st)
        nights = nights_shared(p, st, now)
        during = st.arrival_date <= came < st.departure_date
        if during or came == st.arrival_date - timedelta(days=1) or nights:
            found.append(((not during, -nights, far, st.arrival_date), st))
    return min(found, key=lambda x: x[0])[1] if found else None


def _still_fits(p: TripStop, st: Stay, now: datetime) -> bool:
    """A link from an earlier version, or one whose stay was edited since: keep it unless it is plainly wrong."""
    if st.cancelled_at is not None or not _carries(p, st):
        return False
    far = _far(p, st)
    if far is not None and far > OLD_LINK_KM:
        return False
    came, _ = _dates(p, st)
    return bool(nights_shared(p, st, now)) or (far is not None and abs((came - st.arrival_date).days) <= 1)


def match(places: list[TripStop], stays: list[Stay], now: datetime, miles: float = MATCH_MILES) -> dict:
    """{place id: stay} for every place that shares its name with a stay."""
    by_id = {st.id: st for st in stays}
    active = [st for st in stays if st.cancelled_at is None]
    places = [p for p in places if p.source != "demo" and not (p.extra or {}).get("separate")]
    out = {p.id: st for p in places if (st := _here(p, active, now, miles)) is not None}
    taken = {st.id for st in out.values()}
    for st in active:
        if st.latitude is not None or st.id in taken:
            continue
        fits = []
        for p in places:
            came, _ = _dates(p, st)
            nights = nights_shared(p, st, now)
            if (p.id not in out and st.arrival_date <= came < st.departure_date and (nights or p.departed_at is None)
                    and not _typed(p, by_id.get(p.stay_id))):
                fits.append(((nights, p.arrived_at), p))
        if fits:
            out[max(fits, key=lambda x: x[0])[1].id] = st
            taken.add(st.id)
    for p in places:
        st = by_id.get(p.stay_id)
        if p.id not in out and st is not None and (st.latitude is not None or st.id not in taken) and _still_fits(p, st, now):
            out[p.id] = st
    return out


async def sync(db: AsyncSession, miles: float = MATCH_MILES, now: datetime | None = None) -> list[TripStop]:
    """Give every place its stay's name. Returns the places that changed; the caller commits."""
    now = now or datetime.now(UTC)
    places = list((await db.execute(select(TripStop))).scalars().all())
    stays = list((await db.execute(select(Stay))).scalars().all())
    by_id = {st.id: st for st in stays}
    matched = match(places, stays, now, miles)
    changed = []
    for p in places:
        st, old = matched.get(p.id), by_id.get(p.stay_id)
        extra = dict(p.extra or {})
        if st is not None:
            if p.stay_id == st.id and p.name == st.name:
                continue
            if not _carries(p, old):  # its own name, not one from a stay
                extra["own_name"] = p.name
            p.stay_id, p.name, extra["stay_name"] = st.id, st.name, st.name
        elif p.stay_id is not None:
            if _carries(p, old):
                extra.pop("typed", None)
                p.name = extra.get("own_name") or gps_name(p)
            extra.pop("own_name", None)
            extra.pop("stay_name", None)
            p.stay_id = None
        else:
            continue
        p.extra = extra
        changed.append(p)
    return changed
