"""Alerts: raises and clears alerts from equipment thresholds and weather warnings.

Thresholds live on each piece of equipment (warn/critical above/below, or alert_when for
on/off sensors), in canonical units (%, °C, W, V). Nothing is hardcoded. An alert clears by
itself when the condition goes away; acknowledging it only records that someone saw it.

Custom alerts (rules.py): admins add rules on Home Assistant entities, and actions (flash a
light, switch a light, start a Home Assistant script) that run when an alert is raised. Adults
can also post a manual alert ("Propane delivery at 3 PM"); it stays until someone clears it.
"""

import logging
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core import audit
from rvcc.core.contract import AlertCondition, CardSpec, JobContext, JobSpec, ModuleManifest
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import emit
from rvcc.core.models import Role, User
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.models import Alert, Equipment

from . import rules as alert_rules
from .models import AlertRule

log = logging.getLogger("rvcc.alerts")

SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}
MANUAL = "manual:"  # key prefix of alerts posted by hand; only a person clears them


class AlertSettings(BaseModel):
    weather_alerts: bool = Field(True, title="Raise alerts for weather warnings")
    check_seconds: int = Field(15, ge=5, le=600, title="Check every (seconds)")


Condition = AlertCondition  # modules can report their own conditions (ModuleManifest.alert_conditions)


def _fmt(v: float, unit: str | None, imperial: bool = False) -> str:
    if unit == "°C" and imperial:
        v, unit = v * 9 / 5 + 32, "°F"
    if unit in ("°C", "°F"):
        v = round(v)
    return f"{v:g}{'' if unit in (None, '%', '°C', '°F') else ' '}{unit or ''}"


def equipment_conditions(e: Equipment, v: telemetry.ReadingView, imperial: bool = False) -> list[Condition]:
    """Pure: the alert conditions one reading currently meets."""
    if v.status not in ("live", "demo"):
        return []  # never alert on a stale or missing value; the card shows that state instead
    cfg, value = e.config or {}, v.value
    if isinstance(value, bool):
        want = cfg.get("alert_when")
        if want is not None and value == bool(want):
            what = {"leak": "Leak detected", "door": "Open"}.get(e.kind, "Triggered")
            sev = "critical" if e.kind == "leak" else "warning"
            return [Condition(f"equipment:{e.id}", sev, f"{e.name}: {what}", "", e.module, e.id)]
        return []
    if not isinstance(value, (int, float)):
        return []
    checks = [
        ("critical", "critical_above", lambda t: value >= t, "at or above"),
        ("critical", "critical_below", lambda t: value <= t, "at or below"),
        ("warning", "warn_above", lambda t: value >= t, "at or above"),
        ("warning", "warn_below", lambda t: value <= t, "at or below"),
    ]
    for sev, field, hit, words in checks:  # the most severe match wins
        t = cfg.get(field)
        if isinstance(t, (int, float)) and hit(t):
            shown = _fmt(value, v.unit, imperial)
            detail = f"{shown} is {words} {_fmt(t, v.unit, imperial)}"
            return [Condition(f"equipment:{e.id}", sev, f"{e.name}: {shown}", detail, e.module, e.id)]
    return []


def weather_conditions(v: telemetry.ReadingView) -> list[Condition]:
    if v.status not in ("live", "demo") or not isinstance(v.value, dict):
        return []
    out = []
    for a in v.value.get("alerts") or []:
        sev = a.get("severity") if a.get("severity") in SEVERITY_RANK else "warning"
        out.append(Condition(f"weather:{a.get('id') or a.get('event')}", sev, a.get("event") or "Weather alert",
                             a.get("headline") or "", "weather", "weather.current"))
    return out


# Dish flags that are routine notices, not problems: shown as info with a plain explanation.
STARLINK_INFO_ALERTS: dict[str, tuple[str, str]] = {
    "install_pending": ("Starlink: firmware ready for update",
                        "The dish has downloaded a firmware update and will install it on its own, usually while idle "
                        "(often overnight). Installing reboots the dish briefly. This clears once the update is in."),
}


# Dish flags about its Ethernet link. The dish sometimes keeps one of these set after a short link
# drop (for example the router's WAN port renegotiating) until it is rebooted. When the dish is
# connected and its internet is actually reaching the RV router, the flag is wrong, so it is shown
# as an info notice instead of a warning.
STARLINK_LINK_ALERTS: dict[str, tuple[str, str]] = {
    "no_ethernet_link": ("Starlink: dish reports no Ethernet link (internet is working)",
                         "The dish says its Ethernet link is down, but it is connected and the RV router is getting "
                         "internet through it, so the flag looks stuck. It often follows a brief cable or router-port "
                         "drop. Nothing needs doing; rebooting the dish clears it."),
}


def _starlink_link_works(dish: dict, net: telemetry.ReadingView | None) -> bool:
    """True when the dish is connected and the RV router's Starlink WAN is up (or no router data says otherwise)."""
    if dish.get("state") != "CONNECTED" and not dish.get("connected"):
        return False
    if net is None or net.status not in ("live", "demo") or not isinstance(net.value, dict):
        return True  # we just read the dish over that same link, and it reports being connected
    wans = [w for w in net.value.get("wans") or [] if "starlink" in str(w.get("name", "")).lower()]
    return not wans or any(w.get("state") == "up" for w in wans)


def connectivity_conditions(views: dict[str, telemetry.ReadingView]) -> list[Condition]:
    """Internet failover, Starlink dish alerts and Wi-Fi access points that dropped off."""
    out: list[Condition] = []
    net = views.get("network.status")
    if net and net.status in ("live", "demo") and isinstance(net.value, dict):
        if net.value.get("active_wan") is None and net.value.get("wans"):
            out.append(Condition("network:offline", "warning", "No internet connection", "", "network", "network.status"))
        elif net.value.get("failover_active"):
            out.append(Condition("network:failover", "info", f"Using backup internet: {net.value.get('active_wan')}",
                                 "The primary connection is down.", "network", "network.status"))
    sl = views.get("starlink.status")
    if sl and sl.status in ("live", "demo") and isinstance(sl.value, dict):
        for a in sl.value.get("alerts") or []:
            if a in STARLINK_INFO_ALERTS:
                title, detail = STARLINK_INFO_ALERTS[a]
                out.append(Condition(f"starlink:{a}", "info", title, detail, "starlink", "starlink.status"))
                continue
            if a in STARLINK_LINK_ALERTS and _starlink_link_works(sl.value, net):
                title, detail = STARLINK_LINK_ALERTS[a]
                out.append(Condition(f"starlink:{a}", "info", title, detail, "starlink", "starlink.status"))
                continue
            out.append(Condition(f"starlink:{a}", "warning", f"Starlink: {a.replace('_', ' ')}", "", "starlink", "starlink.status"))
    wifi = views.get("unifi.status")
    if wifi and wifi.status in ("live", "demo") and isinstance(wifi.value, dict):
        for d in wifi.value.get("devices") or []:
            if d.get("is_ap") and d.get("state") not in ("online", None):
                out.append(Condition(f"unifi:{d.get('id')}", "warning", f"Wi-Fi access point offline: {d.get('name')}",
                                     "", "unifi", "unifi.status"))
    return out


async def maintenance_conditions(session: AsyncSession, level: str) -> list[Condition]:
    """Overdue (and optionally due soon) maintenance, from the status the maintenance module stored."""
    from rvcc.modules.maintenance.models import GENERAL_KIND, Item, Vehicle

    if level == "off":
        return []
    want = ["overdue"] if level == "overdue" else ["overdue", "due_soon"]
    rows = (await session.execute(select(Item, Vehicle.name, Vehicle.kind).join(Vehicle, Vehicle.id == Item.vehicle_id)
                                  .where(Item.active.is_(True), Item.last_status.in_(want)))).all()
    return [Condition(f"maintenance:{it.id}", "warning" if it.last_status == "overdue" else "info",
                      f"Maintenance: {it.name}" + ("" if kind == GENERAL_KIND else f" ({vehicle})"),
                      it.status_detail, "maintenance", str(it.id))
            for it, vehicle, kind in rows]


async def evaluate(session: AsyncSession, registry, settings: AlertSettings) -> None:
    equipment = (await session.execute(select(Equipment).where(Equipment.enabled.is_(True)))).scalars().all()
    equipment = [e for e in equipment if registry is None or registry.is_enabled(e.module)]
    if registry is not None and registry.is_enabled("propane"):  # the propane module alerts on its own tanks
        equipment = [e for e in equipment if not (e.kind == "tank" and (e.config or {}).get("tank_type") == "propane")]
    extra = ["weather.current", "network.status", "starlink.status", "unifi.status"]
    ids = [e.id for e in equipment] + extra
    rows = await telemetry.latest(session, ids)
    at = telemetry.now()
    found: dict[str, Condition] = {}
    imperial = registry is not None and registry.settings_for("control_center").get("units", "imperial") == "imperial"
    for e in equipment:
        for c in equipment_conditions(e, telemetry.view(e.id, rows.get(e.id), at), imperial):
            found[c.key] = c
    views = {k: telemetry.view(k, rows.get(k), at) for k in extra[1:]
             if registry is None or registry.is_enabled(k.split(".")[0])}
    for c in connectivity_conditions(views):
        found[c.key] = c
    if settings.weather_alerts and (registry is None or registry.is_enabled("weather")):
        for c in weather_conditions(telemetry.view("weather.current", rows.get("weather.current"), at)):
            found[c.key] = c

    if registry is None or registry.is_enabled("maintenance"):
        level = (registry.settings_for("maintenance") if registry else {}).get("alert_level", "overdue")
        for c in await maintenance_conditions(session, level):
            found[c.key] = c

    for m in (registry.manifests.values() if registry is not None else []):
        if m.alert_conditions is not None and registry.is_enabled(m.id):
            try:
                for c in await m.alert_conditions(session, registry):
                    found[c.key] = c
            except Exception:  # one module's checks must not stop the others
                log.exception("alert conditions of %s failed", m.id)
                await session.rollback()
                return  # keep current alerts as they are rather than clearing them all

    try:
        for c in await alert_rules.conditions(session, registry, at):
            found[c.key] = c
    except Exception:
        log.exception("custom alert rules failed")
        await session.rollback()
        return

    active = {a.key: a for a in (await session.execute(select(Alert).where(Alert.cleared_at.is_(None)))).scalars()}
    changed = bool(session.dirty)  # rule timers
    raised: list[dict] = []
    for key, a in active.items():
        if key.startswith(MANUAL):
            continue  # cleared by a person, never by the checks
        c = found.get(key)
        if c is None:
            a.cleared_at = at
            emit(session, "alert.cleared", {"id": str(a.id), "key": key, "title": a.title})
            changed = True
        elif c.severity != a.severity or c.title != a.title or c.detail != a.detail:
            escalated = SEVERITY_RANK[c.severity] > SEVERITY_RANK[a.severity]
            a.severity, a.title, a.detail = c.severity, c.title, c.detail
            if escalated:  # a worse condition needs to be seen again
                a.acknowledged_by = a.acknowledged_at = None
                emit(session, "alert.raised", {"id": str(a.id), "key": key, "severity": a.severity, "title": a.title})
                raised.append(_raised(a))
            changed = True
    for key, c in found.items():
        if key not in active:
            a = Alert(id=uuid.uuid4(), key=key, severity=c.severity, title=c.title, detail=c.detail,
                      module=c.module, entity_id=c.entity_id, raised_at=at)
            session.add(a)
            emit(session, "alert.raised", {"id": str(a.id), "key": key, "severity": c.severity, "title": c.title})
            raised.append(_raised(a))
            changed = True
    if changed:
        await session.commit()
    await alert_rules.dispatch(session, registry, raised, at)


def _raised(a: Alert) -> dict:
    return {"key": a.key, "title": a.title, "detail": a.detail, "severity": a.severity, "module": a.module}


async def run_checks(ctx: JobContext) -> None:
    async with database.session() as session:
        await evaluate(session, ctx.registry, AlertSettings.model_validate(ctx.settings))


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    key: str
    severity: str
    title: str
    detail: str
    module: str
    entity_id: str | None
    raised_at: datetime
    cleared_at: datetime | None
    acknowledged_by: uuid.UUID | None
    acknowledged_at: datetime | None


router = APIRouter(prefix="/api/alerts", tags=["alerts"])


@router.get("", response_model=list[AlertOut])
async def list_alerts(include_cleared: bool = Query(False), limit: int = Query(100, ge=1, le=500),
                      _: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    q = select(Alert)
    if not include_cleared:
        q = q.where(Alert.cleared_at.is_(None))
    rows = (await db.execute(q.order_by(Alert.raised_at.desc()).limit(limit))).scalars().all()
    return sorted(rows, key=lambda a: (a.cleared_at is not None, -SEVERITY_RANK.get(a.severity, 0),
                                       -a.raised_at.timestamp()))


@router.post("/ack-all")
async def acknowledge_all(user: User = Depends(require_role(Role.member)), db: AsyncSession = Depends(get_db)) -> dict:
    """Mark every active alert as seen (the alerts indicator does this when opened)."""
    rows = (await db.execute(select(Alert).where(Alert.cleared_at.is_(None), Alert.acknowledged_at.is_(None)))).scalars().all()
    at = telemetry.now()
    for a in rows:
        a.acknowledged_by, a.acknowledged_at = user.id, at
    if rows:
        emit(db, "alert.acknowledged", {"ids": [str(a.id) for a in rows], "by": str(user.id)})
        await db.commit()
    return {"acknowledged": len(rows)}


class ManualAlertIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    detail: str = Field("", max_length=1000)
    severity: Literal["info", "warning", "critical"] = "info"


@router.post("/manual", response_model=AlertOut, status_code=201)
async def post_manual(body: ManualAlertIn, request: Request, user: User = Depends(require_role(Role.adult)),
                      db: AsyncSession = Depends(get_db)):
    """An alert posted by hand. It stays until someone clears it, and runs matching alert actions."""
    at = telemetry.now()
    a = Alert(id=uuid.uuid4(), key=f"{MANUAL}{uuid.uuid4()}", severity=body.severity, title=body.title.strip(),
              detail=body.detail.strip(), module="manual", entity_id=None, raised_at=at)
    db.add(a)
    emit(db, "alert.raised", {"id": str(a.id), "key": a.key, "severity": a.severity, "title": a.title})
    audit.record(db, "alert.manual", actor_id=user.id, target=f"alert:{a.id}", detail={"title": a.title})
    await db.commit()
    await db.refresh(a)
    await alert_rules.dispatch(db, request.app.state.registry, [_raised(a)], at)
    return a


@router.post("/{alert_id}/clear", response_model=AlertOut)
async def clear_manual(alert_id: uuid.UUID, user: User = Depends(require_role(Role.adult)),
                       db: AsyncSession = Depends(get_db)):
    a = await db.get(Alert, alert_id)
    if a is None:
        raise HTTPException(404, "Alert not found")
    if not a.key.startswith(MANUAL):
        raise HTTPException(409, detail={"code": "clears_itself",
                                         "message": "This alert clears by itself when the condition goes away."})
    if a.cleared_at is None:
        a.cleared_at = telemetry.now()
        emit(db, "alert.cleared", {"id": str(a.id), "key": a.key, "title": a.title})
        audit.record(db, "alert.cleared", actor_id=user.id, target=f"alert:{a.id}")
        await db.commit()
        await db.refresh(a)
    return a


# ---- custom rules ------------------------------------------------------------------------------
@router.get("/rules", response_model=list[alert_rules.RuleOut])
async def list_rules(_: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)):
    return [alert_rules.to_out(r) for r in await alert_rules.all_rules(db)]


@router.post("/rules", response_model=alert_rules.RuleOut, status_code=201)
async def create_rule(body: alert_rules.RuleIn, user: User = Depends(require_role(Role.admin)),
                      db: AsyncSession = Depends(get_db)):
    count = len(await alert_rules.all_rules(db))
    r = AlertRule(id=uuid.uuid4(), created_by=user.id, position=count)
    alert_rules.apply(r, body)
    db.add(r)
    audit.record(db, "alert_rule.created", actor_id=user.id, target=f"alert_rule:{r.id}", detail={"name": r.name})
    await db.commit()
    await db.refresh(r)
    return alert_rules.to_out(r)


async def _rule(db: AsyncSession, rule_id: uuid.UUID) -> AlertRule:
    r = await db.get(AlertRule, rule_id)
    if r is None:
        raise HTTPException(404, "Rule not found")
    return r


@router.put("/rules/{rule_id}", response_model=alert_rules.RuleOut)
async def update_rule(rule_id: uuid.UUID, body: alert_rules.RuleIn, user: User = Depends(require_role(Role.admin)),
                      db: AsyncSession = Depends(get_db)):
    r = await _rule(db, rule_id)
    alert_rules.apply(r, body)
    audit.record(db, "alert_rule.updated", actor_id=user.id, target=f"alert_rule:{r.id}", detail={"name": r.name})
    await db.commit()
    await db.refresh(r)
    return alert_rules.to_out(r)


@router.delete("/rules/{rule_id}", status_code=204)
async def delete_rule(rule_id: uuid.UUID, user: User = Depends(require_role(Role.admin)),
                      db: AsyncSession = Depends(get_db)) -> None:
    r = await _rule(db, rule_id)
    audit.record(db, "alert_rule.deleted", actor_id=user.id, target=f"alert_rule:{r.id}", detail={"name": r.name})
    await db.delete(r)
    # Its alert (if raised) clears on the next check because the condition is no longer reported.
    await db.commit()


@router.post("/rules/{rule_id}/test")
async def test_rule(rule_id: uuid.UUID, request: Request, user: User = Depends(require_role(Role.admin)),
                    db: AsyncSession = Depends(get_db)) -> dict:
    r = await _rule(db, rule_id)
    if not r.actions:
        raise HTTPException(400, detail={"code": "no_actions", "message": "This rule has no actions to test."})
    audit.record(db, "alert_rule.tested", actor_id=user.id, target=f"alert_rule:{r.id}")
    await db.commit()
    result = await alert_rules.test_rule(request.app.state.registry, r)
    return {"result": result}


@router.post("/{alert_id}/ack", response_model=AlertOut)
async def acknowledge(alert_id: uuid.UUID, user: User = Depends(require_role(Role.member)),
                      db: AsyncSession = Depends(get_db)):
    a = await db.get(Alert, alert_id)
    if a is None:
        raise HTTPException(404, "Alert not found")
    if a.acknowledged_at is None:
        a.acknowledged_by, a.acknowledged_at = user.id, telemetry.now()
        emit(db, "alert.acknowledged", {"id": str(a.id), "by": str(user.id)})
        await db.commit()
        await db.refresh(a)
    return a


@router.post("/evaluate", status_code=204)
async def evaluate_now(request: Request, _: User = Depends(require_role(Role.admin)),
                       db: AsyncSession = Depends(get_db)) -> None:
    """Run the checks immediately (used after editing thresholds, and by tests)."""
    registry = request.app.state.registry
    await evaluate(db, registry, AlertSettings.model_validate(registry.settings_for("alerts")))


manifest = ModuleManifest(
    id="alerts", name="Alerts", version="0.14.0",
    description="Raises and clears alerts from equipment thresholds, weather warnings, internet failover, Starlink, Wi-Fi, "
                "propane, Home Assistant, overdue maintenance and your own custom rules, and can flash a light "
                "or start a Home Assistant script when an alert is raised.",
    depends_on=("control_center",), settings_model=AlertSettings,
    cards=[CardSpec(id="alerts.card", title="Alerts", default_order=5)],
    router=router,
    jobs=[JobSpec(name="evaluate", interval_seconds=15, run=run_checks,
                  interval_setting="check_seconds")],
)
