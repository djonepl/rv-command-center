"""Email tables: every report (waiting, sent or failed) and since when each schedule has been on."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base


class EmailMessage(Base):
    """One email. The content is built once and kept, so a retry sends exactly the same report."""

    __tablename__ = "email_reports_messages"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(16))  # weekly, stay, test
    # Set for scheduled reports only: makes sure each one is created once. Sending by hand leaves it empty.
    schedule_key: Mapped[str | None] = mapped_column(String(80), nullable=True, unique=True)
    subject: Mapped[str] = mapped_column(String(300))
    html: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    recipients: Mapped[list[str]] = mapped_column(JsonType, default=list)  # as of the last attempt
    status: Mapped[str] = mapped_column(String(16), index=True)  # queued, sent, failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    provider_id: Mapped[str | None] = mapped_column(String(300), nullable=True)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # created, or sent again by hand
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmailSchedule(Base):
    """Since when a scheduled report has been on with its current day and time.

    A report that was due before then is not sent, so turning reports on never mails old ones.
    """

    __tablename__ = "email_reports_schedules"

    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    config: Mapped[str] = mapped_column(String(80))
    active_since: Mapped[datetime] = mapped_column(DateTime(timezone=True))
