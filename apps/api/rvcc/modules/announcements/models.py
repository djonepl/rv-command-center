"""Announcements: the delivery queue and history, and the state that keeps announcements from repeating.

Destinations, filters and templates live in the module's settings (JSON), not in tables.
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.db import Base


class Delivery(Base):
    """One announcement for one destination. The same row is the queue entry and, once done, the history.

    status: queued -> sending -> accepted | failed; or cancelled (alert cleared or acknowledged first),
    expired (waited too long), skipped (quiet hours, cool-down, destination off). "accepted" means
    Home Assistant accepted the playback request, not that anyone heard it.
    """

    __tablename__ = "announcements_deliveries"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(16))  # alert, repeat, recovery, manual, test
    destination_key: Mapped[str] = mapped_column(String(32), index=True)
    destination_name: Mapped[str] = mapped_column(String(60))
    alert_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True, index=True)
    alert_key: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    severity: Mapped[str] = mapped_column(String(16))
    module: Mapped[str | None] = mapped_column(String(64), nullable=True)
    message: Mapped[str] = mapped_column(Text)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), index=True)
    detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Filled in when it is sent. Empty for rows from before 0.33.0 and for anything that never reached a speaker.
    voice_requested: Mapped[str | None] = mapped_column(String(16), nullable=True)  # the speaker's voice setting
    voice_used: Mapped[str | None] = mapped_column(String(16), nullable=True)
    voice_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)  # why they differ (voices.REASON_TEXT)
    voice_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)  # time to generate the clip
    voice_cached: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Atlas's personality (0.35.0). Empty when the alert's own words are spoken.
    original_message: Mapped[str | None] = mapped_column(Text, nullable=True)  # message before Atlas reworded it
    speech_text: Mapped[str | None] = mapped_column(Text, nullable=True)  # what the voice gets, when names are respelled
    wording_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)  # atlas_activity row, for counting what was used


class AlertState(Base):
    """What was announced for one alert on one destination: the highest severity so far, and repeats.

    An alert.raised event that is delivered twice, or a check that reports the same alert again, finds
    the severity already announced and does nothing. Only an escalation announces again.
    """

    __tablename__ = "announcements_alert_state"

    alert_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    destination_key: Mapped[str] = mapped_column(String(32), primary_key=True)
    alert_key: Mapped[str] = mapped_column(String(160), index=True)
    severity: Mapped[str] = mapped_column(String(16))  # highest severity queued for this destination
    first_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # last time it was queued (first or repeat)
    repeats: Mapped[int] = mapped_column(Integer, default=0)
    recovery_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProcessedEvent(Base):
    """Events already handled (the outbox can deliver an event more than once)."""

    __tablename__ = "announcements_events"

    event_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64))
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

