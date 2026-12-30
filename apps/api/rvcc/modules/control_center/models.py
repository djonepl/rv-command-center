"""Control Center tables: the telemetry store, configurable equipment and dashboard layouts."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base, TimestampMixin


class Equipment(TimestampMixin, Base):
    """A configured piece of equipment or sensor (a tank, a battery, a leak sensor...).

    Nothing about the RV is hardcoded: admins add, edit and remove these in the app.
    """

    __tablename__ = "cc_equipment"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # stable slug, also the telemetry entity id
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(32))  # see schemas.EquipmentKind
    module: Mapped[str] = mapped_column(String(64), index=True)  # owning provider module (power, rv_sensors)
    config: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    # Where a real provider reads it from (e.g. a Home Assistant entity id). Unused by the simulator.
    source_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class LatestReading(Base):
    """The newest value for each telemetry entity (the telemetry contract)."""

    __tablename__ = "cc_readings"

    entity_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    module: Mapped[str] = mapped_column(String(64), index=True)
    source: Mapped[str] = mapped_column(String(64))
    value: Mapped[Any] = mapped_column(JsonType, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    quality: Mapped[str] = mapped_column(String(16), default="good")
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    freshness_seconds: Mapped[int] = mapped_column(Integer, default=300)
    raw: Mapped[Any] = mapped_column(JsonType, nullable=True)


class ReadingHistory(Base):
    """Numeric history for charts (kept for a limited number of days)."""

    __tablename__ = "cc_reading_history"
    __table_args__ = (Index("ix_cc_reading_history_entity_time", "entity_id", "observed_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    entity_id: Mapped[str] = mapped_column(String(100))
    value: Mapped[float] = mapped_column(Float)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Layout(Base):
    """Per-user dashboard card order, hidden cards and full-width cards."""

    __tablename__ = "cc_layouts"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("core_users.id", ondelete="CASCADE"), primary_key=True)
    order: Mapped[list[str]] = mapped_column(JsonType, default=list)
    hidden: Mapped[list[str]] = mapped_column(JsonType, default=list)
    # Cards that span the full width of the dashboard. None = the defaults (see the web app).
    wide: Mapped[list[str] | None] = mapped_column(JsonType, nullable=True)
    # Cards that take half the row, so two sit side by side. None = none.
    half: Mapped[list[str] | None] = mapped_column(JsonType, nullable=True)
    # Phone-only choices (favorite lights, hidden floor plan layers). Never read by the other layouts.
    mobile: Mapped[dict | None] = mapped_column(JsonType, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Alert(Base):
    __tablename__ = "cc_alerts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(160), index=True)  # dedupe key, e.g. "threshold:tank-black"
    severity: Mapped[str] = mapped_column(String(16))  # info, warning, critical
    title: Mapped[str] = mapped_column(String(200))
    detail: Mapped[str] = mapped_column(Text, default="")
    module: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    raised_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
