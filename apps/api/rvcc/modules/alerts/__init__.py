"""Alerts: raises and clears alerts from equipment thresholds and weather warnings.

Thresholds live on each piece of equipment (warn/critical above/below, or alert_when for
on/off sensors), in canonical units (%, °C, W, V). Nothing is hardcoded. An alert clears by
itself when the condition goes away; acknowledging it only records that someone saw it.
"""

import logging
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.contract import AlertCondition, CardSpec, JobContext, JobSpec, ModuleManifest
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import emit
from rvcc.core.models import Role, User
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.models import Alert, Equipment

log = logging.getLogger("rvcc.alerts")

SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}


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
    from rvcc.modules.maintenance.models import Item, Vehicle

    if level == "off":
        return []
    want = ["overdue"] if level == "overdue" else ["overdue", "due_soon"]
    rows = (await session.execute(select(Item, Vehicle.name).join(Vehicle, Vehicle.id == Item.vehicle_id)
                                  .where(Item.active.is_(True), Item.last_status.in_(want)))).all()
    return [Condition(f"maintenance:{it.id}", "warning" if it.last_status == "overdue" else "info",
                      f"Maintenance: {it.name} ({vehicle})", it.status_detail, "maintenance", str(it.id))
            for it, vehicle in rows]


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

    active = {a.key: a for a in (await session.execute(select(Alert).where(Alert.cleared_at.is_(None)))).scalars()}
    changed = False
    for key, a in active.items():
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
            changed = True
    for key, c in found.items():
        if key not in active:
            a = Alert(id=uuid.uuid4(), key=key, severity=c.severity, title=c.title, detail=c.detail,
                      module=c.module, entity_id=c.entity_id, raised_at=at)
            session.add(a)
            emit(session, "alert.raised", {"id": str(a.id), "key": key, "severity": c.severity, "title": c.title})
            changed = True
    if changed:
        await session.commit()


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
    id="alerts", name="Alerts", version="0.7.0",
    description="Raises and clears alerts from equipment thresholds, weather warnings, internet failover, Starlink, Wi-Fi, "
                "propane, Home Assistant "
                "and overdue maintenance.",
    depends_on=("control_center",), settings_model=AlertSettings,
    cards=[CardSpec(id="alerts.card", title="Alerts", default_order=5)],
    router=router,
    jobs=[JobSpec(name="evaluate", interval_seconds=15, run=run_checks,
                  interval_setting="check_seconds")],
)
