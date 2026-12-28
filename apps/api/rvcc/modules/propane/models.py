"""Propane history (one sample per tank every few minutes, kept for months, not just HA's 10 days),
the refill log people keep, and the state of spare tanks that have no sensor."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Date, DateTime, Float, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.db import Base, TimestampMixin


class PropaneSample(Base):
    __tablename__ = "propane_samples"
    __table_args__ = (Index("ix_propane_samples_tank_at", "tank_key", "at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tank_key: Mapped[str] = mapped_column(String(24))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    percent: Mapped[float] = mapped_column(Float)
    lb: Mapped[float] = mapped_column(Float)
    height_in: Mapped[float | None] = mapped_column(Float, nullable=True)
    temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    battery: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="live")  # live, or import (from HA history)


class PropaneRefill(TimestampMixin, Base):
    """A refill someone logged, of a tank with or without a sensor. Kept until deleted by hand."""

    __tablename__ = "propane_refills"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tank_key: Mapped[str] = mapped_column(String(24))
    tank_name: Mapped[str] = mapped_column(String(60))  # so the entry still reads well once the tank is removed
    filled_on: Mapped[date] = mapped_column(Date, index=True)
    gallons: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)  # the total paid
    place: Mapped[str] = mapped_column(String(120), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)


class SpareState(Base):
    """What someone last said about a spare tank: full, partial or empty. No row: not known yet."""

    __tablename__ = "propane_spare_state"

    tank_key: Mapped[str] = mapped_column(String(24), primary_key=True)
    state: Mapped[str] = mapped_column(String(16))
    since: Mapped[date] = mapped_column(Date)
