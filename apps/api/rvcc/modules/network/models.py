"""Network: data used per connection, in hourly buckets (UTC). Days, weeks and billing cycles are
summed from these in the viewer's time zone."""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.db import Base


class UsageHour(Base):
    """Bytes one connection carried in one hour.

    conn_key is the configured interface key ("wan", "modem_0001_s1") or "modem:s<slot>" for a SIM
    when cellular is configured as one line. source: sim (the router's per-SIM counter, which its
    own data limit uses), clients (sum of every device's traffic while this link was in use) or demo.
    """

    __tablename__ = "network_usage_hours"

    hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    conn_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    rx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    tx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    total_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    source: Mapped[str] = mapped_column(String(16))
