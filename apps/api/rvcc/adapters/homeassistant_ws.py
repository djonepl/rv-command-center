"""Home Assistant WebSocket API: live state_changed events.

One connection per RV Central server (owned by the Home Assistant module). It authenticates with
the same long-lived token as the REST client, subscribes to state_changed and hands every new
state to a callback in small batches. A non-admin Home Assistant user may subscribe to
state_changed, so the rvcontrol user is enough.

The token is only ever sent inside the auth message. It is never logged or put in an error.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import websockets

from . import AdapterError

log = logging.getLogger("rvcc.homeassistant.ws")

# (new states, entity ids Home Assistant removed)
BatchHandler = Callable[[list[dict], list[str]], Awaitable[None]]
# (entity id, old state, new state): every single change, in order, before batching. Must be quick and not block.
EventHandler = Callable[[str, dict | None, dict | None], None]


def ws_url(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.startswith("https://"):
        return "wss://" + base[len("https://"):] + "/api/websocket"
    if base.startswith("http://"):
        return "ws://" + base[len("http://"):] + "/api/websocket"
    return "ws://" + base + "/api/websocket"


async def connect(url: str, open_timeout: float):
    """Opens the socket. Tests replace this with a fake connection (send/recv/close)."""
    return await websockets.connect(url, open_timeout=open_timeout, ping_interval=30, ping_timeout=20,
                                    max_size=8 * 1024 * 1024)


async def _recv_json(conn, timeout: float) -> dict[str, Any]:
    try:
        raw = await asyncio.wait_for(conn.recv(), timeout)
    except TimeoutError as exc:
        raise AdapterError("Home Assistant WebSocket did not answer in time.") from exc
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise AdapterError("Home Assistant WebSocket sent something that is not JSON.") from exc
    if not isinstance(data, dict):
        raise AdapterError("Home Assistant WebSocket sent an unexpected message.")
    return data


async def stream_states(base_url: str, token: str, on_batch: BatchHandler, *,
                        on_connected: Callable[[], Awaitable[None]] | None = None,
                        timeout: float = 10.0, batch_seconds: float = 0.25, on_event: EventHandler | None = None) -> None:
    """Connect, authenticate, subscribe and deliver state changes until the connection drops.

    Returns normally only when Home Assistant closes the connection; raises AdapterError on any
    failure. The caller reconnects. on_connected runs once the subscription is confirmed. A batch holds only the newest
    state per entity; on_event sees each change, so that something that lasted a fraction of a second is not lost.
    """
    try:
        conn = await connect(ws_url(base_url), timeout)
    except AdapterError:
        raise
    except Exception as exc:  # OSError, InvalidURI, InvalidHandshake, timeouts...
        raise AdapterError(f"Home Assistant WebSocket not reachable ({exc.__class__.__name__}).") from exc
    try:
        hello = await _recv_json(conn, timeout)
        if hello.get("type") != "auth_required":
            raise AdapterError("Home Assistant WebSocket did not ask for authentication.")
        await conn.send(json.dumps({"type": "auth", "access_token": token}))
        auth = await _recv_json(conn, timeout)
        if auth.get("type") == "auth_invalid":
            raise AdapterError("Home Assistant WebSocket rejected the access token.")
        if auth.get("type") != "auth_ok":
            raise AdapterError("Home Assistant WebSocket authentication failed.")
        await conn.send(json.dumps({"id": 1, "type": "subscribe_events", "event_type": "state_changed"}))
        while True:  # the result may come after an early event
            msg = await _recv_json(conn, timeout)
            if msg.get("type") == "result" and msg.get("id") == 1:
                if not msg.get("success"):
                    err = (msg.get("error") or {}).get("message") or "unknown error"
                    raise AdapterError(f"Home Assistant refused the state_changed subscription: {err}")
                break
        if on_connected is not None:
            await on_connected()
        await _pump(conn, on_batch, batch_seconds, on_event)
    finally:
        try:
            await conn.close()
        except Exception:
            pass


async def _pump(conn, on_batch: BatchHandler, batch_seconds: float, on_event: EventHandler | None = None) -> None:
    """Collect events for batch_seconds after the first one, then hand the newest state per entity over."""
    while True:
        try:
            raw = await conn.recv()
        except websockets.ConnectionClosedOK:
            return
        except websockets.ConnectionClosed as exc:
            raise AdapterError("Home Assistant WebSocket connection was lost.") from exc
        states: dict[str, dict] = {}
        removed: set[str] = set()
        _take(raw, states, removed, on_event)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + batch_seconds
        closed = False
        while (left := deadline - loop.time()) > 0:
            try:
                raw = await asyncio.wait_for(conn.recv(), left)
            except TimeoutError:
                break
            except websockets.ConnectionClosedOK:
                closed = True
                break
            except websockets.ConnectionClosed as exc:
                if states or removed:
                    await on_batch(list(states.values()), sorted(removed))
                raise AdapterError("Home Assistant WebSocket connection was lost.") from exc
            _take(raw, states, removed, on_event)
        if states or removed:
            await on_batch(list(states.values()), sorted(removed))
        if closed:
            return


def _take(raw: Any, states: dict[str, dict], removed: set[str], on_event: EventHandler | None = None) -> None:
    try:
        msg = json.loads(raw)
    except (TypeError, ValueError):
        return
    if not isinstance(msg, dict) or msg.get("type") != "event":
        return
    event = msg.get("event") or {}
    if event.get("event_type") != "state_changed":
        return
    data = event.get("data") or {}
    eid = data.get("entity_id")
    if not isinstance(eid, str) or "." not in eid:
        return
    new = data.get("new_state")
    if on_event is not None:
        old = data.get("old_state")
        try:
            on_event(eid, old if isinstance(old, dict) else None, new if isinstance(new, dict) else None)
        except Exception:  # noqa: BLE001  (a listener must not end the stream)
            log.exception("state change listener failed")
    if isinstance(new, dict):
        states[eid] = new
        removed.discard(eid)
    elif new is None:
        removed.add(eid)
        states.pop(eid, None)


async def request(base_url: str, token: str, payload: dict[str, Any], *, timeout: float = 10.0) -> Any:
    """One WebSocket command that has no REST equivalent (recorder statistics), on its own short connection.

    The live state_changed stream stays on its own connection; this one authenticates with the same
    token, sends one command, returns its result and closes. Raises AdapterError.
    """
    try:
        conn = await connect(ws_url(base_url), timeout)
    except AdapterError:
        raise
    except Exception as exc:
        raise AdapterError(f"Home Assistant WebSocket not reachable ({exc.__class__.__name__}).") from exc
    try:
        hello = await _recv_json(conn, timeout)
        if hello.get("type") != "auth_required":
            raise AdapterError("Home Assistant WebSocket did not ask for authentication.")
        await conn.send(json.dumps({"type": "auth", "access_token": token}))
        auth = await _recv_json(conn, timeout)
        if auth.get("type") != "auth_ok":
            raise AdapterError("Home Assistant WebSocket rejected the access token.")
        await conn.send(json.dumps({**payload, "id": 1}))
        while True:
            msg = await _recv_json(conn, timeout)
            if msg.get("type") == "result" and msg.get("id") == 1:
                if not msg.get("success"):
                    err = (msg.get("error") or {}).get("message") or "unknown error"
                    raise AdapterError(f"Home Assistant refused {payload.get('type')}: {err}")
                return msg.get("result")
    finally:
        try:
            await conn.close()
        except Exception:
            pass
