"""Compass tables: level and on/off history, and the floorplan image."""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float, Index, Integer, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.db import Base


class CompassSample(Base):
    """A change of one device's value: a tank level (%), or 1/0 for a switch such as the water pump.

    Rows are written when the value changes, so a level holds until the next row (a stepped chart).
    value is None when Home Assistant reported the entity unavailable: a gap, never 0.
    """

    __tablename__ = "compass_samples"
    __table_args__ = (Index("ix_compass_samples_device_at", "device_key", "at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    device_key: Mapped[str] = mapped_column(String(32))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="live")  # live, or import (from HA history)


class CompassFloorplan(Base):
    """The floorplan image (one row, id 1). Uploaded in settings, replaceable, never part of the code."""

    __tablename__ = "compass_floorplan"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    content_type: Mapped[str] = mapped_column(String(32))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
