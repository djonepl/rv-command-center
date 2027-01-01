"""Automations: the household's own rules and the lighting scenes they can use, made in the app.

"When the outside kitchen hatch opens, only if it's dark, turn on the porch light; put it back when the
hatch closes." "At sunset, set the desk lamp warm orange." "When a critical alert is raised, flash the
kitchen light red." Nothing is hardcoded: triggers watch any Home Assistant entity, lights come from the
lighting registry (any brand), and scenes are the lighting scenes (now with colors).

See engine.py for how automations run, and docs/AUTOMATIONS.md.
"""

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core import audit
from rvcc.core.contract import JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import require_role
from rvcc.core.events import Event
from rvcc.core.models import Role, User
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.location import motion

from . import engine, sun
from .models import Automation
from .schemas import AutomationIn, AutomationOut

log = logging.getLogger("rvcc.automations")

MODULE = engine.MODULE
_registry_ref: dict = {}


class AutomationSettings(BaseModel):
    check_seconds: int = Field(5, ge=2, le=60, title="Check sun, time and 'for' triggers every (seconds)")


# ---- Home Assistant hooks ------------------------------------------------------------------------
def _watched(registry) -> list[str]:
    """Entities our triggers watch, read every few seconds by the Home Assistant module's fast watch."""
    return sorted(_watch_cache.get("ids", []))


_watch_cache: dict = {"ids": []}


async def _refresh_watch(session: AsyncSession) -> None:
    rows = (await session.execute(select(Automation).where(Automation.enabled.is_(True)))).scalars().all()
    ids: set[str] = set()
    for a in rows:
        for t in a.triggers or []:
            if t.get("type") == "entity" and t.get("entity_id"):
                ids.add(t["entity_id"])
    _watch_cache["ids"] = sorted(ids)


ha_cache.watch(MODULE, _watched)


async def _on_ha_update(session: AsyncSession, changed: set[str], registry) -> None:
    _registry_ref["registry"] = registry
    if changed:
        await engine.evaluate(session, registry, changed=changed)


ha_cache.on_update(MODULE, _on_ha_update)


async def tick(ctx: JobContext) -> None:
    _registry_ref["registry"] = ctx.registry
    async with database.session() as session:
        await _refresh_watch(session)
        await engine.evaluate(session, ctx.registry)


async def _on_alert(evt: Event, _session: AsyncSession) -> None:
    from rvcc.modules.control_center.models import Alert

    try:
        async with database.session() as session:
            row = None
            if evt.payload.get("id"):
                row = await session.get(Alert, uuid.UUID(str(evt.payload["id"])))
            alert = {"title": evt.payload.get("title", ""), "severity": evt.payload.get("severity", "info"),
                     "module": row.module if row is not None else ""}
            await engine.on_alert(session, _registry_ref.get("registry"), alert)
    except Exception:  # noqa: BLE001  (never hold up the outbox)
        log.exception("automations: alert trigger failed (ignored)")


# ---- API -----------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/automations", tags=["automations"])


async def _get(db: AsyncSession, aid: uuid.UUID) -> Automation:
    a = await db.get(Automation, aid)
    if a is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "No such automation."})
    return a


def _check_refs(request: Request, body: AutomationIn) -> None:
    """Lights and scenes must exist in the lighting registry (by short id), so a typo fails on save."""
    from rvcc.modules import compass

    reg = request.app.state.registry
    s = compass.settings_from(reg)
    lights = {d.key: d for d in s.devices if compass.KINDS[d.kind].submodule == "lighting"}
    scenes = {sc.key for sc in s.scenes}
    for x in [*body.actions, *body.end_actions]:
        if x.type in ("light", "flash"):
            d = lights.get(x.device)
            if d is None:
                raise HTTPException(422, detail={"code": "invalid", "message": f"No light {x.device!r} in the lighting registry."})
            if (x.hs_color is not None or x.color_temp_kelvin is not None) and d.kind != "color_light":
                raise HTTPException(422, detail={"code": "invalid", "message": f"{d.name} is not a color light."})
        if x.type == "scene" and x.scene not in scenes:
            raise HTTPException(422, detail={"code": "invalid", "message": f"No scene {x.scene!r}."})


@router.get("", response_model=list[AutomationOut])
async def list_automations(_: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Automation).order_by(Automation.position, Automation.created_at))).scalars().all()
    out = []
    for a in rows:
        try:
            out.append(engine.to_out(a))
        except ValueError:
            log.warning("automation %s has invalid stored settings", a.id)
    return out


async def _check_targets(db: AsyncSession, body: AutomationIn) -> None:
    """Slide-outs, leveling and the like are refused when saving already, not only when it would run."""
    from rvcc.modules import homeassistant as ha

    try:
        await ha.refuse_heavy(db, [x.entity_id for x in [*body.actions, *body.end_actions] if x.type in ("switch", "script")])
    except ha.NotAllowed as exc:
        raise HTTPException(422, detail={"code": "not_allowed", "message": str(exc)}) from exc


@router.post("", response_model=AutomationOut, status_code=201)
async def create(body: AutomationIn, request: Request, user: User = Depends(require_role(Role.admin)),
                 db: AsyncSession = Depends(get_db)):
    _check_refs(request, body)
    await _check_targets(db, body)
    count = (await db.execute(select(func.count()).select_from(Automation))).scalar_one()
    a = Automation(id=uuid.uuid4(), position=count, created_by=user.id, runtime={})
    engine.apply(a, body)
    db.add(a)
    audit.record(db, "automations.created", actor_id=user.id, target=str(a.id), detail={"name": a.name})
    await db.commit()
    await _refresh_watch(db)
    await engine.evaluate(db, request.app.state.registry, changed=engine.entity_ids(body))  # learn current states
    await db.refresh(a)
    return engine.to_out(a)


class Order(BaseModel):
    ids: list[uuid.UUID] = Field(max_length=500)


@router.put("/order", status_code=204)
async def reorder(body: Order, _: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)) -> None:
    for i, aid in enumerate(body.ids):
        a = await db.get(Automation, aid)
        if a is not None:
            a.position = i
    await db.commit()


@router.put("/{aid}", response_model=AutomationOut)
async def update(aid: uuid.UUID, body: AutomationIn, request: Request, user: User = Depends(require_role(Role.admin)),
                 db: AsyncSession = Depends(get_db)):
    _check_refs(request, body)
    await _check_targets(db, body)
    a = await _get(db, aid)
    if a.active_since is not None:  # changed while running: finish the old version first
        await engine.stop(db, request.app.state.registry, a)
    engine.apply(a, body)
    audit.record(db, "automations.updated", actor_id=user.id, target=str(a.id), detail={"name": a.name})
    await db.commit()
    await _refresh_watch(db)
    await engine.evaluate(db, request.app.state.registry, changed=engine.entity_ids(body))
    await db.refresh(a)
    return engine.to_out(a)


@router.delete("/{aid}", status_code=204)
async def delete(aid: uuid.UUID, request: Request, user: User = Depends(require_role(Role.admin)),
                 db: AsyncSession = Depends(get_db)) -> None:
    a = await _get(db, aid)
    if a.active_since is not None:
        await engine.stop(db, request.app.state.registry, a)
    audit.record(db, "automations.deleted", actor_id=user.id, target=str(a.id), detail={"name": a.name})
    await db.delete(a)
    await db.commit()
    await _refresh_watch(db)


@router.post("/{aid}/run")
async def run(aid: uuid.UUID, request: Request, user: User = Depends(require_role(Role.admin)),
              db: AsyncSession = Depends(get_db)) -> dict:
    """Run the actions now, without checking the conditions ('Try it'). With an end, it runs until Stop or End after."""
    a = await _get(db, aid)
    audit.record(db, "automations.run", actor_id=user.id, target=str(a.id), detail={"name": a.name})
    result = await engine.run_now(db, request.app.state.registry, a)
    return {"result": result}


@router.post("/{aid}/stop")
async def stop(aid: uuid.UUID, request: Request, user: User = Depends(require_role(Role.admin)),
               db: AsyncSession = Depends(get_db)) -> dict:
    a = await _get(db, aid)
    audit.record(db, "automations.stopped", actor_id=user.id, target=str(a.id), detail={"name": a.name})
    await engine.stop(db, request.app.state.registry, a)
    return {"result": a.last_result}


@router.post("/evaluate", status_code=204)
async def evaluate_now(request: Request, _: User = Depends(require_role(Role.admin)),
                       db: AsyncSession = Depends(get_db)) -> None:
    """Check every automation now (tests, and right after editing)."""
    await _refresh_watch(db)
    await engine.evaluate(db, request.app.state.registry)


@router.get("/options")
async def options(request: Request, _: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)) -> dict:
    """What the editor can pick from: sensors (smart devices), lights, scenes, speakers, and today's sun times."""
    from rvcc.modules import compass

    reg = request.app.state.registry
    _registry_ref["registry"] = reg
    out: dict = {"sensors": [], "lights": [], "scenes": [], "speakers": [], "presets": []}
    if reg.is_enabled("smart_devices"):
        from rvcc.modules.smart_devices import first
        from rvcc.modules.smart_devices.models import SmartDevice

        for d in (await db.execute(select(SmartDevice).where(SmartDevice.enabled.is_(True))
                                   .order_by(SmartDevice.position, SmartDevice.name))).scalars():
            for role in ("contact", "leak", "temperature", "humidity"):
                eid = first(d.entities, role)
                if eid:
                    out["sensors"].append({"key": d.key, "name": d.name, "room": d.room, "device_type": d.device_type,
                                           "role": role, "entity_id": eid})
    if reg.is_enabled("compass"):
        snap = await compass.snapshot(db, reg, "admin", include_hidden=True)
        s = compass.settings_from(reg)
        for v in snap["devices"]:
            if v["submodule"] != "lighting":
                continue
            d = s.device(v["key"])
            caps = v.get("color") or {}
            out["lights"].append({
                "key": v["key"], "name": v["name"], "room": v["room"], "kind": v["kind"],
                "dimmable": "brightness" in compass.KINDS[d.kind].controls if d else False,
                "color": bool(caps.get("supports_color")), "white": bool(caps.get("supports_color_temp")),
                "min_kelvin": caps.get("min_kelvin"), "max_kelvin": caps.get("max_kelvin"),
                "is_on": v.get("is_on"), "can_control": v.get("can_control"),
                "blocked": (v.get("control_blocked") or {}).get("message"),
            })
        out["scenes"] = [sc.model_dump(mode="json") for sc in sorted(s.scenes, key=lambda x: (x.order, x.name))]
        out["presets"] = [p.model_dump(mode="json") for p in s.light_presets]
    if reg.is_enabled("announcements"):
        from rvcc.modules import announcements as ann

        out["speakers"] = [{"key": d.key, "name": d.name, "enabled": d.enabled} for d in ann.settings_from(reg).destinations]
    out["sun"] = await sun_info(db, reg)
    return out


async def sun_info(db: AsyncSession, reg) -> dict:
    now = engine.now_utc()
    lat, lon, _ = await engine.position(db, reg)
    ctx = await engine.context(db, reg, set(), now)
    if lat is None or lon is None:
        return {"known": False, "timezone": str(ctx.tz)}
    t = sun.today(now, lat, lon, ctx.tz)
    fmt = lambda d: d.astimezone(ctx.tz).strftime("%H:%M") if d else None  # noqa: E731
    return {"known": True, "timezone": str(ctx.tz), "sunrise": fmt(t["sunrise"]), "sunset": fmt(t["sunset"]),
            "dark": t["dark"], "now": now.astimezone(ctx.tz).strftime("%H:%M")}


@router.get("/sun")
async def sun_now(request: Request, _: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)) -> dict:
    return await sun_info(db, request.app.state.registry)


@router.get("/pause")
async def pause(request: Request, _: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)) -> dict:
    """Are automations waiting because the RV is travelling? watching: is there a GPS that can tell?"""
    reg = request.app.state.registry
    h = await motion.hold(db, reg, engine.now_utc())
    s = (reg.settings_for("location") or {}) if reg.is_enabled("location") else {}
    return {"paused": h is not None, "moving": h is not None and h.moving, "until": h.until if h else None,
            "turned_on": bool(s.get("pause_while_moving", True)), "watching": s.get("provider") in motion.SOURCES}


manifest = ModuleManifest(
    id=MODULE, name="Automations", version="0.28.0",
    description="Your own rules: when a sensor changes (a hatch opens), at sunset or sunrise, at a time or on an "
                "alert, and only if it's dark or within hours you pick, turn lights on or off, set a color, flash "
                "a light, run a lighting scene, switch a plug, say something on the speakers or start a Home "
                "Assistant script, and put everything back afterwards. Also edits the lighting scenes.",
    depends_on=("homeassistant",), settings_model=AutomationSettings,
    nav=[NavEntry(id="automations.page", label="Automations", path="/automations", icon="zap", min_role="admin")],
    router=router,
    jobs=[JobSpec(name="tick", interval_seconds=5, run=tick, interval_setting="check_seconds")],
    event_handlers={"alert.raised": _on_alert},
)
