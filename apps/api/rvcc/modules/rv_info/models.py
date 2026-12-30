"""Equipment tables: the truck, the rig's measurements, scale weighings, and their pictures and tickets.
The RV's own figures are module settings, as before."""

import uuid
from datetime import date
from typing import Any

from sqlalchemy import Boolean, Date, Float, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base, TimestampMixin


class EquipmentFile(TimestampMixin, Base):
    """The truck's photograph or a scale ticket."""

    __tablename__ = "rv_info_files"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(160))
    content_type: Mapped[str] = mapped_column(String(32))
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


class EquipmentProfile(TimestampMixin, Base):
    """What somebody entered about the truck (id "truck") or about truck and RV hitched together (id "rig")."""

    __tablename__ = "rv_info_profiles"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    sources: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)  # field -> label, measured, published
    version: Mapped[int] = mapped_column(Integer, default=0)
    photo_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rv_info_files.id", ondelete="SET NULL"), nullable=True)
    # The same vehicle in the maintenance module. It owns the mileage, the service log and the reminders.
    maintenance_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("maint_vehicles.id", ondelete="SET NULL"), nullable=True)


class Weighing(TimestampMixin, Base):
    """One scale ticket. Pounds, as printed. What was not on the ticket stays empty, never 0."""

    __tablename__ = "rv_info_weighings"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(12))  # hitched, truck_only
    weighed_on: Mapped[date] = mapped_column(Date, index=True)
    location: Mapped[str] = mapped_column(String(160), default="")
    steer_lb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    drive_lb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trailer_lb: Mapped[int | None] = mapped_column(Integer, nullable=True)  # on the trailer's axles, without the pin
    gross_lb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The truck alone: weighed on the same visit, or another record. Only used when same_load was confirmed.
    truck_only_lb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    compare_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rv_info_weighings.id", ondelete="SET NULL"), nullable=True)
    same_load: Mapped[bool] = mapped_column(Boolean, default=False)
    fresh_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    gray_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    black_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    fuel_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rv_info_files.id", ondelete="SET NULL"), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)
