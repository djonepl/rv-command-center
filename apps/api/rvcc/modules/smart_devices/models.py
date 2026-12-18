"""Smart device tables: the devices (configuration and runtime state), their events and climate samples."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base


class SmartDevice(Base):
    """One physical device: a type, its Home Assistant entities by role, and how RV Central shows it.

    config is validated by DeviceSettings (thresholds, alerts, announcements, display options).
    runtime is written by RV Central only when something changes (leak/contact transitions, last known
    readings), never on every refresh.
    """

    __tablename__ = "smart_devices"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    room: Mapped[str] = mapped_column(String(40), default="")
    device_type: Mapped[str] = mapped_column(String(24))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    position: Mapped[int] = mapped_column(Integer, default=100)
    manufacturer: Mapped[str] = mapped_column(String(40), default="")
    model: Mapped[str] = mapped_column(String(60), default="")
    integration: Mapped[str] = mapped_column(String(40), default="")
    ha_device_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entities: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    config: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    floorplan: Mapped[dict[str, Any] | None] = mapped_column(JsonType, nullable=True)
    runtime: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SmartEvent(Base):
    """A leak (wet .. dry) or an opening (open .. closed). ended_at is empty while it lasts."""

    __tablename__ = "smart_events"
    __table_args__ = (Index("ix_smart_events_device_started", "device_id", "started_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("smart_devices.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))  # leak, open
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # How the event was confirmed over: dry / closed. Offline gaps never end an event.
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)


class SmartSample(Base):
    """A temperature (°C) or humidity (%) reading, written when the value changes (at most once a minute)."""

    __tablename__ = "smart_samples"

    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("smart_devices.id", ondelete="CASCADE"), primary_key=True)
    metric: Mapped[str] = mapped_column(String(16), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    value: Mapped[float] = mapped_column(Float)
