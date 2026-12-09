import asyncio
import logging

from fastapi import WebSocket

from rvcc.core.events import Event

log = logging.getLogger("rvcc.realtime")


class Hub:
    """Pushes committed events to every signed-in browser. Clients filter by type."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def add(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.add(ws)

    async def remove(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.discard(ws)

    @property
    def count(self) -> int:
        return len(self._clients)

    async def broadcast(self, event: Event) -> None:
        message = {"kind": "event", "event": event.model_dump(mode="json")}
        async with self._lock:
            clients = list(self._clients)
        for ws in clients:
            try:
                await ws.send_json(message)
            except Exception:
                await self.remove(ws)


hub = Hub()
