"""Reservations: campground stays with nights, check-in/out countdowns and site details.

Entered by hand for now. Times are always the campground's local time (its own time zone),
so a countdown is right even when the RV crosses a time zone on the way.
"""

import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core import audit
from rvcc.core.contract import CardSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_demo_mode, require_role
from rvcc.core.events import emit
from rvcc.core.models import Role, User
from rvcc.db import get_db

from . import timing as t
from .models import Stay, normalize_hookups


class ReservationSettings(BaseModel):
    default_timezone: str = Field("America/Chicago", title="Default time zone for new stays (IANA name)")
    upcoming_days: int = Field(60, ge=1, le=365, title="Show stays starting within (days)")


class StayIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    site: str | None = Field(None, max_length=60)
    address: str | None = Field(None, max_length=300)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    arrival_date: date
    departure_date: date
    check_in_time: time | None = None
    check_out_time: time | None = None
    timezone: str
    hookups: list[str] = Field(default_factory=list, max_length=20)
    confirmation: str | None = Field(None, max_length=80)
    phone: str | None = Field(None, max_length=40)
    notes: str = Field("", max_length=4000)

    @field_validator("hookups")
    @classmethod
    def _hookups(cls, v: list[str]) -> list[str]:
        return normalize_hookups(v)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Unknown time zone. Use an IANA name such as America/Denver.") from None
        return v

    @model_validator(mode="after")
    def _dates(self):
        if self.departure_date <= self.arrival_date:
            raise ValueError("Departure must be after arrival.")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Give both latitude and longitude, or neither.")
        return self


class StayOut(StayIn):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    cancelled_at: datetime | None
    nights: int
    phase: str
    check_in_at: datetime
    check_out_at: datetime
    nights_remaining: int | None
    seconds_to_check_out: int | None
    seconds_to_check_in: int | None
    days_until_arrival: int


def out(s: Stay, at: datetime | None = None) -> StayOut:
    tm = t.timing(s.arrival_date, s.departure_date, s.timezone, s.check_in_time, s.check_out_time, at)
    base = {k: getattr(s, k) for k in StayIn.model_fields}
    return StayOut(**base, id=s.id, cancelled_at=s.cancelled_at, nights=tm.nights, phase=tm.phase,
                   check_in_at=tm.check_in_at, check_out_at=tm.check_out_at, nights_remaining=tm.nights_remaining,
                   seconds_to_check_out=tm.seconds_to_check_out, seconds_to_check_in=tm.seconds_to_check_in,
                   days_until_arrival=t.days_until(s.arrival_date, s.timezone, at))


router = APIRouter(prefix="/api/reservations", tags=["reservations"])
Adult = Depends(require_role(Role.adult))


@router.get("/status")
async def status_(_: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """The current stay (if any) and the next one, for the dashboard card."""
    since = date.today() - timedelta(days=2)  # wide margin; phase is decided per stay's time zone
    rows = (await db.execute(select(Stay).where(Stay.cancelled_at.is_(None), Stay.departure_date >= since)
                             .order_by(Stay.arrival_date))).scalars().all()
    stays = [out(s) for s in rows]
    current = next((s for s in stays if s.phase == "current"), None)
    nxt = next((s for s in stays if s.phase == "upcoming"), None)
    return {"current": current, "next": nxt, "next_distance": await next_distance(db, nxt)}


async def next_distance(db: AsyncSession, nxt: StayOut | None) -> dict | None:
    """Straight-line distance (km) from the RV's current GPS position to the next stay, when both are known.

    Road distance is usually longer; the card says it is an estimate. None without a position or coordinates.
    """
    if nxt is None or nxt.latitude is None or nxt.longitude is None:
        return None
    try:
        from rvcc.modules.control_center import telemetry
        from rvcc.modules.location import ENTITY, haversine_km
    except ImportError:  # pragma: no cover
        return None
    v = telemetry.view(ENTITY, (await telemetry.latest(db, [ENTITY])).get(ENTITY))
    fix = v.value if isinstance(v.value, dict) else None
    if not fix or fix.get("latitude") is None or fix.get("longitude") is None:
        return None
    km = haversine_km(fix, {"latitude": nxt.latitude, "longitude": nxt.longitude})
    return {"km": round(km, 1), "basis": "straight_line", "position_status": v.status, "position_at": v.observed_at}


@router.get("", response_model=list[StayOut])
async def list_stays(include_past: bool = Query(False), include_cancelled: bool = Query(False),
                     _: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    q = select(Stay)
    if not include_cancelled:
        q = q.where(Stay.cancelled_at.is_(None))
    rows = (await db.execute(q.order_by(Stay.arrival_date))).scalars().all()
    items = [out(s) for s in rows]
    return items if include_past else [s for s in items if s.phase != "past"]


@router.post("", response_model=StayOut, status_code=201)
async def create_stay(body: StayIn, user: User = Adult, db: AsyncSession = Depends(get_db)):
    s = Stay(id=uuid.uuid4(), **body.model_dump(), created_by=user.id, extra={})
    db.add(s)
    audit.record(db, "reservation.create", actor_id=user.id, target=str(s.id))
    emit(db, "reservation.updated", {"id": str(s.id)})
    await db.commit()
    await db.refresh(s)
    return out(s)


async def _get(db: AsyncSession, stay_id: uuid.UUID) -> Stay:
    s = await db.get(Stay, stay_id)
    if s is None:
        raise HTTPException(404, "Stay not found")
    return s


@router.get("/{stay_id}", response_model=StayOut)
async def get_stay(stay_id: uuid.UUID, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return out(await _get(db, stay_id))


@router.put("/{stay_id}", response_model=StayOut)
async def update_stay(stay_id: uuid.UUID, body: StayIn, user: User = Adult, db: AsyncSession = Depends(get_db)):
    s = await _get(db, stay_id)
    for k, v in body.model_dump().items():
        setattr(s, k, v)
    audit.record(db, "reservation.update", actor_id=user.id, target=str(s.id))
    emit(db, "reservation.updated", {"id": str(s.id)})
    await db.commit()
    await db.refresh(s)
    return out(s)


@router.post("/{stay_id}/cancel", response_model=StayOut)
async def cancel_stay(stay_id: uuid.UUID, user: User = Adult, db: AsyncSession = Depends(get_db)):
    s = await _get(db, stay_id)
    if s.cancelled_at is None:
        s.cancelled_at = datetime.now(ZoneInfo("UTC"))
        audit.record(db, "reservation.cancel", actor_id=user.id, target=str(s.id))
        emit(db, "reservation.updated", {"id": str(s.id)})
        await db.commit()
        await db.refresh(s)
    return out(s)


@router.delete("/{stay_id}", status_code=204)
async def delete_stay(stay_id: uuid.UUID, user: User = Adult, db: AsyncSession = Depends(get_db)) -> None:
    s = await _get(db, stay_id)
    await db.delete(s)
    audit.record(db, "reservation.delete", actor_id=user.id, target=str(stay_id))
    emit(db, "reservation.updated", {"id": str(stay_id)})
    await db.commit()


@router.post("/demo", response_model=list[StayOut], status_code=201)
async def add_demo_stays(user: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db),
                         _demo: None = Depends(require_demo_mode)):
    """Two sample stays: one running now and one next week. Clearly named as demos."""
    today = date.today()
    samples = [
        StayIn(name="Demo: Lakeside RV Park", site="A12", latitude=30.392, longitude=-97.907, arrival_date=today - timedelta(days=1),
               departure_date=today + timedelta(days=2), check_in_time=time(14), check_out_time=time(11),
               timezone="America/Chicago", hookups=["Power", "Water", "Sewer"], confirmation="DEMO-1001"),
        StayIn(name="Demo: Mountain View Campground", site="17", latitude=39.634, longitude=-105.317, arrival_date=today + timedelta(days=5),
               departure_date=today + timedelta(days=9), check_in_time=time(15), check_out_time=time(12),
               timezone="America/Denver", hookups=["Power", "Water"], confirmation="DEMO-1002"),
    ]
    made = []
    for body in samples:
        s = Stay(id=uuid.uuid4(), **body.model_dump(), created_by=user.id, extra={})
        db.add(s)
        made.append(s)
    emit(db, "reservation.updated", {"demo": True})
    await db.commit()
    for s in made:
        await db.refresh(s)
    return [out(s) for s in made]


manifest = ModuleManifest(
    id="reservations", name="Reservations", version="0.6.0",
    description="Campground stays: nights, check-in and check-out countdowns, site and hookups.",
    depends_on=(), settings_model=ReservationSettings,
    nav=[NavEntry(id="reservations.list", label="Stays", path="/stays", icon="calendar")],
    cards=[CardSpec(id="reservations.card", title="Stay", default_order=15)],
    router=router,
)
