"""Is the RV travelling? One answer for everything that must not switch equipment by itself on the road.

The Location job calls record() with every GPS fix; hold() tells automations, alert rules and outlet schedules why
they have to wait. Only a receiver that travels with the RV counts (the router's GPS or the Starlink dish): typed
coordinates and a position sent from a phone say nothing about motion.

* A hold starts with the first fix at MOVING_KPH or faster and ends moving_resume_minutes after the last one, so a
  red light or a fuel stop in the queue doesn't start anything.
* GPS lost on the road (a tunnel) is not a stop: the hold stays, for at most LOST_MAX after the last moving fix.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.modules.control_center import telemetry

ENTITY = "location.motion"
SOURCES = ("gpsd", "starlink")
LOST_MAX = timedelta(hours=1)


@dataclass(frozen=True)
class Hold:
    moving: bool  # False: stopped a moment ago
    until: datetime | None  # when it ends if the RV stays put

    @property
    def reason(self) -> str:
        return "the RV is moving" if self.moving else "the RV only just stopped"


async def record(session: AsyncSession, fix: telemetry.Reading) -> None:
    """Remember the newest GPS fix's motion and when the RV last moved. Commits."""
    if fix.source not in SOURCES or not isinstance(fix.value, dict):
        return
    at = fix.observed_at or telemetry.now()
    row = (await telemetry.latest(session, [ENTITY])).get(ENTITY)
    last = row.value.get("last_moving_at") if row is not None and isinstance(row.value, dict) else None
    moving = bool(fix.value.get("moving"))
    await telemetry.write(session, "location", [telemetry.Reading(
        ENTITY, {"moving": moving, "last_moving_at": at.isoformat() if moving else last}, source=fix.source,
        observed_at=at, freshness_seconds=fix.freshness_seconds)], broadcast=False)


def judge(value: dict | None, now: datetime, resume: timedelta) -> Hold | None:
    """Pure: the hold that follows from what was recorded."""
    if not isinstance(value, dict) or not value.get("last_moving_at"):
        return None
    moving = bool(value.get("moving"))
    until = datetime.fromisoformat(value["last_moving_at"]) + (LOST_MAX if moving else resume)
    if now >= until:
        return None
    return Hold(moving, None if moving else until)


async def hold(session: AsyncSession, registry, now: datetime | None = None) -> Hold | None:
    """Why nothing may be switched automatically right now, or None."""
    from . import LocationSettings

    if registry is not None and not registry.is_enabled("location"):
        return None
    s = LocationSettings.model_validate((registry.settings_for("location") if registry is not None else None) or {})
    if not s.pause_while_moving:
        return None
    row = (await telemetry.latest(session, [ENTITY])).get(ENTITY)
    return judge(row.value if row is not None else None, now or telemetry.now(), timedelta(minutes=s.moving_resume_minutes))
