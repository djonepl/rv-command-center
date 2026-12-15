"""Starlink dish over its local gRPC API (read-only), using starlink-grpc-core.

The dish answers on 192.168.100.1:9200 when the network can route to it (for example
Starlink router in bypass mode, plugged into the RV router's WAN). Location is only
returned after "Allow access on local network" is turned on in the Starlink app.
"""

import asyncio
from typing import Any

from . import AdapterError

DEFAULT_TARGET = "192.168.100.1:9200"


# Sample counter of the dish's history buffer at the last read, so usage is only counted once.
_counter: dict[str, int] = {}


def _history(starlink_grpc, context, target: str) -> dict[str, Any] | None:
    """Power draw and data used since the last read, from the dish's 15-minute history buffer.

    The first read after a start only records where the buffer is, so nothing is counted twice.
    Older firmware without history (or any error here) just leaves these out.
    """
    start = _counter.get(target)
    try:
        stats = starlink_grpc.history_stats(-1, start=start, context=context)
    except Exception:  # optional data; status still counts
        return None
    general = stats[0] or {}
    usage = stats[5] if len(stats) > 5 else {}
    power = stats[6] if len(stats) > 6 else {}
    end = general.get("end_counter")
    if isinstance(end, int):
        _counter[target] = end
    out = {"latest_power": power.get("latest_power"), "mean_power": power.get("mean_power"),
           "samples": general.get("samples")}
    if start is not None:
        out["download_bytes"] = usage.get("download_usage")
        out["upload_bytes"] = usage.get("upload_usage")
    return out


def _read(target: str, want_location: bool) -> dict[str, Any]:
    import starlink_grpc  # imported lazily: grpc is heavy and only needed when Starlink is used

    context = starlink_grpc.ChannelContext(target=target)
    try:
        status, obstruction, alerts, *_ = starlink_grpc.status_data(context)
        location = starlink_grpc.location_data(context) if want_location else None
        history = _history(starlink_grpc, context, target)
    except starlink_grpc.GrpcError as exc:
        text = str(exc)
        if "failed to connect" in text or "UNAVAILABLE" in text:
            raise AdapterError(f"Starlink dish not reachable at {target}. Check that the RV network can reach it.") from exc
        raise AdapterError(f"Starlink: {text[:200]}") from exc
    finally:
        context.close()
    return {"status": dict(status), "obstruction": dict(obstruction), "alerts": dict(alerts),
            "location": dict(location) if location else None, "history": history}


async def read(target: str = DEFAULT_TARGET, want_location: bool = True, timeout: float = 15) -> dict[str, Any]:
    try:
        return await asyncio.wait_for(asyncio.to_thread(_read, target, want_location), timeout)
    except TimeoutError as exc:
        raise AdapterError(f"Starlink dish at {target} did not answer in time.") from exc


def summarize(raw: dict[str, Any]) -> dict[str, Any]:
    """Raw dish data -> the starlink.status value shown on the card."""
    s, o, a = raw.get("status") or {}, raw.get("obstruction") or {}, raw.get("alerts") or {}
    h = raw.get("history") or {}
    active_alerts = sorted(k.removeprefix("alert_") for k, v in a.items() if v is True)

    def num(v):
        return v if isinstance(v, (int, float)) and v == v else None  # drop NaN

    def rnd(v, n=1):
        return round(v, n) if num(v) is not None else None

    down, up = num(s.get("downlink_throughput_bps")), num(s.get("uplink_throughput_bps"))
    power = num(h.get("mean_power")) if num(h.get("mean_power")) is not None else num(h.get("latest_power"))
    return {
        "state": s.get("state"),
        "connected": s.get("state") == "CONNECTED",
        "latency_ms": round(num(s.get("pop_ping_latency_ms")), 1) if num(s.get("pop_ping_latency_ms")) is not None else None,
        "drop_rate": num(s.get("pop_ping_drop_rate")),
        "down_mbps": round(down / 1e6, 1) if down is not None else None,
        "up_mbps": round(up / 1e6, 1) if up is not None else None,
        "obstructed_pct": round(num(s.get("fraction_obstructed")) * 100, 1) if num(s.get("fraction_obstructed")) is not None else None,
        "currently_obstructed": s.get("currently_obstructed"),
        "uptime_s": s.get("uptime"),
        "software_version": s.get("software_version"),
        "gps_sats": s.get("gps_sats"),
        "alerts": active_alerts,
        "update_pending": bool(s.get("software_update_reboot_ready")),
        "obstruction_interval_s": num(o.get("obstruction_interval")) if o else None,
        "obstruction_duration_s": rnd(s.get("obstruction_duration")),
        "hardware_version": s.get("hardware_version"),
        "azimuth_deg": rnd(s.get("direction_azimuth"), 0),
        "elevation_deg": rnd(s.get("direction_elevation"), 0),
        "gps_ready": s.get("gps_ready"),
        "snr_ok": s.get("is_snr_above_noise_floor"),
        "power_w": rnd(power),
        # Data since the last read (None on the first read after a start).
        "download_mb": rnd(h["download_bytes"] / 1e6, 2) if num(h.get("download_bytes")) is not None else None,
        "upload_mb": rnd(h["upload_bytes"] / 1e6, 2) if num(h.get("upload_bytes")) is not None else None,
    }


def location_of(raw: dict[str, Any]) -> dict[str, float] | None:
    loc = raw.get("location") or {}
    lat, lon = loc.get("latitude"), loc.get("longitude")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
        return {"latitude": lat, "longitude": lon, "altitude": loc.get("altitude")}
    return None
