"""What the Awnings module remembers. All times UTC. Written when something happens, not with every reading."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base


def _at(**kw):
    return mapped_column(DateTime(timezone=True), **kw)


def _user():
    return mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)


class AwningState(Base):
    """One row per awning (front, rear): engine.State and a running calibration. The row "weather" holds the warning that is up."""

    __tablename__ = "awning_state"

    key: Mapped[str] = mapped_column(String(16), primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    wizard: Mapped[dict[str, Any] | None] = mapped_column(JsonType, nullable=True)
    updated_at: Mapped[datetime] = _at(server_default=func.now(), onupdate=func.now())


class AwningMovement(Base):
    """One run of a motor. Where it came from (factory switch, Compass, a remote) cannot be told."""

    __tablename__ = "awning_movements"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    awning: Mapped[str] = mapped_column(String(16), index=True)
    direction: Mapped[str] = mapped_column(String(8))  # opening, closing
    started_at: Mapped[datetime] = _at(index=True)
    ended_at: Mapped[datetime] = _at()
    seconds: Mapped[float | None] = mapped_column(Float, nullable=True)  # None: beginning or end not seen
    from_position: Mapped[float | None] = mapped_column(Float, nullable=True)
    to_position: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[str] = mapped_column(String(12))
    start_known: Mapped[bool] = mapped_column(Boolean, default=True)
    end_known: Mapped[bool] = mapped_column(Boolean, default=True)


class AwningLoad(Base):
    """What the controller reported about the motor's load during one run. Kept for good. See load.py."""

    __tablename__ = "awning_loads"
    __table_args__ = (UniqueConstraint("awning", "started_at", name="uq_awning_loads_run"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    awning: Mapped[str] = mapped_column(String(16))
    direction: Mapped[str] = mapped_column(String(8))
    started_at: Mapped[datetime] = _at()
    seconds: Mapped[float] = mapped_column(Float)
    data: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)  # load.Report.data


class AwningEvent(Base):
    """Confirmations, confidence changes, interruptions, calibrations and weather warnings."""

    __tablename__ = "awning_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    at: Mapped[datetime] = _at(index=True)
    awning: Mapped[str | None] = mapped_column(String(16), nullable=True)  # None: both
    kind: Mapped[str] = mapped_column(String(24))
    data: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    user_id: Mapped[uuid.UUID | None] = _user()


class AwningCycle(Base):
    """One measured full travel from a supervised calibration."""

    __tablename__ = "awning_calibration_cycles"
    rest = None  # timedelta since the last run in this direction. Not stored: cycles_of works it out from the movements

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    awning: Mapped[str] = mapped_column(String(16), index=True)
    session_id: Mapped[str] = mapped_column(String(36))
    direction: Mapped[str] = mapped_column(String(8))
    seconds: Mapped[float] = mapped_column(Float)
    parts: Mapped[int] = mapped_column(Integer, default=1)  # pushes of the switch. 1: one continuous movement
    choice: Mapped[str] = mapped_column(String(8), default="auto")  # auto, use, exclude: what a person decided. Never deleted
    at: Mapped[datetime] = _at()
    user_id: Mapped[uuid.UUID | None] = _user()


class AwningProfile(Base):
    """A travel time in use, or one that was used before (active false)."""

    __tablename__ = "awning_profiles"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    awning: Mapped[str] = mapped_column(String(16), index=True)
    direction: Mapped[str] = mapped_column(String(8))
    seconds: Mapped[float] = mapped_column(Float)
    samples: Mapped[int] = mapped_column(Integer, default=0)
    spread: Mapped[float] = mapped_column(Float, default=0)
    quality: Mapped[str] = mapped_column(String(16))  # low, medium, high, inconsistent, manual
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)  # cycles it was made from, sessions, method
    created_at: Mapped[datetime] = _at()
    user_id: Mapped[uuid.UUID | None] = _user()


class AwningCommand(Base):
    """Every awning command, allowed or refused. So far they are all practice with simulated motors, or refusals. Never cleaned up."""

    __tablename__ = "awning_commands"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    at: Mapped[datetime] = _at(index=True)
    awning: Mapped[str] = mapped_column(String(16))
    action: Mapped[str] = mapped_column(String(16))
    outcome: Mapped[str] = mapped_column(String(24))
    detail: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    user_id: Mapped[uuid.UUID | None] = _user()
