import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base, TimestampMixin


class TripStop(TimestampMixin, Base):
    """A place the RV stayed: found from GPS (parked long enough), or added by hand."""

    __tablename__ = "trips_stops"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(160))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    arrived_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    departed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # None: still here
    source: Mapped[str] = mapped_column(String(16), default="auto")  # auto, manual, demo
    stay_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("res_stays.id", ondelete="SET NULL"), nullable=True)
    address: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)  # from the place lookup, when known
    notes: Mapped[str] = mapped_column(Text, default="")
    extra: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)


class TrackPoint(Base):
    """A thinned GPS breadcrumb: one point each time the RV has moved a set distance."""

    __tablename__ = "trips_track_points"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    speed_kph: Mapped[float | None] = mapped_column(Float, nullable=True)
