"""UniFi Network controller (read-only) through the official Integration API and an API key.

Works with a self-hosted Network Application (paths under /integration/v1) and with UniFi OS
consoles (/proxy/network/integration/v1). The key is sent as X-API-KEY. Nothing is changed.
"""

from typing import Any

import httpx

from . import AdapterError

PREFIXES = ("/proxy/network/integration/v1", "/integration/v1")


class UnifiClient:
    def __init__(self, base_url: str, api_key: str, *, verify_tls: bool = False, timeout: float = 10.0,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base = base_url.rstrip("/")
        self._http = httpx.AsyncClient(verify=verify_tls, timeout=timeout, transport=transport,
                                       headers={"X-API-KEY": api_key, "Accept": "application/json"})
        self.prefix: str | None = None

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _get(self, path: str, params: dict | None = None) -> Any:
        try:
            r = await self._http.get(self.base + path, params=params)
        except httpx.HTTPError as exc:
            raise AdapterError(f"UniFi controller not reachable at {self.base} ({exc.__class__.__name__}). "
                               "It is off-site, so it needs the internet connection.") from exc
        if r.status_code in (401, 403):
            raise AdapterError("UniFi controller rejected the API key.")
        if r.status_code == 404:
            raise _NotFound(path)
        if r.status_code >= 400:
            raise AdapterError(f"UniFi controller answered HTTP {r.status_code}.")
        return r.json()

    async def _api(self, path: str, params: dict | None = None) -> Any:
        if self.prefix is None:
            for prefix in PREFIXES:
                try:
                    data = await self._get(prefix + "/sites", {"limit": 200})
                    self.prefix = prefix
                    if path == "/sites":
                        return data
                    break
                except _NotFound:
                    continue
            if self.prefix is None:
                raise AdapterError("This controller has no Integration API. UniFi Network 9.0 or later is needed.")
        return await self._get(self.prefix + path, params)

    async def sites(self) -> list[dict]:
        return _items(await self._api("/sites", {"limit": 200}))

    async def devices(self, site_id: str) -> list[dict]:
        return _items(await self._api(f"/sites/{site_id}/devices", {"limit": 200}))

    async def clients(self, site_id: str) -> list[dict]:
        return _items(await self._api(f"/sites/{site_id}/clients", {"limit": 200}))

    async def device_stats(self, site_id: str, device_id: str) -> dict:
        try:
            return await self._api(f"/sites/{site_id}/devices/{device_id}/statistics/latest") or {}
        except (_NotFound, AdapterError):
            return {}


class _NotFound(AdapterError):
    pass


def _items(body: Any) -> list[dict]:
    if isinstance(body, dict):
        body = body.get("data", [])
    return [i for i in body or [] if isinstance(i, dict)]


def pick_site(sites: list[dict], wanted: str) -> dict:
    if not sites:
        raise AdapterError("The controller has no sites this API key can see.")
    w = (wanted or "").strip().lower()
    for s in sites:
        if w and w in (str(s.get("name", "")).lower(), str(s.get("internalReference", "")).lower(), str(s.get("id", "")).lower()):
            return s
    if w and w != "default":
        raise AdapterError(f"No site named '{wanted}'. Sites: {', '.join(str(s.get('name')) for s in sites)}.")
    return sites[0]


def summarize(devices: list[dict], clients: list[dict], stats: dict[str, dict]) -> dict:
    """Devices + clients -> the unifi.status value. Access points first."""
    per_device: dict[str, int] = {}
    for c in clients:
        uplink = c.get("uplinkDeviceId")
        if uplink:
            per_device[uplink] = per_device.get(uplink, 0) + 1
    out = []
    for d in devices:
        features = d.get("features") or []
        is_ap = "accessPoint" in features or str(d.get("model", "")).upper().startswith("U")
        st = stats.get(d.get("id"), {})
        out.append({
            "id": d.get("id"), "name": d.get("name") or d.get("model") or d.get("macAddress"),
            "model": d.get("model"), "state": str(d.get("state", "UNKNOWN")).lower(),
            "is_ap": is_ap, "clients": per_device.get(d.get("id"), 0),
            "uptime_s": st.get("uptimeSec"), "cpu_pct": st.get("cpuUtilizationPct"),
            "firmware": d.get("firmwareVersion"),
        })
    out.sort(key=lambda x: (not x["is_ap"], str(x["name"])))
    wireless = sum(1 for c in clients if str(c.get("type", "")).upper() == "WIRELESS")
    return {
        "devices": out,
        "clients_total": len(clients),
        "clients_wireless": wireless,
        "aps_online": sum(1 for d in out if d["is_ap"] and d["state"] == "online"),
        "aps_total": sum(1 for d in out if d["is_ap"]),
    }
