"""Alert rules: custom alerts made by the household, and actions that run when an alert is raised."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base


class AlertRule(Base):
    """One rule. trigger "entity": raise an alert while a Home Assistant entity meets a condition.
    trigger "alert": run the actions whenever another alert of at least min_severity is raised."""

    __tablename__ = "alert_rules"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    trigger: Mapped[str] = mapped_column(String(16), default="entity")  # entity | alert
    severity: Mapped[str] = mapped_column(String(16), default="warning")  # for entity rules; min severity for alert rules
    entity_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    operator: Mapped[str] = mapped_column(String(16), default="above")  # above below equals not_equals unavailable
    value: Mapped[str] = mapped_column(String(120), default="")
    for_minutes: Mapped[float] = mapped_column(Float, default=0)
    modules: Mapped[list[str]] = mapped_column(JsonType, default=list)  # alert trigger: only these modules (empty = all)
    detail: Mapped[str] = mapped_column(Text, default="")
    actions: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, default=list)
    cooldown_minutes: Mapped[int] = mapped_column(Integer, default=10)
    # Runtime state
    condition_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
