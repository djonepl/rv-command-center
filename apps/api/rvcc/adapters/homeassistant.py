"""Home Assistant REST API client.

Uses a long-lived access token sent as "Authorization: Bearer". Reads use GET. The only write is
call_service(), and the Home Assistant module only lets it through for an allow-listed set of
services (see rvcc.modules.homeassistant.ALLOWED_SERVICES); consumer modules validate every
request against their own equipment settings first.

The token is kept inside the client's headers. It is never put in an error message, a URL,
a log line or anything returned to the browser.
"""

import asyncio
from datetime import datetime
from typing import Any

import httpx

from . import AdapterError, AdapterTimeout


class HAClient:
    def __init__(self, base_url: str, token: str, *, timeout: float = 5.0, retries: int = 1,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base = base_url.rstrip("/")
        self.retries = max(0, retries)
        self._http = httpx.AsyncClient(
            timeout=timeout, transport=transport, follow_redirects=False,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )

    async def __aenter__(self) -> "HAClient":
        return self

    async def __aexit__(self, *exc) -> None:
        await self._http.aclose()

    async def _get(self, path: str, params: dict | None = None, *, missing_ok: bool = False) -> Any:
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            if attempt:
                await asyncio.sleep(min(2.0, 0.5 * attempt))  # short backoff before a retry
            try:
                r = await self._http.get(self.base + path, params=params)
            except httpx.TimeoutException as exc:
                last = AdapterError(f"Home Assistant at {self.base} did not answer in time.")
                last.__cause__ = exc
                continue
            except httpx.HTTPError as exc:
                last = AdapterError(f"Home Assistant not reachable at {self.base} ({exc.__class__.__name__}).")
                last.__cause__ = exc
                continue
            if r.status_code == 401:
                raise AdapterError("Home Assistant rejected the access token (HTTP 401). Create a new long-lived token.")
            if r.status_code == 403:
                raise AdapterError("Home Assistant refused access (HTTP 403). Check the user's permissions.")
            if r.status_code == 404:
                if missing_ok:
                    return None
                raise AdapterError(f"Home Assistant has no {path.split('?')[0]} (HTTP 404).")
            if r.status_code >= 500:
                last = AdapterError(f"Home Assistant answered HTTP {r.status_code}.")
                continue
            if r.status_code >= 400:
                raise AdapterError(f"Home Assistant answered HTTP {r.status_code}.")
            try:
                return r.json()
            except ValueError as exc:
                raise AdapterError("Home Assistant sent an answer that is not JSON. Is the address right?") from exc
        assert last is not None
        raise last

    async def call_service(self, domain: str, service: str, data: dict, *, timeout: float | None = None) -> list[dict]:
        """POST /api/services/<domain>/<service>. Returns the states Home Assistant reports as changed.

        Never retried: a command that timed out (AdapterTimeout) may still have been carried out.
        `timeout` overrides the client's timeout for slow services such as a Blink snapshot.
        """
        body = await self._post_service(domain, service, data, False, timeout)
        return [x for x in body if isinstance(x, dict)] if isinstance(body, list) else []

    async def call_service_response(self, domain: str, service: str, data: dict) -> tuple[list[dict], dict]:
        """POST /api/services/<domain>/<service>?return_response, for services that answer with data
        (todo.get_items, buymeapie.search_products...). Returns (changed states, service_response).

        Never retried, like call_service().
        """
        body = await self._post_service(domain, service, data, True)
        if isinstance(body, dict):
            states = body.get("changed_states")
            resp = body.get("service_response")
            return ([x for x in states if isinstance(x, dict)] if isinstance(states, list) else [],
                    resp if isinstance(resp, dict) else {})
        return ([x for x in body if isinstance(x, dict)] if isinstance(body, list) else []), {}

    async def image(self, path: str, *, max_bytes: int = 8 * 1024 * 1024) -> tuple[str, bytes]:
        """GET a binary resource such as /api/camera_proxy/<camera>. Returns (content type, bytes).

        The token stays in the request header; the bytes are served to browsers by RV Central itself.
        """
        try:
            # No-cache: always Home Assistant's current image, never one kept by a proxy on the way.
            r = await self._http.get(self.base + path, headers={"Accept": "image/*", "Cache-Control": "no-cache"})
        except httpx.TimeoutException as exc:
            raise AdapterError("Home Assistant did not send the image in time.") from exc
        except httpx.HTTPError as exc:
            raise AdapterError(f"Home Assistant not reachable at {self.base} ({exc.__class__.__name__}).") from exc
        if r.status_code == 401:
            raise AdapterError("Home Assistant rejected the access token (HTTP 401). Create a new long-lived token.")
        if r.status_code == 403:
            raise AdapterError("Home Assistant refused the image (HTTP 403). Check the user's permissions.")
        if r.status_code == 404:
            raise AdapterError(f"Home Assistant has no {path.split('?')[0]} (HTTP 404).")
        if r.status_code >= 400:
            raise AdapterError(f"Home Assistant answered HTTP {r.status_code} for the image.")
        if len(r.content) > max_bytes:
            raise AdapterError("The image from Home Assistant is too large.")
        return (r.headers.get("content-type") or "application/octet-stream").split(";")[0].strip(), r.content

    async def _post_service(self, domain: str, service: str, data: dict, return_response: bool,
                            timeout: float | None = None):
        path = f"/api/services/{domain}/{service}"
        extra = {"timeout": httpx.Timeout(timeout, connect=min(10.0, timeout))} if timeout else {}
        try:
            r = await self._http.post(self.base + path + ("?return_response" if return_response else ""), json=data, **extra)
        except httpx.TimeoutException as exc:
            raise AdapterTimeout(f"Home Assistant did not answer the {domain}.{service} command in time. "
                               "It may still have been carried out.") from exc
        except httpx.HTTPError as exc:
            raise AdapterError(f"Home Assistant not reachable at {self.base} ({exc.__class__.__name__}).") from exc
        if r.status_code == 401:
            raise AdapterError("Home Assistant rejected the access token (HTTP 401). Create a new long-lived token.")
        if r.status_code == 403:
            raise AdapterError(f"Home Assistant refused {domain}.{service} (HTTP 403). Check the user's permissions.")
        if r.status_code in (400, 500) and _message(r):
            raise AdapterError(f"Home Assistant refused {domain}.{service}: {_message(r)}")
        if r.status_code == 400:
            raise AdapterError(f"Home Assistant refused {domain}.{service} as invalid (HTTP 400).")
        if r.status_code == 404:
            raise AdapterError(f"Home Assistant has no service {domain}.{service} (HTTP 404).")
        if r.status_code >= 400:
            raise AdapterError(f"Home Assistant answered HTTP {r.status_code} to {domain}.{service}.")
        try:
            return r.json()
        except ValueError:
            return []

    async def ping(self) -> dict:
        """GET /api/ -> {"message": "API running."}"""
        return await self._get("/api/")

    async def config(self) -> dict:
        return await self._get("/api/config")

    async def states(self) -> list[dict]:
        data = await self._get("/api/states")
        if not isinstance(data, list):
            raise AdapterError("Home Assistant sent an unexpected answer for /api/states.")
        return data

    async def services(self, domain: str) -> list[str]:
        """The names of a domain's services, from GET /api/services."""
        data = await self._get("/api/services")
        found = [d.get("services") for d in data if isinstance(d, dict) and d.get("domain") == domain] if isinstance(data, list) else []
        return [str(name) for s in found if isinstance(s, dict) for name in s]

    async def state(self, entity_id: str, *, missing_ok: bool = False) -> dict | None:
        """GET /api/states/<entity_id>. With missing_ok, an entity Home Assistant does not have gives None."""
        data = await self._get(f"/api/states/{entity_id}", missing_ok=missing_ok)
        return data if isinstance(data, dict) else None

    async def history(self, entity_ids: list[str], start: datetime, end: datetime | None = None) -> list[list[dict]]:
        """State changes per entity from Home Assistant's recorder (10 days by default)."""
        if not entity_ids:
            return []
        params: dict[str, str] = {"filter_entity_id": ",".join(entity_ids), "no_attributes": "",
                                  "significant_changes_only": "0"}
        if end is not None:
            params["end_time"] = end.isoformat()
        data = await self._get(f"/api/history/period/{start.isoformat()}", params)
        return data if isinstance(data, list) else []


def _message(r: httpx.Response) -> str:
    """Home Assistant's own error text ({"message": ...}), shortened. Never contains the token."""
    try:
        body = r.json()
    except ValueError:
        return ""
    msg = body.get("message") if isinstance(body, dict) else None
    return str(msg)[:200] if msg else ""


def parse_history(raw: list[list[dict]]) -> dict[str, list[tuple[datetime, str]]]:
    """[[{entity_id, state, last_changed}, ...], ...] -> {entity_id: [(time, state), ...]}"""
    out: dict[str, list[tuple[datetime, str]]] = {}
    for series in raw or []:
        if not series:
            continue
        eid = next((p.get("entity_id") for p in series if p.get("entity_id")), None)
        if not eid:
            continue
        points = []
        for p in series:
            at = parse_time(p.get("last_reported") or p.get("last_changed") or p.get("last_updated"))
            if at is not None:
                points.append((at, str(p.get("state"))))
        out[eid] = sorted(points)
    return out


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
