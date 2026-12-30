"""Server-side cache of Home Assistant states, and the hook other modules use to consume it.

Every way of getting states from Home Assistant goes through apply_states(): the REST poll
today, and later a WebSocket subscription to state_changed events (which would call
apply_states(..., full=False) with the changed entities only). Consumer modules never talk to
Home Assistant themselves; they read this cache and are called back after it changes.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters.homeassistant import parse_time

from .models import HAConnection, HAEntity

log = logging.getLogger("rvcc.homeassistant")

UNAVAILABLE = ("unavailable", "unknown", "none", "")

# Consumers: (module id, callback(session, changed entity ids, registry)). Called only while that module is enabled.
Listener = Callable[[AsyncSession, set[str], Any], Awaitable[None]]
_listeners: list[tuple[str, Listener]] = []


def on_update(module_id: str, fn: Listener) -> None:
    if (module_id, fn) not in _listeners:
        _listeners.append((module_id, fn))


# Watchers: (module id, fn(registry) -> entity ids). The Home Assistant module reads these entities
# every few seconds (fast_poll_seconds) on top of the full poll, while the watching module is enabled.
# A WebSocket subscription could later replace this without changing the watching modules.
Watcher = Callable[[Any], list[str]]
_watchers: list[tuple[str, Watcher]] = []


def watch(module_id: str, fn: Watcher) -> None:
    if (module_id, fn) not in _watchers:
        _watchers.append((module_id, fn))


# Transitions: (module id, fn(registry, entity id, old state, new state)). Called for every single change the WebSocket
# delivers, in order and before it reaches the cache, which only keeps the newest. For motors that run a fraction of a second.
Transition = Callable[[Any, str, dict | None, dict | None], None]
_transitions: list[tuple[str, Transition]] = []


def on_transition(module_id: str, fn: Transition) -> None:
    if (module_id, fn) not in _transitions:
        _transitions.append((module_id, fn))


def transition(registry: Any, entity_id: str, old: dict | None, new: dict | None) -> None:
    for module_id, fn in _transitions:
        if registry is None or registry.is_enabled(module_id):
            fn(registry, entity_id, old, new)


def watched(registry: Any) -> dict[str, set[str]]:
    """Entity id -> the enabled modules that watch it."""
    out: dict[str, set[str]] = {}
    for module_id, fn in list(_watchers):
        if registry is not None and not registry.is_enabled(module_id):
            continue
        try:
            ids = fn(registry)
        except Exception:
            log.exception("Home Assistant watcher %s failed", module_id)
            continue
        for eid in ids:
            if eid and "." in eid:
                out.setdefault(eid, set()).add(module_id)
    return out


async def notify(session: AsyncSession, registry: Any, changed: set[str], only: set[str] | None = None) -> None:
    """Call consumers back. `only` limits it to those modules (the fast watch tells just its watchers)."""
    for module_id, fn in list(_listeners):
        if only is not None and module_id not in only:
            continue
        if registry is not None and not registry.is_enabled(module_id):
            continue
        try:
            await fn(session, changed, registry)
        except Exception:  # one consumer must not break the others
            await session.rollback()
            log.exception("Home Assistant consumer %s failed", module_id)


def now() -> datetime:
    return datetime.now(UTC)


def _values(s: dict, at: datetime) -> dict:
    eid = str(s.get("entity_id"))
    attrs = s.get("attributes") if isinstance(s.get("attributes"), dict) else {}
    state = s.get("state")
    return dict(
        entity_id=eid, domain=eid.split(".", 1)[0], state=None if state is None else str(state)[:255],
        attributes=attrs, friendly_name=_s(attrs.get("friendly_name"), 255), unit=_s(attrs.get("unit_of_measurement"), 32),
        device_class=_s(attrs.get("device_class"), 64), state_class=_s(attrs.get("state_class"), 32),
        last_changed=parse_time(s.get("last_changed")), last_updated=parse_time(s.get("last_updated")),
        last_reported=parse_time(s.get("last_reported")), present=True, fetched_at=at,
    )


def _s(v: Any, n: int) -> str | None:
    return None if v is None else str(v)[:n]


async def apply_states(session: AsyncSession, states: list[dict], *, full: bool = True,
                       at: datetime | None = None) -> set[str]:
    """Store states in the cache. Returns the entity ids that changed (state, attributes or report time).

    full=True means `states` is everything Home Assistant has; entities missing from it are marked gone.
    """
    at = at or now()
    existing = {r[0]: r[1:] for r in await session.execute(
        select(HAEntity.entity_id, HAEntity.state, HAEntity.last_updated, HAEntity.last_reported, HAEntity.present))}
    changed: set[str] = set()
    seen: set[str] = set()
    for s in states:
        if not isinstance(s, dict) or "." not in str(s.get("entity_id", "")):
            continue
        v = _values(s, at)
        seen.add(v["entity_id"])
        old = existing.get(v["entity_id"])
        if old is not None and old == (v["state"], v["last_updated"], v["last_reported"], True):
            continue
        changed.add(v["entity_id"])
        stmt = insert(HAEntity).values(**v)
        await session.execute(stmt.on_conflict_do_update(index_elements=["entity_id"], set_=v))
    if full:
        gone = [eid for eid, row in existing.items() if eid not in seen and row[3]]
        if gone:
            await session.execute(update(HAEntity).where(HAEntity.entity_id.in_(gone))
                                  .values(present=False, state=None))
            changed.update(gone)
    return changed


async def mark_gone(session: AsyncSession, entity_ids: list[str]) -> set[str]:
    """Entities Home Assistant no longer has (HTTP 404 on a single read). Returns those that were present."""
    if not entity_ids:
        return set()
    present = set((await session.execute(select(HAEntity.entity_id).where(
        HAEntity.entity_id.in_(entity_ids), HAEntity.present.is_(True)))).scalars())
    if present:
        await session.execute(update(HAEntity).where(HAEntity.entity_id.in_(present)).values(present=False, state=None))
    return present


async def connection(session: AsyncSession) -> HAConnection:
    row = await session.get(HAConnection, 1)
    if row is None:
        row = HAConnection(id=1, consecutive_failures=0, entity_count=0)
        session.add(row)
    return row


async def get_states(session: AsyncSession, entity_ids: list[str]) -> dict[str, HAEntity]:
    ids = [e for e in entity_ids if e]
    if not ids:
        return {}
    rows = (await session.execute(select(HAEntity).where(HAEntity.entity_id.in_(ids)))).scalars()
    return {r.entity_id: r for r in rows}


@dataclass
class EntityValue:
    """One cached entity as a consumer sees it. value is None when unavailable or not a number."""

    entity_id: str
    found: bool
    available: bool
    value: float | None
    state: str | None
    unit: str | None
    friendly_name: str | None
    device_class: str | None
    last_changed: datetime | None
    last_updated: datetime | None
    last_reported: datetime | None
    fetched_at: datetime | None

    @property
    def reported_at(self) -> datetime | None:
        """Freshness: last_reported changes even when the value stays the same (HA 2024.3+)."""
        return self.last_reported or self.last_updated or self.last_changed

    def out(self) -> dict:
        return {k: getattr(self, k) for k in (
            "entity_id", "found", "available", "value", "state", "unit", "friendly_name", "device_class",
            "last_changed", "last_updated", "last_reported", "fetched_at")} | {"reported_at": self.reported_at}


def value_of(entity_id: str, row: HAEntity | None) -> EntityValue:
    if row is None or not row.present:
        return EntityValue(entity_id, False, False, None, None, row.unit if row else None,
                           row.friendly_name if row else None, row.device_class if row else None,
                           None, None, None, row.fetched_at if row else None)
    available = (row.state or "").strip().lower() not in UNAVAILABLE
    return EntityValue(entity_id, True, available, to_number(row.state) if available else None, row.state, row.unit,
                       row.friendly_name, row.device_class, row.last_changed, row.last_updated, row.last_reported,
                       row.fetched_at)


def to_number(state: str | None) -> float | None:
    try:
        v = float(str(state))
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


async def values(session: AsyncSession, entity_ids: list[str]) -> dict[str, EntityValue]:
    rows = await get_states(session, entity_ids)
    return {e: value_of(e, rows.get(e)) for e in entity_ids if e}
