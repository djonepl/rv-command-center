"""Water intake history. All volumes are US gallons, all times UTC; days are local to the RV."""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base


class WaterState(Base):
    """One row (id 1): where the counting is (engine.State), so that a restart continues instead of starting over."""

    __tablename__ = "water_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tracking_since: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    timezone: Mapped[str] = mapped_column(String(64))
    data: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    alerts_paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class WaterSession(Base):
    """One run of water, from the flow starting to it stopping."""

    __tablename__ = "water_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # None: still running
    # False when contact with the meter began or was lost while water was already running.
    start_known: Mapped[bool] = mapped_column(Boolean, default=True)
    end_known: Mapped[bool] = mapped_column(Boolean, default=True)
    gallons: Mapped[float | None] = mapped_column(Float, nullable=True)
    basis: Mapped[str] = mapped_column(String(16), default="estimate")  # counter, meter (its session reading) or estimate (flow)
    # What the meter's own session reading and the flow readings say, to check the counter against.
    meter_gallons: Mapped[float | None] = mapped_column(Float, nullable=True)
    flow_gallons: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_gpm: Mapped[float] = mapped_column(Float, default=0)
    flow_seconds: Mapped[float] = mapped_column(Float, default=0)
    category: Mapped[str | None] = mapped_column(String(24), nullable=True)  # None: nobody chose one, general usage
    note: Mapped[str] = mapped_column(String(500), default="", server_default="")
    # When a fill began while this session was already running: what had run by then was no part of the fill.
    before_fill_gallons: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    before_fill_seconds: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    fill_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("water_fills.id", ondelete="SET NULL"), nullable=True, index=True)

    @property
    def fill_gallons(self) -> float:
        """The part that went into the freshwater tank."""
        return max(0.0, (self.gallons or 0.0) - self.before_fill_gallons) if self.category == "fresh_fill" else 0.0


class WaterIntake(Base):
    """The ledger: every rise of the meter's cumulative counter, exactly once. Totals come from here."""

    __tablename__ = "water_intake"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # The water was used somewhere between these two times.
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    gallons: Mapped[float] = mapped_column(Float)
    kind: Mapped[str] = mapped_column(String(16))  # session, flow (no session seen), recovered (after an outage), reset
    precision: Mapped[str] = mapped_column(String(8))  # hour, day or late: how exactly the time of use is known
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("water_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    counter_from: Mapped[float] = mapped_column(Float)
    counter_to: Mapped[float] = mapped_column(Float)
    fill_id: Mapped[uuid.UUID | None] = mapped_column(  # only for water without a session, recovered during a fill
        ForeignKey("water_fills.id", ondelete="SET NULL"), nullable=True, index=True)


class WaterFill(Base):
    """Filling the freshwater tank: one period, with the tank levels around it. Gallons come from its sessions."""

    __tablename__ = "water_fills"
    __table_args__ = (Index("ux_water_fills_active", "status", unique=True, postgresql_where=text("status = 'active'")),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    status: Mapped[str] = mapped_column(String(16))  # active, done, cancelled, suggested, dismissed
    source: Mapped[str] = mapped_column(String(16))  # manual, detected, classified (a session chosen afterwards)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_by: Mapped[str | None] = mapped_column(String(16), nullable=True)  # person, idle
    start_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    end_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    target_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    capacity_gal: Mapped[float | None] = mapped_column(Float, nullable=True)
    # The last time the stepped sensor went up during this fill, and the gallons added by then.
    step_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    step_gallons: Mapped[float | None] = mapped_column(Float, nullable=True)
    notices: Mapped[list[str]] = mapped_column(JsonType, default=list, server_default="[]")  # already announced (filltalk.py)
    start_from: Mapped[str | None] = mapped_column(String(8), nullable=True)  # who said start_pct: sensor or person
    target_gallons: Mapped[float | None] = mapped_column(Float, nullable=True)  # instead of target_pct
    counter_start: Mapped[float | None] = mapped_column(Float, nullable=True)  # the meter's cumulative counter at the start
    flow_avg: Mapped[float | None] = mapped_column(Float, nullable=True)  # smoothed flow, for the time left
    flow_avg_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reached_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # when the target was reached with water running
    notice_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # when progress was last announced
    est_end_pct: Mapped[float | None] = mapped_column(Float, nullable=True)  # the estimated level when it ended
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)


class WaterHour(Base):
    __tablename__ = "water_hourly"

    hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    gallons: Mapped[float] = mapped_column(Float, default=0)
    peak_gpm: Mapped[float] = mapped_column(Float, default=0)
    flow_seconds: Mapped[float] = mapped_column(Float, default=0)
    covered_seconds: Mapped[float] = mapped_column(Float, default=0)  # how long the meter was being read


class WaterDay(Base):
    __tablename__ = "water_daily"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    timezone: Mapped[str] = mapped_column(String(64))
    gallons: Mapped[float] = mapped_column(Float, default=0)
    # Used during an outage that spans midnight: counted on the day the meter reported back, kept apart.
    late_gallons: Mapped[float] = mapped_column(Float, default=0)
    peak_gpm: Mapped[float] = mapped_column(Float, default=0)
    covered_seconds: Mapped[float] = mapped_column(Float, default=0)


class WaterEvent(Base):
    """What happened to the counter: resets, jumps that were not counted, a different meter."""

    __tablename__ = "water_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    detail: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
