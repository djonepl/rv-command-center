"""Shopping lists: the family's Buy Me a Pie lists, through Home Assistant.

The Buy Me a Pie custom integration in Home Assistant syncs both ways with the Buy Me a Pie apps and
polls Buy Me a Pie about every 30 seconds. RV Central never talks to Buy Me a Pie itself: every read
and write goes through the Home Assistant module (its token, its allow-listed service calls).

Lists are todo entities that carry `source_list_id`; they are found automatically, and extra todo
entities can be added in settings. The entity state is only the number of items still to buy, so a
list is read again (todo.get_items + the entity's item_metadata) whenever Home Assistant reports any
change to the entity (renames and category changes do not change the count), after every write, and
on a fallback timer. The last list read is kept in the database: when Home Assistant is down it is
still shown, marked stale, never replaced by an empty list.

Purchased items are never deleted automatically; they are the family's shopping history.
Item creation is never retried automatically (it could add the item twice).
"""

import asyncio
import logging
import time
import uuid
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.core.contract import CardSpec, JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import Event
from rvcc.core.models import Role, User, role_at_least
from rvcc.core.realtime import hub
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules import homeassistant as ha
from rvcc.modules.homeassistant import MODULE as HA, connection_info
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.homeassistant.models import HAEntity

from . import logic
from .models import ShoppingCache

log = logging.getLogger("rvcc.shopping")

MODULE = "shopping"
RoleName = Literal["viewer", "member", "adult", "admin"]


class ShoppingSettings(BaseModel):
    default_list: str = Field("todo.buymeapie_groceries", title="Default list",
                              description="The list that opens first and shows on the dashboard.")
    discover: bool = Field(True, title="Find Buy Me a Pie lists automatically",
                           description="Every Home Assistant todo list with a source_list_id.")
    lists: list[str] = Field(default_factory=list, max_length=50, title="Extra todo lists")
    hidden_lists: list[str] = Field(default_factory=list, max_length=100, title="Hidden lists")
    refresh_seconds: int = Field(120, ge=30, le=3600, title="Fallback refresh every (seconds)",
                                 description="Lists also refresh as soon as Home Assistant reports a change.")
    edit_role: RoleName = Field("member", title="Who can add, check off and edit items")
    card_items: int = Field(8, ge=0, le=30, title="Dashboard card: items to show")

    @field_validator("default_list")
    @classmethod
    def _default(cls, v: str) -> str:
        v = v.strip()
        if v and not v.startswith("todo."):
            raise ValueError("The default list must be a todo.… entity.")
        return v

    @field_validator("lists", "hidden_lists")
    @classmethod
    def _lists(cls, v: list[str]) -> list[str]:
        out = []
        for e in v:
            e = e.strip()
            if not e:
                continue
            if not e.startswith("todo.") or " " in e:
                raise ValueError(f"{e!r} is not a todo.… entity.")
            if e not in out:
                out.append(e)
        return out


def settings_from(registry) -> ShoppingSettings:
    return ShoppingSettings.model_validate(registry.settings_for(MODULE) if registry is not None else {})


async def _broadcast() -> None:
    await hub.broadcast(Event(id=uuid.uuid4(), type="telemetry.updated", payload={"module": MODULE},
                              created_at=ha_cache.now()))


# ---- which lists ----------------------------------------------------------------------------------
async def known_lists(session: AsyncSession, s: ShoppingSettings, *, include_hidden: bool = False) -> list[dict]:
    """Discovered and configured lists: [{entity_id, name, outstanding, available, hidden, source}]."""
    rows = {}
    if s.discover:
        q = select(HAEntity).where(HAEntity.domain == "todo", HAEntity.present.is_(True))
        rows = {r.entity_id: r for r in (await session.execute(q)).scalars() if logic.is_shopping_list(r.attributes)}
    extra = [e for e in s.lists if e not in rows]
    rows |= await ha_cache.get_states(session, extra)
    out = []
    for eid in list(rows) + [e for e in extra if e not in rows]:
        r = rows.get(eid)
        present = bool(r and r.present)
        available = present and (r.state or "").strip().lower() not in ha_cache.UNAVAILABLE
        hidden = eid in s.hidden_lists
        if hidden and not include_hidden:
            continue
        out.append({"entity_id": eid, "name": logic.list_name(eid, r.attributes if r else None, r.friendly_name if r else None),
                    "outstanding": logic.outstanding(r.state) if available else None, "available": available,
                    "present": present, "hidden": hidden, "source": "configured" if eid in s.lists else "discovered"})
    out.sort(key=lambda x: (x["entity_id"] != s.default_list, x["name"].lower()))
    return out


async def _require_list(session: AsyncSession, s: ShoppingSettings, entity_id: str) -> dict:
    for lst in await known_lists(session, s):
        if lst["entity_id"] == entity_id:
            return lst
    raise HTTPException(404, detail={"code": "unknown_list", "message": f"{entity_id} is not a shopping list here."})


# ---- reading lists --------------------------------------------------------------------------------
_locks: dict[str, asyncio.Lock] = {}
_syncing: set[str] = set()


def _lock(key: str) -> asyncio.Lock:
    return _locks.setdefault(key, asyncio.Lock())


async def _row(session: AsyncSession, key: str) -> ShoppingCache:
    row = await session.get(ShoppingCache, key)
    if row is None:
        row = ShoppingCache(key=key, data={})
        session.add(row)
    return row


async def refresh_list(session: AsyncSession, registry, entity_id: str) -> ShoppingCache:
    """Read one list (items + metadata) from Home Assistant into the cache. Concurrent calls take turns.

    On failure the previous contents stay; the error is recorded and AdapterError/NotSetUp raised.
    """
    async with _lock(entity_id):
        _syncing.add(entity_id)
        try:
            return await _refresh_list(session, registry, entity_id)
        finally:
            _syncing.discard(entity_id)


async def _refresh_list(session: AsyncSession, registry, entity_id: str) -> ShoppingCache:
    key = logic.cache_key(entity_id)
    try:
        state = await ha.read_state(session, registry, entity_id)
        if state is None:
            raise AdapterError(f"Home Assistant has no {entity_id}.")
        response = await ha.call_service_response(session, registry, "todo", "get_items",
                                                  {"entity_id": entity_id, "status": list(logic.STATUSES)})
        found = response.get(entity_id)
        items = found.get("items") if isinstance(found, dict) else None
        if not isinstance(items, list):
            raise AdapterError("Home Assistant did not return the list's items.")
    except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
        await session.rollback()
        row = await _row(session, key)
        row.last_attempt_at = row.last_error_at = ha_cache.now()
        row.last_error = str(exc)[:500]
        await session.commit()
        raise
    attrs = state.get("attributes") if isinstance(state.get("attributes"), dict) else {}
    row = await _row(session, key)
    row.data = {
        "name": logic.list_name(entity_id, attrs),
        "source_list_id": attrs.get("source_list_id"),
        "outstanding": logic.outstanding(state.get("state")),
        "items": logic.join_items(items, attrs.get("item_metadata")),
        "categories": logic.categories(attrs.get("categories")),
    }
    row.fetched_at = row.last_attempt_at = ha_cache.now()
    row.last_error = row.last_error_at = None
    await session.commit()
    return row


async def refresh_categories(session: AsyncSession, registry) -> ShoppingCache:
    async with _lock("categories"):
        row = await _row(session, "categories")
        row.last_attempt_at = ha_cache.now()
        try:
            response = await ha.call_service_response(session, registry, "buymeapie", "get_categories", {})
        except (AdapterError, ha.NotSetUp) as exc:
            await session.rollback()
            row = await _row(session, "categories")
            row.last_attempt_at = row.last_error_at = ha_cache.now()
            row.last_error = str(exc)[:500]
            await session.commit()
            raise
        cats = logic.categories(response.get("categories"))
        row = await _row(session, "categories")
        if cats:
            row.data = {"categories": cats}
            row.fetched_at = ha_cache.now()
            row.last_error = row.last_error_at = None
        else:
            row.last_error, row.last_error_at = "Home Assistant returned no categories.", ha_cache.now()
        await session.commit()
        return row


async def _categories(session: AsyncSession, registry, entity_id: str | None = None) -> list[dict]:
    row = await session.get(ShoppingCache, "categories")
    if row is None or not (row.data or {}).get("categories"):
        try:
            row = await refresh_categories(session, registry)
        except (AdapterError, ha.NotSetUp):
            row = None
    cats = (row.data or {}).get("categories") if row else None
    if not cats and entity_id:  # fall back to the palette the list entity carries
        lst = await session.get(ShoppingCache, logic.cache_key(entity_id))
        cats = (lst.data or {}).get("categories") if lst else None
    return cats or []


def _stale(row: ShoppingCache | None, s: ShoppingSettings, ha_state: str) -> bool:
    if row is None or row.fetched_at is None:
        return True
    if row.last_error_at and row.last_error_at >= row.fetched_at:
        return True
    if ha_state not in ("connected",):
        return True
    return ha_cache.now() - row.fetched_at > timedelta(seconds=max(300, s.refresh_seconds * 3))


async def list_view(session: AsyncSession, registry, entity_id: str, user: User) -> dict:
    s = settings_from(registry)
    meta = await _require_list(session, s, entity_id)
    row = await session.get(ShoppingCache, logic.cache_key(entity_id))
    conn = await connection_info(session, registry)
    data = (row.data or {}) if row else {}
    cats = await _categories(session, registry, entity_id)
    return {
        "entity_id": entity_id, "name": data.get("name") or meta["name"],
        "outstanding": meta["outstanding"] if meta["outstanding"] is not None else data.get("outstanding"),
        "items": data.get("items", []) if row and row.fetched_at else [],
        "loaded": bool(row and row.fetched_at),
        "fetched_at": row.fetched_at if row else None,
        "last_error": row.last_error if row else None, "last_error_at": row.last_error_at if row else None,
        "stale": _stale(row, s, conn["state"]), "syncing": entity_id in _syncing,
        "categories": cats, "can_edit": role_at_least(user.role, Role(s.edit_role)),
        "ha": {"state": conn["state"], "live": conn["live"]["state"]},
    }


# ---- keeping lists fresh ---------------------------------------------------------------------------
_scheduled: dict[str, asyncio.Task] = {}


def _schedule(registry, entity_id: str, delay: float = 1.0) -> None:
    """Refresh a list soon in the background; several triggers within `delay` give one refresh."""
    if registry is None or not registry.jobs_active:
        return
    task = _scheduled.get(entity_id)
    if task is not None and not task.done():
        return

    async def run() -> None:
        await asyncio.sleep(delay)
        _scheduled.pop(entity_id, None)
        async with database.session() as session:
            try:
                await refresh_list(session, registry, entity_id)
            except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
                log.info("shopping list %s not refreshed: %s", entity_id, exc)
        await _broadcast()

    _scheduled[entity_id] = asyncio.create_task(run(), name=f"shopping:{entity_id}")


async def _on_ha_update(session: AsyncSession, changed: set[str], registry) -> None:
    """Any change to a list entity (count, metadata, name) means: read the list again."""
    if not changed:
        await _broadcast()  # connection state changed; screens re-check staleness
        return
    s = settings_from(registry)
    ours = {lst["entity_id"] for lst in await known_lists(session, s)}
    hit = changed & ours
    for eid in hit:
        _schedule(registry, eid)
    if hit:
        await _broadcast()


ha_cache.on_update(MODULE, _on_ha_update)

_last_categories = {"at": 0.0}


async def refresh_job(ctx: JobContext) -> None:
    """The fallback refresh: every refresh_seconds, read every visible list (and the palette every 6 h)."""
    reg = ctx.registry
    if reg is None or not reg.is_enabled(HA):
        return
    s = settings_from(reg)
    async with database.session() as session:
        lists = await known_lists(session, s)
        if time.monotonic() - _last_categories["at"] > 6 * 3600:
            try:
                await refresh_categories(session, reg)
                _last_categories["at"] = time.monotonic()
            except (AdapterError, ha.NotSetUp) as exc:
                log.info("shopping categories not refreshed: %s", exc)
        for lst in lists:
            if not lst["present"]:
                continue
            try:
                await refresh_list(session, reg, lst["entity_id"])
            except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
                log.info("shopping list %s not refreshed: %s", lst["entity_id"], exc)
                break  # Home Assistant is down; the others would fail the same way
    await _broadcast()


# ---- API -------------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/shopping", tags=["shopping"])


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ha.NotSetUp):
        return HTTPException(400, detail={"code": "not_set_up", "message": f"Home Assistant is not set up: {exc}"})
    if isinstance(exc, ha.NotAllowed):
        return HTTPException(400, detail={"code": "not_allowed", "message": str(exc)})
    return HTTPException(502, detail={"code": "homeassistant_error", "message": str(exc)})


def _editor(request: Request, user: User) -> ShoppingSettings:
    s = settings_from(request.app.state.registry)
    if not role_at_least(user.role, Role(s.edit_role)):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": s.edit_role})
    return s


@router.get("/lists")
async def lists(request: Request, include_hidden: bool = False, user: User = Depends(current_user),
                db: AsyncSession = Depends(get_db)) -> dict:
    reg = request.app.state.registry
    s = settings_from(reg)
    show_hidden = include_hidden and role_at_least(user.role, Role.admin)
    out = await known_lists(db, s, include_hidden=show_hidden)
    rows = {r.key: r for r in (await db.execute(select(ShoppingCache))).scalars()}
    conn = await connection_info(db, reg)
    for lst in out:
        row = rows.get(logic.cache_key(lst["entity_id"]))
        lst["fetched_at"] = row.fetched_at if row else None
        lst["stale"] = _stale(row, s, conn["state"])
        if lst["outstanding"] is None and row and row.data:  # HA down: last known count
            lst["outstanding"] = row.data.get("outstanding")
    default = s.default_list if any(x["entity_id"] == s.default_list for x in out) else (out[0]["entity_id"] if out else None)
    return {"lists": out, "default_list": default, "can_edit": role_at_least(user.role, Role(s.edit_role)),
            "card_items": s.card_items, "ha": {"state": conn["state"], "live": conn["live"]["state"]}}


@router.get("/lists/{entity_id}")
async def get_list(entity_id: str, request: Request, user: User = Depends(current_user),
                   db: AsyncSession = Depends(get_db)) -> dict:
    reg = request.app.state.registry
    row = await db.get(ShoppingCache, logic.cache_key(entity_id))
    s = settings_from(reg)
    await _require_list(db, s, entity_id)
    if row is None or row.fetched_at is None:  # never read yet: read it now
        try:
            await refresh_list(db, reg, entity_id)
        except (AdapterError, ha.NotSetUp, ha.NotAllowed):
            pass  # the view reports the error
    return await list_view(db, reg, entity_id, user)


@router.post("/lists/{entity_id}/refresh")
async def refresh(entity_id: str, request: Request, user: User = Depends(current_user),
                  db: AsyncSession = Depends(get_db)) -> dict:
    reg = request.app.state.registry
    await _require_list(db, settings_from(reg), entity_id)
    try:
        await refresh_list(db, reg, entity_id)
    except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
        raise _http_error(exc) from exc
    await _broadcast()
    return await list_view(db, reg, entity_id, user)


@router.get("/categories")
async def get_categories(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    return {"categories": await _categories(db, request.app.state.registry)}


_product_cache: dict[tuple[str, int], tuple[float, list[dict]]] = {}
_product_inflight: dict[tuple[str, int], asyncio.Future] = {}


@router.get("/products")
async def search_products(request: Request, q: str = Query("", max_length=80), limit: int = Query(10, ge=1, le=25),
                          _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Autocomplete from Buy Me a Pie's product dictionary. Identical searches share one request (60 s cache)."""
    query = q.strip()
    if len(query) < 1:
        return {"available": True, "products": []}
    key = (query.lower(), limit)
    hit = _product_cache.get(key)
    if hit and time.monotonic() - hit[0] < 60:
        return {"available": True, "products": hit[1]}
    if key in _product_inflight:
        return {"available": True, "products": await asyncio.shield(_product_inflight[key])}
    fut: asyncio.Future = asyncio.get_running_loop().create_future()
    _product_inflight[key] = fut
    try:
        response = await ha.call_service_response(db, request.app.state.registry, "buymeapie", "search_products",
                                                  {"query": query, "limit": limit})
        found = logic.products(response.get("products"), limit)
        available = response.get("available", True) is not False
        if available:
            _product_cache[key] = (time.monotonic(), found)
            if len(_product_cache) > 500:
                _product_cache.clear()
        fut.set_result(found)
        return {"available": available, "products": found}
    except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
        fut.set_result([])
        # Autocomplete is a help, not a requirement: adding a new product still works without it.
        return {"available": False, "products": [], "message": str(exc)}
    finally:
        _product_inflight.pop(key, None)


class NewItem(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    quantity: str = Field("", max_length=40)
    group_id: int | None = Field(None, ge=0, le=999)
    remember_category: bool = False
    request_id: str | None = Field(None, max_length=64, description="Sent once per tap; a repeat is not added again.")


class ItemPatch(BaseModel):
    status: Literal["needs_action", "completed"] | None = None
    name: str | None = Field(None, min_length=1, max_length=200)
    quantity: str | None = Field(None, max_length=40)
    group_id: int | None = Field(None, ge=0, le=999)
    remember_category: bool = False


_recent_adds: dict[str, tuple[float, dict]] = {}


async def _after_write(db: AsyncSession, reg, entity_id: str, user: User) -> dict:
    """Read the list back from Home Assistant (the authority) after a write, and tell other screens."""
    try:
        await refresh_list(db, reg, entity_id)
    except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
        log.info("shopping list %s not re-read after a write: %s", entity_id, exc)
    await _broadcast()
    return await list_view(db, reg, entity_id, user)


@router.post("/lists/{entity_id}/items", status_code=201)
async def add_item(entity_id: str, body: NewItem, request: Request, user: User = Depends(current_user),
                   db: AsyncSession = Depends(get_db)) -> dict:
    """Add an item ("Milk" + "2", or the shorthand "Milk:2"). Never retried: a repeat could add it twice."""
    reg = request.app.state.registry
    s = _editor(request, user)
    await _require_list(db, s, entity_id)
    now = time.monotonic()
    for k in [k for k, (t, _) in _recent_adds.items() if now - t > 300]:
        _recent_adds.pop(k, None)
    if body.request_id and body.request_id in _recent_adds:
        return _recent_adds[body.request_id][1] | {"duplicate": True}
    data: dict = {"entity_id": entity_id, "item": logic.item_text(body.name, body.quantity)}
    if body.group_id is not None:
        data["group_id"] = body.group_id
        data["remember_category"] = body.remember_category
    if body.request_id:
        _recent_adds[body.request_id] = (now, {"pending": True})
    try:
        response = await ha.call_service_response(db, reg, "buymeapie", "add_item", data)
    except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
        if body.request_id:
            _recent_adds.pop(body.request_id, None)
        view = await _after_write(db, reg, entity_id, user)  # a timed-out add may still have happened
        err = _http_error(exc)
        err.detail["list"] = jsonable_encoder(view)
        raise err from exc
    view = await _after_write(db, reg, entity_id, user)
    out = {"added": response.get("item"), "remembered": response.get("remembered"), "list": view}
    if body.request_id:
        _recent_adds[body.request_id] = (now, out)
    return out


@router.patch("/lists/{entity_id}/items/{uid}")
async def update_item(entity_id: str, uid: str, body: ItemPatch, request: Request, user: User = Depends(current_user),
                      db: AsyncSession = Depends(get_db)) -> dict:
    """Check off / restore (status), rename, change quantity and change category. Done step by step;
    if a later step fails, the answer says which steps were saved."""
    reg = request.app.state.registry
    s = _editor(request, user)
    await _require_list(db, s, entity_id)
    steps: list[tuple[str, str, str, dict]] = []
    update: dict = {}
    if body.status is not None:
        update["status"] = body.status
    if body.name is not None:
        update["rename"] = body.name.strip()
    if body.quantity is not None:
        update["description"] = body.quantity.strip()
    if update:
        steps.append(("item", "todo", "update_item", {"entity_id": entity_id, "item": uid, **update}))
    if body.group_id is not None:
        steps.append(("category", "buymeapie", "set_item_category",
                      {"entity_id": entity_id, "uid": uid, "group_id": body.group_id,
                       "remember_category": body.remember_category}))
    if not steps:
        raise HTTPException(422, detail={"code": "nothing_to_change", "message": "Nothing to change."})
    done: list[str] = []
    for label, domain, service, data in steps:
        try:
            if service == "set_item_category":
                await ha.call_service_response(db, reg, domain, service, data)
            else:
                await ha.call_service(db, reg, domain, service, data)
        except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
            view = await _after_write(db, reg, entity_id, user)
            err = _http_error(exc)
            saved = f" Saved: {', '.join(done)}." if done else ""
            err.detail["message"] = f"{err.detail['message']}{saved}"
            err.detail.update(saved=done, failed=label, list=jsonable_encoder(view))
            raise err from exc
        done.append(label)
    return {"saved": done, "list": await _after_write(db, reg, entity_id, user)}


@router.delete("/lists/{entity_id}/items/{uid}")
async def delete_item(entity_id: str, uid: str, request: Request, user: User = Depends(current_user),
                      db: AsyncSession = Depends(get_db)) -> dict:
    reg = request.app.state.registry
    s = _editor(request, user)
    await _require_list(db, s, entity_id)
    try:
        await ha.call_service(db, reg, "todo", "remove_item", {"entity_id": entity_id, "item": uid})
    except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
        view = await _after_write(db, reg, entity_id, user)
        err = _http_error(exc)
        err.detail["list"] = jsonable_encoder(view)
        raise err from exc
    return {"list": await _after_write(db, reg, entity_id, user)}


@router.get("/discovered")
async def discovered(request: Request, _: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)) -> dict:
    """For settings: every list found or configured, hidden ones included."""
    return {"lists": await known_lists(db, settings_from(request.app.state.registry), include_hidden=True)}


manifest = ModuleManifest(
    id=MODULE, name="Shopping lists", version="0.1.0",
    description="The family's Buy Me a Pie shopping lists through Home Assistant: add with autocomplete, "
                "check off, categories with Buy Me a Pie's colours, purchased history. Syncs both ways with the apps.",
    depends_on=("control_center", HA), settings_model=ShoppingSettings,
    nav=[NavEntry(id="shopping.lists", label="Shopping", path="/shopping", icon="cart")],
    cards=[CardSpec(id="shopping.card", title="Shopping list", default_order=30)],
    router=router,
    jobs=[JobSpec(name="refresh", interval_seconds=120, run=refresh_job, interval_setting="refresh_seconds")],
)


def _reset() -> None:
    """Tests: forget in-memory state."""
    _recent_adds.clear()
    _product_cache.clear()
    _product_inflight.clear()
    _syncing.clear()
    _last_categories["at"] = 0.0

