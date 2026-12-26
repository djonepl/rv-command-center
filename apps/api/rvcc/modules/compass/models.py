"""Compass tables: level and on/off history, and the floorplan image."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, text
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


class CompassEvent(Base):
    """A tank dump or fresh-water refill: logged by hand, or inferred from the level history.

    Inferred events are a best guess from stepped sensors and are always labelled as such; they
    can be dismissed when wrong (kept, so detection does not add them again).
    """

    __tablename__ = "compass_events"
    __table_args__ = (Index("ux_compass_events_inferred", "device_key", "kind", "at", "source", unique=True),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    device_key: Mapped[str] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # dump, refill
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(16))  # inferred, manual
    from_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    to_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    note: Mapped[str] = mapped_column(String(200), default="")
    dismissed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CompassOpenValve(Base):
    """A period in which a grey tank's valve was left open, as marked by hand (there is no valve sensor).

    closed_at is None while it is open. closed_by: "person", "check_out" (the stay ended) or "departure"
    (the RV left the place).
    """

    __tablename__ = "compass_open_valves"
    __table_args__ = (Index("ux_compass_open_valves_open", "device_key", unique=True,
                            postgresql_where=text("closed_at IS NULL")),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    device_key: Mapped[str] = mapped_column(String(32), index=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by: Mapped[str | None] = mapped_column(String(16), nullable=True)
