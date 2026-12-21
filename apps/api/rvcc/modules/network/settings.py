"""Settings of the network module (also read by the network collector)."""

from typing import Literal

from pydantic import BaseModel, Field, SecretStr


class NetworkSettings(BaseModel):
    provider: Literal["simulated", "glinet"] = Field("simulated", title="Provider")
    wan_names: str = Field("Satellite, Cellular", title="Demo: connection names, in priority order (comma separated)")
    simulate_failover: bool = Field(False, title="Demo: simulate the primary connection failing")
    glinet_url: str = Field("http://192.168.8.1", title="GL.iNet: router address")
    glinet_username: str = Field("root", title="GL.iNet: username")
    glinet_password: SecretStr | None = Field(None, title="GL.iNet: admin password")
    glinet_interfaces: str = Field(
        "wan=Starlink, modem=Cellular, wwan=Wi-Fi repeater",
        title="GL.iNet: interface=name pairs in failover priority order (wan = Ethernet WAN, modem = cellular, "
              "modem_0001_s1 / _s2 = SIM 1 / SIM 2, wwan = Wi-Fi repeater)")
    poll_seconds: int = Field(15, ge=5, le=3600, title="Update every (seconds)")
    probe_targets: str = Field(
        "1.1.1.1:443, 8.8.8.8:443",
        title="Latency check: host:port targets reached through the connection in use (blank = off)")
    router_throughput: bool = Field(True, title="GL.iNet: show current down/up from the router's client traffic")
    allow_priority_change: bool = Field(
        True, title="Let admins change the connection priority from RV Command Center (writes the router's Multi-WAN order)")
    usage_cycle_day: int = Field(1, ge=1, le=28, title="Data usage: billing cycle starts on day")
    usage_limits: str = Field(
        "", title="Data usage: plan limits in GB per cycle, by connection name (e.g. AT&T=100, T-Mobile=50). "
                  "SIMs with a data limit set on the router use that when not listed here")

    # ---- usage tracking (imported read-only from the network archive: WAN counters + BandwidthD) ----
    archive_import: bool = Field(True, title="Usage tracking: import from the network archive (read-only SQLite mount)")
    archive_import_seconds: int = Field(30, ge=10, le=600, title="Usage tracking: import new archive rows every (seconds)")
    starlink_interface: str = Field("eth0", title="Usage tracking: router interface of Starlink")
    cellular_interface: str = Field("rmnet_mhi0", title="Usage tracking: router interface of Cellular")
    info_interfaces: str = Field(
        "br-lan=Internal LAN, br-lan.50.guest=Guest network, tailscale0=Tailscale",
        title="Usage tracking: other interfaces to show (interface=name). Informational only, never added to internet use")
    usage_timezone: str = Field("", title="Usage tracking: fixed time zone for days, months and billing cycles "
                                          "(IANA name; blank = follow the RV's location, recommended while traveling)")
    wan_max_mbps: int = Field(10000, ge=100, le=100000,
                              title="Usage tracking: faster than this between two samples is a counter glitch (Mbps)")
    device_backfill_minutes: int = Field(
        60, ge=0, le=1440, title="Usage tracking: credit a device with traffic on its IP from up to this many minutes "
                                 "before it was first seen there (only if no other device held the IP)")
    bandwidthd_interval_seconds: int = Field(201, ge=30, le=3600, title="Usage tracking: BandwidthD interval (seconds)")
    keep_wan_samples_days: int = Field(7, ge=1, le=90, title="Keep: raw WAN samples (days)")
    keep_device_intervals_days: int = Field(30, ge=3, le=365, title="Keep: detailed device intervals (days)")
    keep_hourly_months: int = Field(12, ge=1, le=60, title="Keep: hourly totals (months)")
    keep_daily_years: int = Field(0, ge=0, le=50, title="Keep: daily totals (years, 0 = forever)")
    alert_failover: bool = Field(True, title="Alert: internet failover (using a backup connection)")
    alert_daily_gb: float = Field(0, ge=0, le=10000, title="Alert: more than this many GB in one day, all connections (0 = off)")
    alert_device_factor: float = Field(
        3, ge=0, le=100, title="Alert: a device uses this many times its usual daily amount today (0 = off)")
    alert_device_min_gb: float = Field(2, ge=0, le=1000, title="Alert: ...and at least this many GB")
    alert_collector_minutes: int = Field(5, ge=0, le=1440, title="Alert: WAN collection or archive import stale after (minutes, 0 = off)")
    alert_stale_minutes: int = Field(30, ge=0, le=1440, title="Alert: device traffic data stale after (minutes, 0 = off)")
