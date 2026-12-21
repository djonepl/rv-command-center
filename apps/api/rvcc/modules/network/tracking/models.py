"""Tables for WAN accounting and per-device traffic, imported from the network archive (the independent
collector's SQLite database, read-only).

All timestamps are UTC. Byte counters and totals are 64-bit (BIGINT).

WAN (authoritative internet consumption)
  net_wan_state    last accepted counter sample per router interface (the baseline for the next delta)
  net_wan_samples  every accepted sample with its delta and throughput (raw, kept 7 days by default)
  net_wan_hourly   bytes per interface per UTC hour (kept 12 months by default)
  net_wan_daily    bytes per interface per local day, rebuilt from hourly while hourly exists (kept forever)

Devices (estimated, BandwidthD on br-lan, may include local transfers)
  net_devices           one row per device (MAC address), with the household's names and assignments
  net_ip_history        which MAC held which IP, and when (first seen / last seen)
  net_device_intervals  BandwidthD intervals, unique per router + IP + interval time (kept 30 days)
  net_device_hourly     bytes per device (or unattributed IP) per UTC hour, rebuilt from intervals
  net_device_daily      bytes per device per local day, rebuilt from hourly

net_collector_status     health and counters: wan, devices (imports), archive (availability), sync
net_archive_checkpoints  how far each archive table has been imported
net_usage_zones          the RV's time zone over time (days, months and cycles follow it)
net_data_plans        Starlink and Cellular plans (allowance, billing cycle day, costs, thresholds)
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint, func)
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base


class WanState(Base):
    __tablename__ = "net_wan_state"

    router_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    interface: Mapped[str] = mapped_column(String(32), primary_key=True)
    boot_id: Mapped[str] = mapped_column(String(64))
    sample_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    rx_bytes: Mapped[int] = mapped_column(BigInteger)
    tx_bytes: Mapped[int] = mapped_column(BigInteger)
    rx_errors: Mapped[int] = mapped_column(BigInteger, default=0)
    tx_errors: Mapped[int] = mapped_column(BigInteger, default=0)
    state: Mapped[str] = mapped_column(String(16), default="unknown")
    rx_bps: Mapped[float | None] = mapped_column(Float, nullable=True)
    tx_bps: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class WanSample(Base):
    __tablename__ = "net_wan_samples"
    __table_args__ = (UniqueConstraint("router_id", "interface", "sample_ts", name="uq_net_wan_samples_sample"),
                      Index("ix_net_wan_samples_ts", "sample_ts"))

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    router_id: Mapped[str] = mapped_column(String(64))
    interface: Mapped[str] = mapped_column(String(32))
    sample_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    boot_id: Mapped[str] = mapped_column(String(64))
    rx_bytes: Mapped[int] = mapped_column(BigInteger)
    tx_bytes: Mapped[int] = mapped_column(BigInteger)
    delta_rx: Mapped[int] = mapped_column(BigInteger, default=0)
    delta_tx: Mapped[int] = mapped_column(BigInteger, default=0)
    elapsed_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    rx_bps: Mapped[float | None] = mapped_column(Float, nullable=True)
    tx_bps: Mapped[float | None] = mapped_column(Float, nullable=True)
    state: Mapped[str] = mapped_column(String(16), default="unknown")
    # baseline | normal | reboot | reset | glitch
    kind: Mapped[str] = mapped_column(String(16))


class CoverageHourly(Base):
    """Seconds of each UTC hour the WAN counters were being sampled (gaps over 10 minutes don't count),
    so averages and projections use monitored time, not calendar time."""

    __tablename__ = "net_coverage_hourly"

    router_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    covered_s: Mapped[float] = mapped_column(Float, default=0)


class WanChange(Base):
    """A change of the internet connection in use (from the router's live status)."""

    __tablename__ = "net_wan_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    from_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    from_provider: Mapped[str | None] = mapped_column(String(16), nullable=True)  # starlink | cellular | other
    to_name: Mapped[str | None] = mapped_column(String(60), nullable=True)  # None = no connection
    to_provider: Mapped[str | None] = mapped_column(String(16), nullable=True)
    kind: Mapped[str] = mapped_column(String(16))  # automatic | manual | start | unknown
    reason: Mapped[str] = mapped_column(String(200), default="")
    carrier: Mapped[str | None] = mapped_column(String(40), nullable=True)


class WanHourly(Base):
    __tablename__ = "net_wan_hourly"
    __table_args__ = (Index("ix_net_wan_hourly_hour", "hour"),)

    router_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    interface: Mapped[str] = mapped_column(String(32), primary_key=True)
    hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    rx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    tx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    seconds: Mapped[float] = mapped_column(Float, default=0)  # time covered, for average throughput
    max_rx_bps: Mapped[float] = mapped_column(Float, default=0)
    max_tx_bps: Mapped[float] = mapped_column(Float, default=0)


class WanDaily(Base):
    __tablename__ = "net_wan_daily"
    __table_args__ = (Index("ix_net_wan_daily_day", "day"),)

    router_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    interface: Mapped[str] = mapped_column(String(32), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    rx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    tx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    tz: Mapped[str] = mapped_column(String(64))


class NetDevice(Base):
    __tablename__ = "net_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    mac: Mapped[str | None] = mapped_column(String(17), unique=True, nullable=True)
    name: Mapped[str | None] = mapped_column(String(80), nullable=True)  # the household's own name
    hostname: Mapped[str | None] = mapped_column(String(80), nullable=True)  # last DHCP hostname
    router_name: Mapped[str | None] = mapped_column(String(80), nullable=True)  # GL.iNet client alias
    icon: Mapped[str | None] = mapped_column(String(32), nullable=True)
    category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)
    group_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    merged_into_id: Mapped[int | None] = mapped_column(ForeignKey("net_devices.id", ondelete="SET NULL"), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    last_ip: Mapped[str | None] = mapped_column(String(15), nullable=True)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Last time a source that knows (neighbor table, GL.iNet client list) said it was connected.
    online_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    online_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Presence. Kept apart on purpose: identities (DHCP leases, neighbor caches) are polled every minute
    # and say nothing about whether a device is really there; traffic and the router's client list do.
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # newest interval with traffic
    last_identity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # newest identity sighting
    router_online: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # the router's client list, last poll
    router_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # last listed online
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IpHistory(Base):
    __tablename__ = "net_ip_history"
    __table_args__ = (Index("ix_net_ip_history_ip", "router_id", "ip", "first_seen"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    router_id: Mapped[str] = mapped_column(String(64))
    ip: Mapped[str] = mapped_column(String(15))
    mac: Mapped[str] = mapped_column(String(17))
    device_id: Mapped[int] = mapped_column(ForeignKey("net_devices.id", ondelete="CASCADE"), index=True)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(16))  # dhcp | neighbor | glinet


class DeviceInterval(Base):
    """One BandwidthD interval for one IP. Not a counter: bytes are the traffic in that interval."""

    __tablename__ = "net_device_intervals"
    __table_args__ = (UniqueConstraint("router_id", "ip", "interval_ts", name="uq_net_device_intervals_interval"),
                      Index("ix_net_device_intervals_ts", "interval_ts"),
                      Index("ix_net_device_intervals_device", "device_id", "interval_ts"))

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    router_id: Mapped[str] = mapped_column(String(64))
    ip: Mapped[str] = mapped_column(String(15))
    interval_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sent_bytes: Mapped[int] = mapped_column(BigInteger)  # upload
    received_bytes: Mapped[int] = mapped_column(BigInteger)  # download
    device_id: Mapped[int | None] = mapped_column(ForeignKey("net_devices.id", ondelete="SET NULL"), nullable=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DeviceHourly(Base):
    __tablename__ = "net_device_hourly"
    __table_args__ = (Index("ix_net_device_hourly_hour", "hour"),)

    router_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    device_key: Mapped[str] = mapped_column(String(40), primary_key=True)  # d:<id> or ip:<address>
    device_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(15), nullable=True)
    rx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    tx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    intervals: Mapped[int] = mapped_column(Integer, default=0)


class DeviceDaily(Base):
    __tablename__ = "net_device_daily"
    __table_args__ = (Index("ix_net_device_daily_day", "day"),)

    router_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    device_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    device_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(15), nullable=True)
    rx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    tx_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    tz: Mapped[str] = mapped_column(String(64))


class CollectorStatus(Base):
    __tablename__ = "net_collector_status"

    router_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source: Mapped[str] = mapped_column(String(16), primary_key=True)  # wan | devices | archive | sync
    state: Mapped[str] = mapped_column(String(16), default="starting")  # ok | error | not_configured | disabled
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    runs: Mapped[int] = mapped_column(BigInteger, default=0)
    imported: Mapped[int] = mapped_column(BigInteger, default=0)
    duplicates: Mapped[int] = mapped_column(BigInteger, default=0)
    malformed: Mapped[int] = mapped_column(BigInteger, default=0)
    stale_skipped: Mapped[int] = mapped_column(BigInteger, default=0)
    missing_intervals: Mapped[int] = mapped_column(BigInteger, default=0)
    latest_interval_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_raw: Mapped[str | None] = mapped_column(Text, nullable=True)
    meta: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    refresh_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ArchiveCheckpoint(Base):
    """How far each archive table has been imported. Updated in the same transaction as the rows it
    covers, so an import interrupted at any point resumes without gaps or repeats."""

    __tablename__ = "net_archive_checkpoints"

    router_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    stream: Mapped[str] = mapped_column(String(16), primary_key=True)  # wan (ts) | traffic_ts (interval ts) | identities (last_seen)
    position: Mapped[int] = mapped_column(BigInteger, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class UsageZone(Base):
    """The reporting time zone from `effective_from` on (UTC, floored to the hour). The first row starts at
    1970: everything before the first change is in that zone. Rows are only ever appended."""

    __tablename__ = "net_usage_zones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), unique=True)
    tz: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(24))  # location | setting | default
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DataPlan(Base):
    __tablename__ = "net_data_plans"

    provider: Mapped[str] = mapped_column(String(16), primary_key=True)  # starlink | cellular
    display_name: Mapped[str] = mapped_column(String(60))
    cycle_day: Mapped[int] = mapped_column(Integer, default=1)
    allowance_gb: Mapped[float | None] = mapped_column(Float, nullable=True)
    unlimited: Mapped[bool] = mapped_column(Boolean, default=True)
    warn_pcts: Mapped[list[int]] = mapped_column(JsonType, default=lambda: [75, 90, 100])
    monthly_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    overage_cost_per_gb: Mapped[float | None] = mapped_column(Float, nullable=True)
    overage_note: Mapped[str] = mapped_column(String(200), default="")
    daily_alert_gb: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Usage the provider counted before monitoring started, for one billing cycle (the one starting on that date)
    initial_used_gb: Mapped[float | None] = mapped_column(Float, nullable=True)
    initial_used_cycle: Mapped[date | None] = mapped_column(Date, nullable=True)
    billing_tz: Mapped[str] = mapped_column(String(64), default="")  # blank = the RV's time zone
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
