"""TBB Power history: one row per device every sample_seconds, kept for months (HA keeps 10 days)."""

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base


class TBBSample(Base):
    """Live measurements of one device at one time. A measurement that was not current is left out
    of `values` (never stored as 0). `units` holds the Home Assistant unit of each stored value."""

    __tablename__ = "tbb_samples"
    __table_args__ = (Index("ix_tbb_samples_device_at", "device_key", "at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    device_key: Mapped[str] = mapped_column(String(24))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    values: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    units: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    source: Mapped[str] = mapped_column(String(16), default="live")  # live, or import (from HA history)
