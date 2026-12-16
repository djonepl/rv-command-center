import re
import uuid
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import Date, DateTime, Float, ForeignKey, String, Text, Time
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base, TimestampMixin


class Stay(TimestampMixin, Base):
    """A campground or RV park reservation, entered by hand (calendar import comes later)."""

    __tablename__ = "res_stays"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(160))
    site: Mapped[str | None] = mapped_column(String(60), nullable=True)
    address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Optional: where the campground is, for the trip map (typed, or found from the address).
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    arrival_date: Mapped[date] = mapped_column(Date, index=True)
    departure_date: Mapped[date] = mapped_column(Date, index=True)
    check_in_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    check_out_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    timezone: Mapped[str] = mapped_column(String(64))  # IANA name of the campground, e.g. America/Denver
    hookups: Mapped[list[str]] = mapped_column(JsonType, default=list)  # subset of HOOKUPS, e.g. ["Power", "Water"]
    confirmation: Mapped[str | None] = mapped_column(String(80), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    extra: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


HOOKUPS = ("Power", "Water", "Sewer")


def normalize_hookups(values: list) -> list[str]:
    """Any older free-text hookups -> the Power / Water / Sewer switches, in that order.

    Amperage ("30A", "50 amp"), "electric" and "power" count as Power; "full hookup" means all three.
    Anything else (cable, Wi-Fi) is dropped: the form only offers the three switches.
    """
    have: set[str] = set()
    for v in values or []:
        t = str(v).strip().lower()
        if not t:
            continue
        if "full" in t:
            have.update(HOOKUPS)
        if any(k in t for k in ("power", "electric", "amp")) or re.fullmatch(r"\d{2,3}\s*a", t):
            have.add("Power")
        if "water" in t and "waste" not in t:
            have.add("Water")
        if "sewer" in t or "dump" in t:
            have.add("Sewer")
    return [h for h in HOOKUPS if h in have]
