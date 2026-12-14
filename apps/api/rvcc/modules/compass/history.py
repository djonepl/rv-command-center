"""Tank level and pump/heater on-off history.

A row is written only when a value changes (and when it becomes unavailable, as a gap), so a
stepped tank level holds until the next row. Charts draw steps and never interpolate between
readings. On first start the last 10 days are imported from Home Assistant's recorder.
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.modules.homeassistant.cache import UNAVAILABLE, to_number

from .kinds import KINDS
from .models import CompassSample

log = logging.getLogger("rvcc.compass")

TRACKED = {"holding_tank", "water_pump", "tank_heater"}
RANGES = {"24h": timedelta(days=1), "7d": timedelta(days=7), "30d": timedelta(days=30)}

_last: dict[str, float | None] = {}
_loaded: set[str] = set()


def value_from_state(kind: str, state: str | None) -> float | None:
    """Tank: % (0-100). Switch: 1 on, 0 off. None when unavailable or unknown, never 0."""
    s = (state or "").strip().lower()
    if s in UNAVAILABLE:
        return None
    if KINDS[kind].domain == "switch":
        return 1.0 if s == "on" else 0.0 if s == "off" else None
    v = to_number(state)
    return None if v is None else max(0.0, min(100.0, v))


def tracked(s) -> list:
    return [d for d in s.devices if d.kind in TRACKED and d.enabled and s.submodule_on(KINDS[d.kind].submodule)]


async def _last_value(session: AsyncSession, key: str) -> tuple[bool, float | None]:
    if key not in _loaded:
        row = (await session.execute(select(CompassSample.value).where(CompassSample.device_key == key)
                                     .order_by(CompassSample.at.desc()).limit(1))).first()
        _loaded.add(key)
        if row is not None:
            _last[key] = row[0]
    return key in _last, _last.get(key)


async def record(session: AsyncSession, s, states: dict[str, str | None], at: datetime) -> int:
    """Store a row for each tracked device whose value changed. states: entity id -> HA state (None = missing)."""
    n = 0
    for d in tracked(s):
        if d.entity_id not in states:
            continue
        v = value_from_state(d.kind, states[d.entity_id])
        known, last = await _last_value(session, d.key)
        if known and last == v:
            continue
        if not known and v is None:
            continue  # nothing to show yet; don't start history with a gap
        session.add(CompassSample(device_key=d.key, at=at, value=v, source="live"))
        _last[d.key] = v
        n += 1
    if n:
        await session.commit()
    return n


async def prune(session: AsyncSession, s, now: datetime) -> None:
    for d in tracked(s):
        await session.execute(delete(CompassSample).where(CompassSample.device_key == d.key,
                                                          CompassSample.at < now - timedelta(days=d.keep_days)))
    await session.commit()


async def import_history(session: AsyncSession, s, series: dict[str, list[tuple[datetime, str]]]) -> dict[str, int]:
    """Fill history from Home Assistant's recorder, before the first stored row, for devices with no import yet."""
    have = dict((await session.execute(select(CompassSample.device_key, func.count())
                                       .where(CompassSample.source == "import")
                                       .group_by(CompassSample.device_key))).all())
    first = dict((await session.execute(select(CompassSample.device_key, func.min(CompassSample.at))
                                        .group_by(CompassSample.device_key))).all())
    out: dict[str, int] = {}
    for d in tracked(s):
        if have.get(d.key):
            continue
        stop = first.get(d.key)
        prev: object = object()
        n = 0
        for at, state in series.get(d.entity_id, []):
            if stop is not None and at >= stop:
                break
            v = value_from_state(d.kind, state)
            if v == prev or (n == 0 and v is None):
                continue
            session.add(CompassSample(device_key=d.key, at=at, value=v, source="import"))
            prev = v
            n += 1
        out[d.key] = n
    await session.commit()
    return out


async def series(session: AsyncSession, keys: list[str], start: datetime, end: datetime) -> dict[str, list]:
    """key -> [[time, value or None], ...] from start to end, beginning with the value held at start."""
    out: dict[str, list] = {}
    for key in keys:
        before = (await session.execute(select(CompassSample).where(CompassSample.device_key == key,
                                                                    CompassSample.at < start)
                                        .order_by(CompassSample.at.desc()).limit(1))).scalar_one_or_none()
        rows = (await session.execute(select(CompassSample).where(CompassSample.device_key == key,
                                                                  CompassSample.at >= start, CompassSample.at <= end)
                                      .order_by(CompassSample.at))).scalars().all()
        pts = []
        if before is not None:
            pts.append([start, before.value])
        pts += [[r.at, r.value] for r in rows]
        out[key] = pts
    return out


def on_seconds(points: list, start: datetime, end: datetime) -> float | None:
    """Seconds a switch was on between start and end, from its step series. None without any data."""
    if not points:
        return None
    total = 0.0
    for i, (at, v) in enumerate(points):
        nxt = points[i + 1][0] if i + 1 < len(points) else end
        if v == 1.0:
            total += (min(nxt, end) - max(at, start)).total_seconds()
    return max(0.0, total)


def last_change(points: list) -> dict | None:
    """The newest change between two known levels: {at, from, to}."""
    known = [(at, v) for at, v in points if v is not None]
    for i in range(len(known) - 1, 0, -1):
        if known[i][1] != known[i - 1][1]:
            return {"at": known[i][0], "from": known[i - 1][1], "to": known[i][1]}
    return None
