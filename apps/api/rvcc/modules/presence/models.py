"""Household presence: who is followed by which phones, how things stand, and what happened."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base


class PresencePerson(Base):
    __tablename__ = "presence_people"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(80))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True, unique=True)
    # enabled: decides about Home and Away. optional: at home counts as Home, absence is never waited for. off: not followed.
    mode: Mapped[str] = mapped_column(String(16), default="enabled")
    private: Mapped[bool] = mapped_column(Boolean, default=False)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PresenceDevice(Base):
    __tablename__ = "presence_devices"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("presence_people.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    macs: Mapped[list[str]] = mapped_column(JsonType, default=list)  # one per Wi-Fi name, because of private addresses
    tracker: Mapped[str | None] = mapped_column(String(255), nullable=True)  # a Home Assistant device_tracker
    counts: Mapped[bool] = mapped_column(Boolean, default=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    # What detect.py knows
    state: Mapped[str] = mapped_column(String(16), default="unknown")  # home, away, unknown
    seen_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    link: Mapped[str | None] = mapped_column(String(16), nullable=True)  # where it was last connected: unifi or router
    arrived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    departed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hostname: Mapped[str | None] = mapped_column(String(80), nullable=True)
    new_mac: Mapped[str | None] = mapped_column(String(17), nullable=True)  # recognised by its name, waits for an admin


class PresenceState(Base):
    """One row (id 1)."""

    __tablename__ = "presence_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    state: Mapped[str] = mapped_column(String(16), default="unset")  # home, away, unknown, unset
    since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # ok/bad: since when each source works or doesn't; settled: the last sure Home or Away; left_at, override, assess, welcome, pet
    data: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)


class PresenceEvent(Base):
    __tablename__ = "presence_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    kind: Mapped[str] = mapped_column(String(24))  # arrived, left, home, away, unknown, override, departure, welcome, pet
    person_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("presence_people.id", ondelete="CASCADE"), nullable=True)
    text: Mapped[str] = mapped_column(Text)
    detail: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
