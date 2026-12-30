import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, Boolean, Date, Float, ForeignKey, Integer, LargeBinary, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base, TimestampMixin


# The one built-in list of general reminders that belong to no vehicle (water softener, filters,
# vents...). Stored as a vehicle row of this kind, with no odometer or hour meter, so items,
# the service log, reminders and alerts work the same for it. Created on first use.
GENERAL_KIND = "general"
GENERAL_NAME = "Reminders"


class Vehicle(TimestampMixin, Base):
    """Anything that needs servicing: the RV, a tow car, a trailer, a generator, a boat.

    Also the general reminders list (kind GENERAL_KIND), which the API shows apart from vehicles.
    """

    __tablename__ = "maint_vehicles"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(24), default="other")  # free text; the app suggests rv, car, truck, ...
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    make: Mapped[str | None] = mapped_column(String(60), nullable=True)
    model: Mapped[str | None] = mapped_column(String(60), nullable=True)
    identifier: Mapped[str | None] = mapped_column(String(60), nullable=True)  # plate or VIN, for the owner's reference
    distance_unit: Mapped[str | None] = mapped_column(String(4), nullable=True)  # "mi", "km", or None: no odometer
    tracks_hours: Mapped[bool] = mapped_column(Boolean, default=False)  # engine or generator hour meter
    # Latest known meters. Raised by readings and service entries, never lowered by an older entry.
    odometer: Mapped[float | None] = mapped_column(Float, nullable=True)
    engine_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    meters_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    extra: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)


class Reading(Base):
    """An odometer and/or hour meter reading. Used to estimate when distance-based items fall due."""

    __tablename__ = "maint_readings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("maint_vehicles.id", ondelete="CASCADE"), index=True)
    read_on: Mapped[date] = mapped_column(Date)
    odometer: Mapped[float | None] = mapped_column(Float, nullable=True)
    engine_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(48), default="manual")  # manual, or service:<id> of the entry that set it


class Item(TimestampMixin, Base):
    """A scheduled job such as an oil change: every N days/weeks/months/years and/or every N miles or hours."""

    __tablename__ = "maint_items"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("maint_vehicles.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    notes: Mapped[str] = mapped_column(Text, default="")
    every_time: Mapped[int | None] = mapped_column(Integer, nullable=True)
    time_unit: Mapped[str] = mapped_column(String(8), default="months")  # days, weeks, months, years
    every_distance: Mapped[float | None] = mapped_column(Float, nullable=True)  # in the vehicle's distance unit
    every_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Reminder lead, overriding the module defaults when set.
    remind_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    remind_distance: Mapped[float | None] = mapped_column(Float, nullable=True)
    remind_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    # When it was last done before it was entered here. A logged service overrides these.
    baseline_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    baseline_odometer: Mapped[float | None] = mapped_column(Float, nullable=True)
    baseline_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # The status last announced, so a change (ok -> due_soon -> overdue) is announced once.
    last_status: Mapped[str] = mapped_column(String(16), default="unknown")
    status_detail: Mapped[str] = mapped_column(String(200), default="")  # e.g. "Overdue by 12 days"
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class Service(TimestampMixin, Base):
    """A service log entry: what was done, when, at what mileage, by whom and what it cost."""

    __tablename__ = "maint_services"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("maint_vehicles.id", ondelete="CASCADE"), index=True)
    performed_on: Mapped[date] = mapped_column(Date, index=True)
    title: Mapped[str] = mapped_column(String(160))
    odometer: Mapped[float | None] = mapped_column(Float, nullable=True)
    engine_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    performed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)


class ServiceItem(Base):
    """Which scheduled items a service entry covered (one visit can cover several)."""

    __tablename__ = "maint_service_items"

    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("maint_services.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("maint_items.id", ondelete="CASCADE"), primary_key=True, index=True)


class Document(TimestampMixin, Base):
    """An invoice, a manual or a picture, for a service entry or for the vehicle itself.
    Deleting a service entry keeps its documents with the vehicle."""

    __tablename__ = "maint_documents"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("maint_vehicles.id", ondelete="CASCADE"), index=True)
    service_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("maint_services.id", ondelete="SET NULL"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    content_type: Mapped[str] = mapped_column(String(32))
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
