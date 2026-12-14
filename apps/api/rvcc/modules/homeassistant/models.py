"""Home Assistant tables: the server-side cache of entity states and the connection status."""

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base


class HAEntity(Base):
    """The newest state of one Home Assistant entity, as last read from Home Assistant."""

    __tablename__ = "ha_entities"

    entity_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    domain: Mapped[str] = mapped_column(String(64), index=True)
    state: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attributes: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    friendly_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    device_class: Mapped[str | None] = mapped_column(String(64), nullable=True)
    state_class: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_changed: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_updated: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_reported: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # False once the entity disappears from Home Assistant (renamed or deleted). The row is kept.
    present: Mapped[bool] = mapped_column(Boolean, default=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class HAConnection(Base):
    """One row (id 1): how the last conversations with Home Assistant went."""

    __tablename__ = "ha_connection"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    entity_count: Mapped[int] = mapped_column(Integer, default=0)
    ha_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    location_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
