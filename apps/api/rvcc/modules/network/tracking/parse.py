"""Validate what the network archive stored (router payloads, BandwidthD rows, identities).

Everything from the router is treated as untrusted: unknown fields are ignored, values outside sane
ranges are dropped (and counted as malformed), and text is reduced to a small safe character set.
"""

import ipaddress
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

INT64_MAX = 2**63 - 1
# Router timestamps outside this window are clock garbage (2020-01-01 .. 2100-01-01).
TS_MIN, TS_MAX = 1_577_836_800, 4_102_444_800
# One BandwidthD interval (about 201 s) can't carry more than this for one host (10 Gbit/s for 10 min).
MAX_INTERVAL_BYTES = 10_000_000_000 // 8 * 600
IFACE_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,32}$")
BOOT_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
MAC_RE = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")
HOST_SAFE = re.compile(r"[^A-Za-z0-9 ._()'-]")
STATES = {"up", "down", "unknown", "dormant", "lowerlayerdown", "notpresent", "testing"}


class ParseError(ValueError):
    pass


def ts_of(v) -> datetime | None:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    if not TS_MIN <= n <= TS_MAX:
        return None
    return datetime.fromtimestamp(n, UTC)


def _count(v) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, str) and v.isdigit():
        v = int(v)
    if not isinstance(v, int) or v < 0 or v > INT64_MAX:
        return None
    return v


@dataclass
class IfaceSample:
    name: str
    rx_bytes: int
    tx_bytes: int
    rx_errors: int
    tx_errors: int
    state: str


@dataclass
class WanPayload:
    ts: datetime
    boot_id: str
    uptime: float | None
    interfaces: dict[str, IfaceSample]
    skipped: list[str] = field(default_factory=list)


def parse_wan(text: str) -> WanPayload:
    """The JSON the collector key returns with no command."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise ParseError(f"not JSON: {exc}") from None
    if not isinstance(data, dict):
        raise ParseError("expected a JSON object")
    ts = ts_of(data.get("timestamp"))
    if ts is None:
        raise ParseError("missing or invalid timestamp")
    boot = data.get("boot_id")
    if not isinstance(boot, str) or not BOOT_RE.match(boot):
        raise ParseError("missing or invalid boot_id")
    up = data.get("uptime")
    uptime = float(up) if isinstance(up, (int, float)) and not isinstance(up, bool) and 0 <= up < 1e10 else None
    ifaces = data.get("interfaces")
    if not isinstance(ifaces, dict):
        raise ParseError("missing interfaces")
    out: dict[str, IfaceSample] = {}
    skipped: list[str] = []
    for name, v in ifaces.items():
        if not isinstance(name, str) or not IFACE_RE.match(name) or not isinstance(v, dict):
            skipped.append(str(name)[:32])
            continue
        rx, tx = _count(v.get("rx_bytes")), _count(v.get("tx_bytes"))
        if rx is None or tx is None:
            skipped.append(name)
            continue
        state = str(v.get("state", "unknown")).lower()
        out[name] = IfaceSample(name, rx, tx, _count(v.get("rx_errors")) or 0, _count(v.get("tx_errors")) or 0,
                                state if state in STATES else "unknown")
    return WanPayload(ts, boot, uptime, out, skipped)


def clean_ip(v: str) -> str | None:
    try:
        ip = ipaddress.ip_address(v)
    except ValueError:
        return None
    if ip.version != 4 or ip.is_multicast or ip.is_unspecified or ip.is_loopback or str(ip) == "255.255.255.255":
        return None
    return str(ip)


def clean_mac(v: str) -> str | None:
    m = v.strip().lower().replace("-", ":")
    if not MAC_RE.match(m) or m in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
        return None
    if int(m[:2], 16) & 1:  # multicast / broadcast addresses are never a device
        return None
    return m


def clean_hostname(v: str) -> str | None:
    """"*" (and empty) means the device sent no name."""
    v = v.strip()
    if not v or v == "*":
        return None
    v = HOST_SAFE.sub("", v)[:63].strip()
    return v or None


@dataclass
class Interval:
    ip: str
    ts: datetime
    sent: int  # upload
    received: int  # download


def clean_interval(ts, ip, sent, received) -> Interval | None:
    """One archive traffic row (a BandwidthD interval), validated. None = malformed."""
    t, addr = ts_of(ts), clean_ip(str(ip or ""))
    s, r = _count(sent), _count(received)
    if t is None or addr is None or s is None or r is None or s > MAX_INTERVAL_BYTES or r > MAX_INTERVAL_BYTES:
        return None
    return Interval(addr, t, s, r)


@dataclass
class Identity:
    ip: str
    mac: str
    name: str | None
    source: str
    first_seen: datetime
    last_seen: datetime


def clean_identity(ip, mac, name, source, first_seen, last_seen) -> Identity | None:
    """One archive identities row (DHCP lease, neighbor entry, ...), validated. None = malformed."""
    addr, m = clean_ip(str(ip or "")), clean_mac(str(mac or ""))
    f, last = ts_of(first_seen), ts_of(last_seen)
    if addr is None or m is None or f is None or last is None:
        return None
    src = re.sub(r"[^a-z0-9_-]", "", str(source or "").lower())[:16] or "archive"
    return Identity(addr, m, clean_hostname(str(name or "")), src, min(f, last), max(f, last))


def sanitize_raw(text: str, limit: int = 20_000) -> str:
    """Raw output for the diagnostics page: printable ASCII only, MAC addresses partly masked, capped."""
    text = re.sub(r"[^\x20-\x7e\n]", "?", text[:limit])
    return re.sub(r"\b([0-9a-fA-F]{2}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}):[0-9a-fA-F]{2}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\b",
                  r"\1:••:••:••", text)
