"""The RV's time zone over time, for usage days, months and billing cycles.

Which zone applies now, in order:
  1. Settings › Network › "Usage tracking: time zone", when set (a fixed zone)
  2. the Location module's GPS fix (its time zone is looked up from the position)
  3. otherwise the zone in effect stays as it is (a lost GPS fix doesn't flip the days back and forth)
The very first zone, when nothing was recorded yet, also falls back to the Location module's time zone
setting, then the server's TZ, then UTC.

The importer calls sync() every run; reports only load() the timeline.
"""

import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..settings import NetworkSettings
from .models import UsageZone
from .zones import EPOCH, Timeline, zone

log = logging.getLogger("rvcc.network.archive")


def _valid(name: str | None) -> str | None:
    if not name:
        return None
    z = zone(name)
    return z.key if z.key == name or name.lower() == z.key.lower() else None


async def _rows(session: AsyncSession) -> list[UsageZone]:
    return list((await session.execute(select(UsageZone).order_by(UsageZone.effective_from))).scalars())


def _timeline(rows: list[UsageZone]) -> Timeline:
    return Timeline([(r.effective_from, zone(r.tz)) for r in rows])


async def load(session: AsyncSession, s: NetworkSettings | None = None) -> Timeline:
    rows = await _rows(session)
    if rows:
        return _timeline(rows)
    return Timeline.fixed(s.usage_timezone if s else None)


async def gps_zone(session: AsyncSession) -> str | None:
    try:
        from rvcc.modules.control_center import telemetry

        v = telemetry.view("location.fix", (await telemetry.latest(session, ["location.fix"])).get("location.fix"))
        if isinstance(v.value, dict):
            return _valid(v.value.get("timezone"))
    except Exception:  # noqa: BLE001  (no location module or no fix yet)
        log.debug("no location fix", exc_info=True)
    return None


async def wanted(session: AsyncSession, s: NetworkSettings) -> tuple[str, str] | None:
    """(zone, source) that should apply now, or None to keep the current one."""
    if _valid(s.usage_timezone.strip()):
        return _valid(s.usage_timezone.strip()), "setting"
    g = await gps_zone(session)
    return (g, "location") if g else None


async def sync(session: AsyncSession, s: NetworkSettings, registry=None, now: datetime | None = None) -> tuple[Timeline, bool]:
    """Record a zone change (from the start of the current UTC hour). Returns (timeline, changed)."""
    now = now or datetime.now(UTC)
    rows = await _rows(session)
    want = await wanted(session, s)
    if not rows:
        if want is None:
            loc = None
            try:
                loc = (registry.settings_for("location") or {}).get("timezone") if registry is not None else None
            except Exception:  # noqa: BLE001
                loc = None
            name = _valid(loc) or zone(None).key
            want = (name, "location settings" if _valid(loc) else "default")
        await session.execute(insert(UsageZone).values(effective_from=EPOCH, tz=want[0], source=want[1])
                              .on_conflict_do_nothing())
        await session.commit()
        log.info("usage time zone: %s (%s)", *want)
        return _timeline(await _rows(session)), True
    if want is None or want[0] == rows[-1].tz:
        return _timeline(rows), False
    hour = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    if rows[-1].effective_from >= hour:  # changed again within the same hour: the latest wins
        rows[-1].tz, rows[-1].source = want
        if len(rows) > 1 and rows[-2].tz == want[0]:
            await session.delete(rows[-1])
    else:
        session.add(UsageZone(effective_from=hour, tz=want[0], source=want[1]))
    await session.commit()
    log.info("usage time zone changed to %s (%s) from %s", want[0], want[1], hour.isoformat())
    return _timeline(await _rows(session)), True
