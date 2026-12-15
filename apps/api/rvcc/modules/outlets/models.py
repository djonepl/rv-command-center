"""Smart outlets: countdown timers and schedule run records (both run on the RV Central server).

Outlet and device definitions live in the module's settings (JSON), not in tables. Outlet states
come from the shared Home Assistant cache; nothing about a plug's state is stored here.
"""

import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.db import Base


class OutletTimer(Base):
    """"Turn off in 2 hours": one countdown for one outlet, carried out by the server even if no screen is open."""

    __tablename__ = "outlets_timers"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    outlet_key: Mapped[str] = mapped_column(String(32), index=True)
    action: Mapped[str] = mapped_column(String(8))  # on / off
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    # pending, done, failed, cancelled, expired (the server was down too long past due_at)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    result: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OutletRun(Base):
    """When a schedule (or a checklist auto-off for one travel cycle) last ran, so it runs once per day or cycle."""

    __tablename__ = "outlets_runs"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)  # schedule:<id> or checklist:<cycle id>
    last_run_on: Mapped[date | None] = mapped_column(Date, nullable=True)  # local date of the last run
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_result: Mapped[str | None] = mapped_column(String(300), nullable=True)
