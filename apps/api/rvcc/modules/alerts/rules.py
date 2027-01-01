"""Custom alert rules and alert actions.

Two kinds of rule, both made by admins in the app (nothing is hardcoded):

* entity rules raise their own alert while a Home Assistant entity meets a condition
  ("Fridge temperature above 45 for 10 minutes"), and clear it when it no longer does;
* alert rules don't raise anything: they run their actions whenever another alert of at least
  a given severity is raised ("flash the kitchen light on any critical alert").

Actions go through the Home Assistant module's allow-listed call_service(): flash a light, turn a
light or switch on or off, or start a Home Assistant script (which can do anything the household
set up in Home Assistant, and gets the alert's title, detail and severity as variables), or speak a
message on the Announcements module's speakers ("announce", for example on the Sonos). Actions
run in the background, never block the alert check, and respect a cool-down so a flapping sensor
doesn't keep flashing the lights.
"""

import asyncio
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.contract import AlertCondition
from rvcc.db import db as database

from .models import AlertRule

log = logging.getLogger("rvcc.alerts.rules")

SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}
UNAVAILABLE = ("unavailable", "unknown", "none", "")
MODULE = "alerts"  # module of the alerts entity rules raise


# ---- schemas -------------------------------------------------------------------------------------
class Action(BaseModel):
    type: Literal["flash", "turn_on", "turn_off", "script", "announce"]
    entity_id: str = Field("", max_length=255)  # not used by announce
    times: int = Field(3, ge=1, le=10)  # flash: on/off cycles
    seconds: float = Field(1.5, ge=0.5, le=10)  # flash: time each way
    brightness_pct: int | None = Field(None, ge=1, le=100)  # turn_on (lights)
    # announce: speak a message on announcement destinations (Sonos speakers...). Empty = every enabled one.
    destinations: list[str] = Field(default_factory=list, max_length=20)
    message: str = Field("", max_length=300)  # {title} {detail} {severity} {module} {entity}; empty = the alert's title

    @model_validator(mode="after")
    def _domain(self) -> "Action":
        if self.type == "announce":
            self.entity_id = ""
            self.destinations = list(dict.fromkeys(d.strip() for d in self.destinations if d.strip()))
            self.message = self.message.strip()
            return self
        domain = self.entity_id.split(".", 1)[0]
        ok = {"flash": ("light", "switch"), "turn_on": ("light", "switch"), "turn_off": ("light", "switch"),
              "script": ("script",)}[self.type]
        if domain not in ok or "." not in self.entity_id:
            raise ValueError(f"{self.type} needs a {' or '.join(ok)} entity, not {self.entity_id!r}")
        if self.brightness_pct is not None and domain != "light":
            self.brightness_pct = None
        return self


class RuleIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    enabled: bool = True
    trigger: Literal["entity", "alert"] = "entity"
    severity: Literal["info", "warning", "critical"] = "warning"
    entity_id: str | None = Field(None, max_length=255)
    operator: Literal["above", "below", "equals", "not_equals", "unavailable"] = "above"
    value: str = Field("", max_length=120)
    for_minutes: float = Field(0, ge=0, le=24 * 60)
    modules: list[str] = Field(default_factory=list, max_length=40)
    detail: str = Field("", max_length=500)
    actions: list[Action] = Field(default_factory=list, max_length=8)
    cooldown_minutes: int = Field(10, ge=0, le=24 * 60)

    @field_validator("name", "value", "detail")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @model_validator(mode="after")
    def _check(self) -> "RuleIn":
        if self.trigger == "entity":
            if not self.entity_id or "." not in self.entity_id:
                raise ValueError("Choose the Home Assistant entity to watch.")
            if self.operator in ("above", "below"):
                try:
                    float(self.value)
                except ValueError:
                    raise ValueError("Above and below need a number.") from None
            elif self.operator in ("equals", "not_equals") and not self.value:
                raise ValueError("Enter the state to compare with (for example on, off or open).")
        elif not self.actions:
            raise ValueError("A rule for other alerts needs at least one action.")
        return self


class RuleOut(RuleIn):
    id: uuid.UUID
    condition_since: datetime | None
    last_fired_at: datetime | None
    last_result: str | None
    position: int


def to_out(r: AlertRule) -> RuleOut:
    return RuleOut(id=r.id, name=r.name, enabled=r.enabled, trigger=r.trigger, severity=r.severity,
                   entity_id=r.entity_id, operator=r.operator, value=r.value, for_minutes=r.for_minutes,
                   modules=list(r.modules or []), detail=r.detail, actions=[Action(**a) for a in r.actions or []],
                   cooldown_minutes=r.cooldown_minutes, condition_since=r.condition_since,
                   last_fired_at=r.last_fired_at, last_result=r.last_result, position=r.position)


def apply(r: AlertRule, body: RuleIn) -> None:
    for k in ("name", "enabled", "trigger", "severity", "entity_id", "operator", "value", "for_minutes", "modules",
              "detail", "cooldown_minutes"):
        setattr(r, k, getattr(body, k))
    r.actions = [a.model_dump() for a in body.actions]
    r.condition_since = None  # re-arm after an edit


def rule_key(rule_id: uuid.UUID | str) -> str:
    return f"rule:{rule_id}"


# ---- conditions ----------------------------------------------------------------------------------
def _num(s: str | None) -> float | None:
    try:
        v = float(str(s))
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def matches(operator: str, threshold: str, state: str | None, found: bool = True) -> bool:
    """Pure: does an entity state meet the rule's condition? Unavailable states only match 'unavailable'."""
    st = (state or "").strip()
    unavailable = not found or st.lower() in UNAVAILABLE
    if operator == "unavailable":
        return unavailable
    if unavailable:
        return False  # never alert on a missing value (the card shows that state instead)
    if operator in ("above", "below"):
        v, t = _num(st), _num(threshold)
        if v is None or t is None:
            return False
        return v > t if operator == "above" else v < t
    same = st.lower() == threshold.strip().lower()
    return same if operator == "equals" else not same


OP_WORDS = {"above": "is above", "below": "is below", "equals": "is", "not_equals": "is not", "unavailable": "is unavailable"}


async def conditions(session: AsyncSession, registry, now: datetime) -> list[AlertCondition]:
    """Alert conditions of enabled entity rules (after their 'for' time). Updates rule timers."""
    from rvcc.modules.homeassistant import cache as ha_cache

    rules = (await session.execute(select(AlertRule).where(AlertRule.enabled.is_(True),
                                                           AlertRule.trigger == "entity"))).scalars().all()
    if not rules:
        return []
    ha_on = registry is None or registry.is_enabled("homeassistant")
    states = await ha_cache.get_states(session, [r.entity_id for r in rules if r.entity_id]) if ha_on else {}
    out: list[AlertCondition] = []
    for r in rules:
        row = states.get(r.entity_id or "")
        if not ha_on or row is None and r.operator != "unavailable":
            hit = False  # Home Assistant off or not read yet: nothing to judge
        else:
            hit = matches(r.operator, r.value, row.state if row else None, bool(row and row.present))
        if not hit:
            r.condition_since = None
            continue
        if r.condition_since is None:
            r.condition_since = now
        if now - r.condition_since < timedelta(minutes=r.for_minutes):
            continue
        name = (row.friendly_name if row else None) or r.entity_id
        shown = f"{row.state}{(' ' + row.unit) if row and row.unit else ''}" if row and row.present else "unavailable"
        detail = r.detail or f"{name} {OP_WORDS[r.operator]}" + (
            f" {r.value}" if r.operator not in ("unavailable",) else "") + (
            f" (now {shown})" if r.operator in ("above", "below", "not_equals") else "")
        out.append(AlertCondition(rule_key(r.id), r.severity, r.name, detail, MODULE, r.entity_id))
    return out


# ---- actions -------------------------------------------------------------------------------------
_tasks: set[asyncio.Task] = set()
_sleep = asyncio.sleep  # replaced in tests


async def wait_for_actions() -> None:
    """Tests: wait until background actions are done."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


async def _call(session: AsyncSession, registry, domain: str, service: str, data: dict) -> None:
    from rvcc.modules.homeassistant import call_service

    await call_service(session, registry, domain, service, data)


async def run_action(session: AsyncSession, registry, a: Action, alert: dict) -> None:
    from rvcc.modules.homeassistant import cache as ha_cache

    domain = a.entity_id.split(".", 1)[0]
    if a.type == "announce":
        await announce(session, registry, a, alert)
    elif a.type == "script":
        await _call(session, registry, "script", "turn_on", {"entity_id": a.entity_id, "variables": {
            "title": alert.get("title", ""), "detail": alert.get("detail", ""),
            "severity": alert.get("severity", ""), "key": alert.get("key", ""), "module": alert.get("module", "")}})
    elif a.type == "turn_on":
        data: dict[str, Any] = {"entity_id": a.entity_id}
        if a.brightness_pct is not None:
            data["brightness_pct"] = a.brightness_pct
        await _call(session, registry, domain, "turn_on", data)
    elif a.type == "turn_off":
        await _call(session, registry, domain, "turn_off", {"entity_id": a.entity_id})
    else:  # flash, then put it back the way it was
        row = (await ha_cache.get_states(session, [a.entity_id])).get(a.entity_id)
        was_on = bool(row and (row.state or "").lower() == "on")
        bright = (row.attributes or {}).get("brightness") if row and was_on else None
        for _ in range(a.times):
            await _call(session, registry, domain, "turn_off" if was_on else "turn_on", {"entity_id": a.entity_id})
            await _sleep(a.seconds)
            await _call(session, registry, domain, "turn_on" if was_on else "turn_off", {"entity_id": a.entity_id})
            await _sleep(a.seconds)
        if was_on and domain == "light" and isinstance(bright, (int, float)) and bright > 0:
            await _call(session, registry, "light", "turn_on",
                        {"entity_id": a.entity_id, "brightness_pct": max(1, min(100, round(bright / 255 * 100)))})


async def announce(session: AsyncSession, registry, a: Action, alert: dict) -> None:
    """Speak the rule's message on its destinations through the Announcements module (its queue, quiet hours
    and once-per-alert rule). The destinations' own severity filters do not apply: the rule asked for it."""
    from rvcc.modules import announcements as ann
    from rvcc.modules.announcements import logic as ann_logic
    from rvcc.modules.control_center.models import Alert

    if registry is not None and not registry.is_enabled("announcements"):
        raise RuntimeError("the Announcements module is turned off")
    row = None
    if alert.get("key"):
        row = (await session.execute(select(Alert).where(Alert.key == alert["key"], Alert.cleared_at.is_(None))
                                     .order_by(Alert.raised_at.desc()).limit(1))).scalar_one_or_none()
    values = {"title": alert.get("title", ""), "detail": alert.get("detail", ""), "severity": alert.get("severity", ""),
              "module": alert.get("module", ""), "entity": (row.entity_id or "") if row else ""}
    text = ann_logic.render(a.message or "{title}.", values)
    test = str(alert.get("title", "")).startswith("Test: ")
    known = {d.key for d in ann.settings_from(registry).destinations} if registry is not None else set()
    missing = [d for d in a.destinations if known and d not in known]
    if missing:
        raise RuntimeError(f"unknown announcement destination {', '.join(missing)}")
    queued = await ann.queue_text(session, text, a.destinations or None, kind="manual" if test or row is None else "alert",
                                  alert=None if test else row, severity=alert.get("severity") or "info",
                                  authored=bool(a.message) or test or row is None, asked=test)
    if not queued:
        raise RuntimeError("nothing queued (no enabled destination, or already announced)")


async def announcement_override(session: AsyncSession, alert):
    """A custom rule with an announce action speaks its own alert; the destination filters stay out of it."""
    from rvcc.modules.announcements import Override

    if not (alert.key or "").startswith("rule:"):
        return None
    try:
        rule = await session.get(AlertRule, uuid.UUID(alert.key.split(":", 1)[1]))
    except ValueError:
        return None
    if rule is not None and any(a.get("type") == "announce" for a in rule.actions or []):
        return Override("skip")
    return None


def _register_override() -> None:
    try:
        from rvcc.modules.announcements import register_override

        register_override(announcement_override)
    except Exception:  # noqa: BLE001
        log.exception("could not register the alert-rule announcement override")


_register_override()


async def run_actions(registry, rule_id: uuid.UUID, alert: dict, *, asked: bool = False) -> str:
    """Run one rule's actions with its own database session. Returns and stores a short result.

    While the RV is moving only announcements are made, unless the alert is critical or a person asked (a test)."""
    from rvcc.modules.location import motion

    async with database.session() as session:
        rule = await session.get(AlertRule, rule_id)
        if rule is None:
            return "Rule deleted."
        actions = [Action(**a) for a in rule.actions or []]
        errors: list[str] = []
        waiting = 0
        if not asked and alert.get("severity") != "critical" and await motion.hold(session, registry) is not None:
            waiting = sum(a.type != "announce" for a in actions)
            actions = [a for a in actions if a.type == "announce"]
        for a in actions:
            try:
                await run_action(session, registry, a, alert)
            except Exception as exc:  # one failed action must not stop the others
                log.warning("alert rule %s action %s failed: %s", rule_id, a.type, exc)
                errors.append(f"{a.type} {a.entity_id or ','.join(a.destinations) or 'all speakers'}: {str(exc)[:160]}")
        result = ("Failed: " + "; ".join(errors)) if errors else f"Ran {len(actions)} action{'s' if len(actions) != 1 else ''}."
        if waiting:
            result += f" {waiting} not run because the RV is moving."
        rule = await session.get(AlertRule, rule_id)  # call_service may have committed
        if rule is not None:
            rule.last_result = result[:1000]
            await session.commit()
        return result


def _spawn(coro) -> asyncio.Task:
    task = asyncio.get_running_loop().create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def dispatch(session: AsyncSession, registry, raised: list[dict], now: datetime) -> list[uuid.UUID]:
    """Start the actions for newly raised (or escalated) alerts. Returns the rules that fired."""
    if not raised:
        return []
    rules = (await session.execute(select(AlertRule).where(AlertRule.enabled.is_(True)))).scalars().all()
    fired: list[tuple[AlertRule, dict]] = []
    for alert in raised:
        for r in rules:
            if not r.actions:
                continue
            if r.trigger == "entity":
                if alert["key"] != rule_key(r.id):
                    continue
            else:
                if alert["key"].startswith("rule:") and alert["module"] == MODULE:
                    continue  # custom rules run their own actions
                if SEVERITY_RANK.get(alert["severity"], 0) < SEVERITY_RANK.get(r.severity, 1):
                    continue
                if r.modules and alert["module"] not in r.modules:
                    continue
            if r.last_fired_at and now - r.last_fired_at < timedelta(minutes=r.cooldown_minutes):
                continue
            if any(f[0].id == r.id for f in fired):
                continue
            r.last_fired_at = now
            fired.append((r, alert))
    if fired:
        await session.commit()
        for r, alert in fired:
            _spawn(run_actions(registry, r.id, alert))
    return [r.id for r, _ in fired]


async def test_rule(registry, rule: AlertRule) -> str:
    """Run a rule's actions now, as if it had fired (admin 'Test actions')."""
    alert = {"key": rule_key(rule.id), "title": f"Test: {rule.name}", "detail": "Test from RV Command Center",
             "severity": rule.severity, "module": MODULE}
    return await run_actions(registry, rule.id, alert, asked=True)


async def all_rules(session: AsyncSession) -> list[AlertRule]:
    return list((await session.execute(select(AlertRule).order_by(AlertRule.position, AlertRule.created_at))).scalars())
