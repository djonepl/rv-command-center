"""Telemetry store. Providers write readings here; cards read them with an explicit data state.

Data states (shown on every card):
  live          fresh reading from a real provider
  demo          fresh reading from the simulator (only in demo mode; otherwise "unconfigured")
  stale         last reading is older than its freshness threshold
  offline       the provider reported a bad reading or the module is unhealthy
  unconfigured  nothing is set up to provide this value
A missing value is never shown as zero.
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.config import get_settings
from rvcc.core.events import Event
from rvcc.core.realtime import hub

from .models import LatestReading, ReadingHistory

log = logging.getLogger("rvcc.telemetry")

HISTORY_DAYS = 7
SIMULATED = "simulated"


@dataclass
class Reading:
    entity_id: str
    value: Any
    unit: str | None = None
    observed_at: datetime | None = None
    quality: str = "good"  # good, uncertain, bad
    source: str = SIMULATED
    freshness_seconds: int = 300
    raw: Any = None


@dataclass
class ReadingView:
    entity_id: str
    value: Any
    unit: str | None
    status: str
    observed_at: datetime | None
    source: str | None
    detail: dict = field(default_factory=dict)


def now() -> datetime:
    return datetime.now(UTC)


def status_of(row: LatestReading | None, at: datetime | None = None) -> str:
    if row is None or (row.source == SIMULATED and not get_settings().demo_mode):
        return "unconfigured"  # a leftover simulator value is never shown as real data
    at = at or now()
    if row.quality == "bad" or row.value is None:
        return "offline"
    if (at - row.observed_at).total_seconds() > row.freshness_seconds:
        return "stale"
    return "demo" if row.source == SIMULATED else "live"


def view(entity_id: str, row: LatestReading | None, at: datetime | None = None) -> ReadingView:
    st = status_of(row, at)
    return ReadingView(
        entity_id=entity_id,
        # Stale values are still shown (with their age); offline/unconfigured values are not.
        value=row.value if row is not None and st in ("live", "demo", "stale") else None,
        unit=row.unit if row else None,
        status=st,
        observed_at=row.observed_at if row else None,
        source=row.source if row else None,
    )


async def write(db: AsyncSession, module: str, readings: list[Reading], *, broadcast: bool = True) -> None:
    if not readings:
        return
    t = now()
    for r in readings:
        values = dict(
            entity_id=r.entity_id, module=module, source=r.source, value=r.value, unit=r.unit,
            quality=r.quality, observed_at=r.observed_at or t, received_at=t,
            freshness_seconds=r.freshness_seconds, raw=r.raw,
        )
        stmt = insert(LatestReading).values(**values)
        await db.execute(stmt.on_conflict_do_update(index_elements=["entity_id"], set_=values))
        if isinstance(r.value, (int, float)) and not isinstance(r.value, bool) and r.quality != "bad":
            db.add(ReadingHistory(entity_id=r.entity_id, value=float(r.value), observed_at=r.observed_at or t))
    await db.commit()
    if broadcast:
        # Telemetry is high-volume and replaceable, so it is pushed directly instead of via the outbox.
        await hub.broadcast(Event(id=uuid.uuid4(), type="telemetry.updated",
                                  payload={"module": module, "entities": [r.entity_id for r in readings]},
                                  created_at=t))


async def clear_simulated(db: AsyncSession, module: str) -> None:
    """Drop a module's simulator values (when demo mode is off)."""
    await db.execute(delete(LatestReading).where(LatestReading.module == module, LatestReading.source == SIMULATED))
    await db.commit()


async def latest(db: AsyncSession, entity_ids: list[str]) -> dict[str, LatestReading]:
    if not entity_ids:
        return {}
    rows = (await db.execute(select(LatestReading).where(LatestReading.entity_id.in_(entity_ids)))).scalars()
    return {r.entity_id: r for r in rows}


async def history(db: AsyncSession, entity_id: str, hours: int) -> list[tuple[datetime, float]]:
    since = now() - timedelta(hours=hours)
    rows = await db.execute(select(ReadingHistory.observed_at, ReadingHistory.value)
                            .where(ReadingHistory.entity_id == entity_id, ReadingHistory.observed_at >= since)
                            .order_by(ReadingHistory.observed_at))
    return [(a, b) for a, b in rows]


async def prune(db: AsyncSession) -> None:
    await db.execute(delete(ReadingHistory).where(ReadingHistory.observed_at < now() - timedelta(days=HISTORY_DAYS)))
    await db.commit()
