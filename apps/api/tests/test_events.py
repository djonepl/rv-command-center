from sqlalchemy import select

from rvcc.core.contract import ModuleManifest
from rvcc.core.events import Dispatcher, emit
from rvcc.core.models import OutboxEvent
from rvcc.core.registry import Registry
from rvcc.db import db


def _dispatcher(handlers):
    d = Dispatcher()
    d._session_factory = db.sessionmaker
    d.resolve_handlers = lambda t: handlers.get(t, [])
    return d


async def test_event_delivered_once_and_broadcast():
    seen, sent = [], []

    async def handler(evt, session):
        seen.append(evt.id)

    async def broadcast(evt):
        sent.append(evt.type)

    d = _dispatcher({"thing.happened": [handler]})
    d.broadcast = broadcast
    async with db.session() as s:
        emit(s, "thing.happened", {"n": 1})
        await s.commit()
    assert await d.drain() == 1
    assert await d.drain() == 0
    assert len(seen) == 1 and sent == ["thing.happened"]


async def test_failed_handler_is_retried_then_succeeds():
    calls = []

    async def flaky(evt, session):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")

    d = _dispatcher({"x": [flaky]})
    async with db.session() as s:
        emit(s, "x", {})
        await s.commit()
    assert await d.drain() == 0
    async with db.session() as s:
        row = (await s.execute(select(OutboxEvent))).scalar_one()
        assert row.attempts == 1 and row.delivered_at is None
    assert await d.drain() == 1


async def test_rolled_back_change_emits_nothing():
    d = _dispatcher({})
    async with db.session() as s:
        emit(s, "never", {})
        await s.rollback()
    assert await d.drain() == 0


async def test_disabled_module_handlers_not_called(app):
    registry: Registry = app.state.registry
    assert registry.is_enabled("checklist")
    calls = []

    async def h(evt, s):
        calls.append(evt.type)

    m = registry.manifests["checklist"]
    m.event_handlers["demo.ping"] = h
    try:
        from rvcc.core.events import dispatcher
        async with db.session() as s:
            await registry.disable(s, "checklist", None)
        assert dispatcher.resolve_handlers("demo.ping") == []
        async with db.session() as s:
            await registry.enable(s, "checklist", None)
        assert dispatcher.resolve_handlers("demo.ping") == [h]
    finally:
        m.event_handlers.pop("demo.ping")
