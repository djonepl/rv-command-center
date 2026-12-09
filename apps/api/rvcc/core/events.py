"""Typed events with a transactional outbox.

emit() writes an outbox row inside the caller's transaction. After commit the dispatcher
delivers each event once to in-process handlers of enabled modules and to connected
browsers. Handlers must be idempotent: a crash between handling and marking delivered
causes redelivery.
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import event as sa_event
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from rvcc.core.models import OutboxEvent

log = logging.getLogger("rvcc.events")

MAX_ATTEMPTS = 10


class Event(BaseModel):
    id: uuid.UUID
    type: str
    payload: dict[str, Any]
    created_at: datetime


def emit(db: AsyncSession, event_type: str, payload: dict[str, Any]) -> None:
    db.add(OutboxEvent(event_type=event_type, payload=payload))
    db.sync_session.info["rvcc_pending_events"] = True


class Dispatcher:
    def __init__(self) -> None:
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        # Set by the app: returns handlers for an event type from enabled modules.
        self.resolve_handlers = lambda event_type: []
        self.broadcast = None  # async callable(Event)

    def notify(self) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._wake.set)

    def start(self, session_factory, poll_seconds: float) -> None:
        self._loop = asyncio.get_running_loop()
        self._session_factory = session_factory
        self._poll = poll_seconds
        self._task = asyncio.create_task(self._run(), name="rvcc-dispatcher")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        while True:
            try:
                await self.drain()
            except asyncio.CancelledError:
                raise
            except Exception:  # keep the loop alive; the next pass retries
                log.exception("dispatcher pass failed")
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self._poll)
            except TimeoutError:
                pass
            self._wake.clear()

    async def drain(self) -> int:
        """Deliver all pending events. Returns how many were delivered."""
        delivered = 0
        while True:
            async with self._session_factory() as db:
                row = (
                    await db.execute(
                        select(OutboxEvent)
                        .where(OutboxEvent.delivered_at.is_(None), OutboxEvent.failed_at.is_(None))
                        .order_by(OutboxEvent.id)
                        .limit(1)
                        .with_for_update(skip_locked=True)
                    )
                ).scalar_one_or_none()
                if row is None:
                    return delivered
                evt = Event(id=row.event_id, type=row.event_type, payload=row.payload, created_at=row.created_at)
                try:
                    for handler in self.resolve_handlers(evt.type):
                        await handler(evt, db)
                    row.delivered_at = datetime.now(UTC)
                    delivered += 1
                except Exception as exc:
                    row.attempts += 1
                    row.last_error = repr(exc)[:2000]
                    if row.attempts >= MAX_ATTEMPTS:
                        row.failed_at = datetime.now(UTC)
                    log.exception("handler failed for %s (attempt %s)", evt.type, row.attempts)
                    await db.commit()
                    return delivered
                await db.commit()
            if self.broadcast is not None:
                try:
                    await self.broadcast(evt)
                except Exception:
                    log.exception("broadcast failed")


dispatcher = Dispatcher()


@sa_event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    if session.info.pop("rvcc_pending_events", False):
        dispatcher.notify()
