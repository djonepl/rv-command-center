"""gpsd client (read-only): one position fix over gpsd's JSON protocol (TCP, default port 2947).

Used for the GL-X3000's built-in GNSS: the router runs gpsd on its modem's NMEA output
(see docs/CONTROL-CENTER.md). Any other gpsd on the network works the same way.
"""

import asyncio
import json
import math

from . import AdapterError

DEFAULT_PORT = 2947


def parse_target(target: str) -> tuple[str, int]:
    host, _, port = target.strip().rpartition(":")
    if not host:  # no port given
        return target.strip(), DEFAULT_PORT
    return host, int(port)


def fix_from_tpv(tpv: dict) -> dict | None:
    """A gpsd TPV report -> {latitude, longitude, ...} when it has a 2D or 3D fix, else None."""
    if tpv.get("class") != "TPV" or int(tpv.get("mode", 0)) < 2:
        return None
    lat, lon = tpv.get("lat"), tpv.get("lon")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None
    speed = tpv.get("speed")  # m/s
    err = [tpv.get(k) for k in ("epx", "epy") if isinstance(tpv.get(k), (int, float))]
    return {
        "latitude": lat, "longitude": lon,
        "altitude": tpv.get("altMSL", tpv.get("alt")),
        "speed_kph": round(speed * 3.6, 1) if isinstance(speed, (int, float)) else None,
        "heading": tpv.get("track"),
        "accuracy_m": round(math.hypot(*err), 1) if len(err) == 2 else None,
        "time": tpv.get("time"),
        "mode": int(tpv["mode"]),
    }


async def read_fix(target: str, timeout: float = 10.0) -> dict:
    """Connect, ask gpsd to stream JSON, return the first fix. Raises AdapterError without one."""
    host, port = parse_target(target)
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=5)
    except (OSError, TimeoutError) as exc:
        raise AdapterError(f"gpsd not reachable at {host}:{port}. Is gpsd running and listening on the network?") from exc
    saw_tpv = False
    try:
        writer.write(b'?WATCH={"enable":true,"json":true};\n')
        await writer.drain()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while (left := deadline - loop.time()) > 0:
            line = await asyncio.wait_for(reader.readline(), timeout=left)
            if not line:
                break
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("class") == "TPV":
                saw_tpv = True
                fix = fix_from_tpv(msg)
                if fix:
                    return fix
    except TimeoutError:
        pass
    finally:
        writer.close()
    if saw_tpv:
        raise AdapterError("gpsd is running but has no position fix yet (antenna, or still searching for satellites).")
    raise AdapterError("gpsd answered but sent no position reports. Check that it is reading the modem's GPS.")
