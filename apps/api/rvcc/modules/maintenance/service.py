"""Maintenance status for every item, worked out from the service log, meters and recent use.

refresh() stores each item's status and announces changes as events:
  maintenance.due_soon / maintenance.overdue  - an item needs attention (sent once per change)
  maintenance.ok                              - an item that needed attention was serviced
These events carry a ready-to-send `message`, so a notification hook (Home Assistant, push,
email) only has to forward them.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.events import emit

from . import schedule
from .models import GENERAL_KIND, Item, Reading, Service, ServiceItem, Vehicle


class MaintenanceSettings(BaseModel):
    remind_days: int = Field(14, ge=0, le=365, title="Remind this many days before a date is due")
    remind_distance: float = Field(500, ge=0, le=100_000, title="Remind this far before a mileage is due (miles or km)")
    remind_hours: float = Field(10, ge=0, le=10_000, title="Remind this many engine hours before due")
    alert_level: str = Field("overdue", pattern="^(off|overdue|due_soon)$",
                             title="Show on Alerts (off, overdue, or due_soon for due soon and overdue)")
    usage_days: int = Field(90, ge=14, le=730, title="Estimate future due dates from use over the last (days)")
    check_seconds: int = Field(3600, ge=60, le=86_400, title="Check for due items every (seconds)")


@dataclass
class ItemState:
    item: Item
    vehicle: Vehicle
    done: schedule.Done
    due: schedule.Due
    detail: str = ""


@dataclass
class Snapshot:
    vehicles: list[Vehicle]
    items: dict[uuid.UUID, list[ItemState]]  # by vehicle id
    meters: dict[uuid.UUID, schedule.Meters] = field(default_factory=dict)

    def all(self) -> list[ItemState]:
        return [s for v in self.vehicles for s in self.items.get(v.id, [])]


_UNIT_DAYS = {"days": 1, "weeks": 7, "months": 30, "years": 365}


def rule_of(item: Item, s: MaintenanceSettings, general: bool = False) -> schedule.Rule:
    remind_days = s.remind_days if item.remind_days is None else item.remind_days
    if general and item.remind_days is None and item.every_time:
        # Short household reminders (salt every 4 weeks) would sit in "due soon" half the time
        # with the vehicle default of 14 days; remind at most a quarter of the interval ahead.
        remind_days = min(remind_days, item.every_time * _UNIT_DAYS.get(item.time_unit, 30) // 4)
    return schedule.Rule(
        every_time=item.every_time, time_unit=item.time_unit, every_distance=item.every_distance,
        every_hours=item.every_hours,
        remind_days=remind_days,
        remind_distance=s.remind_distance if item.remind_distance is None else item.remind_distance,
        remind_hours=s.remind_hours if item.remind_hours is None else item.remind_hours,
        active=item.active,
    )


def _n(v: float) -> str:
    return f"{round(v):,}" if abs(v) >= 10 else f"{v:g}"


def describe(due: schedule.Due, unit: str | None, today: date) -> str:
    """One short human line, e.g. 'Overdue by 12 days', 'Due in 20 days or 300 mi', 'Due now'."""
    if due.status == "inactive":
        return "Paused"
    if due.status == "unknown":
        return "Set when it was last done"
    late, ahead, today_due = [], [], False
    if due.days_left is not None:
        dl = due.days_left
        if dl < 0:
            late.append(f"{-dl:,} day{'s' if dl != -1 else ''}")
        elif dl == 0:
            today_due = True
        else:
            ahead.append("1 day" if dl == 1 else f"{dl:,} days")
    for left, u in ((due.distance_left, unit or ""), (due.hours_left, "h")):
        if left is None:
            continue
        if left == 0:
            today_due = True
        else:
            (late if left < 0 else ahead).append(f"{_n(abs(left))} {u}".strip())
    if late:
        return f"Overdue by {' and '.join(late)}"
    if today_due:
        return "Due now"
    text = f"Due in {' or '.join(ahead)}"
    if due.days_left is None and due.estimated_on and due.status == "ok":
        text += f" (about {(due.estimated_on - today).days} days)"
    return text


async def snapshot(db: AsyncSession, s: MaintenanceSettings, today: date | None = None) -> Snapshot:
    today = today or date.today()
    vehicles = list((await db.execute(select(Vehicle).order_by(Vehicle.sort_order, Vehicle.name))).scalars())
    items = list((await db.execute(select(Item).order_by(Item.sort_order, Item.name))).scalars())
    since = today - timedelta(days=s.usage_days)
    readings = list((await db.execute(select(Reading).where(Reading.read_on >= since))).scalars())
    done_rows = (await db.execute(
        select(ServiceItem.item_id, Service.performed_on, Service.odometer, Service.engine_hours)
        .join(Service, Service.id == ServiceItem.service_id)
        .order_by(Service.performed_on, Service.created_at))).all()
    last_service: dict[uuid.UUID, schedule.Done] = {}
    for item_id, on, odo, hours in done_rows:  # ordered oldest first, so the latest wins
        last_service[item_id] = schedule.Done(on=on, odometer=odo, hours=hours)

    snap = Snapshot(vehicles=vehicles, items={})
    by_vehicle: dict[uuid.UUID, list[Reading]] = {}
    for r in readings:
        by_vehicle.setdefault(r.vehicle_id, []).append(r)
    for v in vehicles:
        rs = by_vehicle.get(v.id, [])
        snap.meters[v.id] = schedule.Meters(
            odometer=v.odometer if v.distance_unit else None,
            hours=v.engine_hours if v.tracks_hours else None,
            distance_per_day=schedule.usage_rate([(r.read_on, r.odometer) for r in rs if r.odometer is not None]),
            hours_per_day=schedule.usage_rate([(r.read_on, r.engine_hours) for r in rs if r.engine_hours is not None]),
        )
    vmap = {v.id: v for v in vehicles}
    for it in items:
        v = vmap.get(it.vehicle_id)
        if v is None:
            continue
        done = last_service.get(it.id) or schedule.Done(on=it.baseline_on, odometer=it.baseline_odometer,
                                                         hours=it.baseline_hours)
        due = schedule.evaluate(rule_of(it, s, is_general(v)), done, snap.meters[v.id], today)
        snap.items.setdefault(v.id, []).append(ItemState(it, v, done, due, describe(due, v.distance_unit, today)))
    return snap


def message(st: ItemState) -> str:
    """A ready-to-send notification line, e.g. 'Oil change for Tow car: Overdue by 12 days.'

    General reminders (not tied to a vehicle) leave the vehicle out: 'Water softener salt: Due in 3 days.'
    """
    what = st.item.name if is_general(st.vehicle) else f"{st.item.name} for {st.vehicle.name}"
    if st.due.status == "ok":
        return f"{what} is done. {st.detail}."
    return f"{what}: {st.detail}."


def is_general(v: Vehicle) -> bool:
    return v.kind == GENERAL_KIND


def event_payload(st: ItemState) -> dict[str, Any]:
    d = st.due
    return {
        "item_id": str(st.item.id), "item": st.item.name, "vehicle_id": str(st.vehicle.id), "vehicle": st.vehicle.name,
        "general": is_general(st.vehicle),
        "status": d.status, "detail": st.detail, "message": message(st),
        "due_on": d.due_on.isoformat() if d.due_on else None, "days_left": d.days_left,
        "distance_left": d.distance_left, "distance_unit": st.vehicle.distance_unit, "hours_left": d.hours_left,
    }


async def refresh(db: AsyncSession, s: MaintenanceSettings, today: date | None = None) -> list[ItemState]:
    """Store each item's status; emit an event for each change that needs (or no longer needs) attention.

    Does not commit: callers commit together with their own change.
    """
    snap = await snapshot(db, s, today)
    changed = []
    for st in snap.all():
        new, old = st.due.status, st.item.last_status
        if st.item.status_detail != st.detail:
            st.item.status_detail = st.detail
        if new == old:
            continue
        st.item.last_status = new
        changed.append(st)
        if new in ("due_soon", "overdue") and schedule.STATUS_RANK[new] > schedule.STATUS_RANK.get(old, -1):
            emit(db, f"maintenance.{new}", event_payload(st))
        elif new == "ok" and old in ("due_soon", "overdue"):
            emit(db, "maintenance.ok", event_payload(st))
    return changed


def attention(snap: Snapshot, level: str = "due_soon") -> list[ItemState]:
    """Items that need attention, worst and soonest first."""
    want = {"overdue"} if level == "overdue" else {"overdue", "due_soon"}
    out = [st for st in snap.all() if st.due.status in want]
    return sorted(out, key=lambda st: (-schedule.STATUS_RANK[st.due.status], st.due.estimated_on or date.max, st.item.name))
