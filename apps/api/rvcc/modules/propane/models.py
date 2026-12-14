"""Propane history: one sample per tank every few minutes, kept for months (not just HA's 10 days)."""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.db import Base


class PropaneSample(Base):
    __tablename__ = "propane_samples"
    __table_args__ = (Index("ix_propane_samples_tank_at", "tank_key", "at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tank_key: Mapped[str] = mapped_column(String(24))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    percent: Mapped[float] = mapped_column(Float)
    lb: Mapped[float] = mapped_column(Float)
    height_in: Mapped[float | None] = mapped_column(Float, nullable=True)
    temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    battery: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="live")  # live, or import (from HA history)
