"""Notifications: what was worth telling somebody, how it went to each phone, and who gets what."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base


class Recipient(Base):
    """A person (or a shared phone) with their devices and their own preferences."""

    __tablename__ = "notifications_recipients"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="CASCADE"), nullable=True, unique=True)
    name: Mapped[str] = mapped_column(String(80))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    push: Mapped[bool] = mapped_column(Boolean, default=True)
    in_app: Mapped[bool] = mapped_column(Boolean, default=True)
    # [{"service": "mobile_app_...", "name", "platform", "enabled", "critical_alerts"}]
    devices: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, default=list)
    # category -> lowest priority that is sent, or "off". Missing = the household's setting.
    categories: Mapped[dict[str, str]] = mapped_column(JsonType, default=dict)
    quiet_hours: Mapped[bool] = mapped_column(Boolean, default=False)
    quiet_start: Mapped[str] = mapped_column(String(5), default="22:00")
    quiet_end: Mapped[str] = mapped_column(String(5), default="07:00")
    quiet_allow: Mapped[str] = mapped_column(String(16), default="urgent")  # urgent (and critical), critical, none
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Item(Base):
    """One notification. While it is active it can repeat; the same key is never active twice.

    state: active, then resolved (the reason is over), expired (nobody confirmed it any more) or superseded
    (a newer one of its group took over).
    """

    __tablename__ = "notifications_items"
    __table_args__ = (Index("uq_notifications_items_active", "key", unique=True, postgresql_where=text("state = 'active'")),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(200), index=True)
    group_key: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(16))  # module, alert, recovery, test
    module: Mapped[str] = mapped_column(String(64))
    category: Mapped[str] = mapped_column(String(32))
    event_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    alert_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True, index=True)
    severity: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)  # the plain words, always complete by themselves
    values: Mapped[dict[str, str]] = mapped_column(JsonType, default=dict)
    written: Mapped[dict[str, str]] = mapped_column(JsonType, default=dict)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)  # what was sent, in Atlas's words if he had some
    url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    state: Mapped[str] = mapped_column(String(16), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    repeat_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ack_stops: Mapped[bool] = mapped_column(Boolean, default=True)
    next_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)  # when it goes out (again)
    last_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rounds: Mapped[int] = mapped_column(Integer, default=0)
    suppressed: Mapped[int] = mapped_column(Integer, default=0)  # duplicates that were not sent
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)


class Delivery(Base):
    """One attempt to reach one phone, the speakers or the screens.

    status: queued, sending, accepted, failed, skipped, cancelled, expired. For a phone "accepted" means Home
    Assistant took the request. Only opened_at (somebody tapped it) shows that it arrived.
    """

    __tablename__ = "notifications_deliveries"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("notifications_items.id", ondelete="CASCADE"), index=True)
    round: Mapped[int] = mapped_column(Integer, default=1)
    kind: Mapped[str] = mapped_column(String(16), default="message")  # message, clear (take it off the phone)
    channel: Mapped[str] = mapped_column(String(16))  # push, speech, in_app
    recipient_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    recipient_name: Mapped[str] = mapped_column(String(80), default="")
    device: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    severity: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), index=True)
    detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    offline: Mapped[bool] = mapped_column(Boolean, default=False)  # accepted while the RV had no internet
    fallback: Mapped[bool] = mapped_column(Boolean, default=False)  # spoken because a phone could not be reached
    spoken_ids: Mapped[list[str]] = mapped_column(JsonType, default=list)  # announcements_deliveries rows
