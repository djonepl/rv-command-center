"""Email reports: a weekly report, and one for each stay on the day the RV leaves, sent through Mailgun.

How a report goes out:
1. The job (every minute) looks for reports that are due: the weekly one at its day and time (the RV's local
   time), and the report of a stay at its check-out time. A report missed while the server was off is still
   made within 48 hours; anything due before the schedule was turned on is not.
2. The report is built once and stored, with a key that makes each scheduled report unique.
3. The stored email is sent. Without internet, or when Mailgun is busy, it is tried again for three days.
   When Mailgun refuses it (wrong key, unknown domain) it is marked failed, shown as module health and as an
   alert, and can be sent again from the Email reports page.

An email could arrive twice only if the answer from Mailgun got lost after it had accepted the message.
The API key is a secret setting: stored apart, never returned by the API and never logged.
"""

import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from email.utils import formataddr
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError, mailgun
from rvcc.core import audit
from rvcc.core.contract import AlertCondition, JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import require_role
from rvcc.core.models import ModuleState, Role, User
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules.announcements import local_tz
from rvcc.modules.reservations import timing
from rvcc.modules.reservations.models import Stay

from . import data, render, schedule
from .models import EmailMessage, EmailSchedule

log = logging.getLogger("rvcc.email_reports")

MODULE = "email_reports"
EMAIL = re.compile(r"^[^\s@<>,;:\"()\[\]\\]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")
DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")


# ---- settings ------------------------------------------------------------------------------------------------
def _address(v: str) -> str:
    v = v.strip()
    if v and not EMAIL.match(v):
        raise ValueError(f"{v} is not an email address.")
    return v


class EmailSettings(BaseModel):
    api_key: SecretStr | None = Field(None, title="Mailgun sending key",
                                      description="In Mailgun: Sending › Domains › your domain › Domain settings › Sending API keys.")
    region: Literal["us", "eu"] = Field("us", title="Mailgun region",
                                       description="us, unless the domain was created in the EU region.")
    from_address: str = Field("", max_length=254, title="Send from (email address)")
    from_name: str = Field("RV Command Center", max_length=80, title="Sender name")
    domain: str = Field("", max_length=253, title="Mailgun domain (optional)",
                        description="As shown in Mailgun, for example mg.example.com. Empty = the part of the address after @.")
    recipients: list[str] = Field(default_factory=list, max_length=10, title="Send reports to")
    weekly_enabled: bool = Field(True, title="Weekly report")
    weekly_day: Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"] = Field(
        "monday", title="Weekly report: day")
    weekly_time: str = Field("08:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$", title="Weekly report: time (local)")
    stay_enabled: bool = Field(True, title="Report for each stay, at check-out time on the day you leave")
    history_days: int = Field(180, ge=7, le=3650, title="Keep sent emails (days)")

    @field_validator("from_address")
    @classmethod
    def _from(cls, v: str) -> str:
        return _address(v)

    @field_validator("from_name")
    @classmethod
    def _name(cls, v: str) -> str:
        return " ".join(v.split())

    @field_validator("domain")
    @classmethod
    def _domain(cls, v: str) -> str:
        v = v.strip().lower()
        if v and not DOMAIN.match(v):
            raise ValueError("Enter only the domain, for example mg.example.com.")
        return v

    @field_validator("recipients")
    @classmethod
    def _recipients(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(a for a in map(_address, v) if a))

    @property
    def sending_domain(self) -> str:
        return self.domain or self.from_address.rpartition("@")[2].lower()

    def missing(self) -> list[str]:
        """What still has to be entered before anything can be sent."""
        out = []
        if not (self.api_key and self.api_key.get_secret_value().strip()):
            out.append("the Mailgun sending key")
        if not self.from_address:
            out.append("the address to send from")
        if not self.recipients:
            out.append("who gets the reports")
        return out


async def load_settings(session: AsyncSession, registry) -> EmailSettings:
    return EmailSettings.model_validate(await registry.full_settings(session, MODULE))


async def _health(session: AsyncSession, health: str, detail: str) -> None:
    row = await session.get(ModuleState, MODULE)
    if row is not None and (row.health, row.health_detail) != (health, detail):
        row.health, row.health_detail, row.health_checked_at = health, detail, datetime.now(UTC)
        await session.commit()


# ---- making reports --------------------------------------------------------------------------------------------
def _new(kind: str, report: render.Report, now: datetime, *, key: str | None = None, by: uuid.UUID | None = None) -> EmailMessage:
    return EmailMessage(id=uuid.uuid4(), kind=kind, schedule_key=key, subject=report.subject[:300], html=render.html(report),
                        text=render.text(report), recipients=[], status="queued", attempts=0, requested_by=by,
                        created_at=now, queued_at=now, next_attempt_at=now)


async def _active_since(session: AsyncSession, kind: str, config: str | None, now: datetime) -> datetime | None:
    """When this schedule was turned on with its current day and time. config None: it is off."""
    row = await session.get(EmailSchedule, kind)
    if config is None:
        if row is not None:
            await session.delete(row)
            await session.commit()
        return None
    if row is None:
        row = EmailSchedule(kind=kind, config=config, active_since=now)
        session.add(row)
        await session.commit()
    elif row.config != config:
        row.config, row.active_since = config, now
        await session.commit()
    return row.active_since


async def _exists(session: AsyncSession, key: str) -> bool:
    return (await session.execute(select(EmailMessage.id).where(EmailMessage.schedule_key == key))).first() is not None


async def _add(session: AsyncSession, m: EmailMessage) -> None:
    session.add(m)
    try:
        await session.commit()
    except IntegrityError:  # made at the same moment by another run
        await session.rollback()


def check_out_at(s: Stay) -> datetime:
    return timing.timing(s.arrival_date, s.departure_date, s.timezone, s.check_in_time, s.check_out_time).check_out_at


async def queue_due(session: AsyncSession, registry, s: EmailSettings, now: datetime) -> None:
    ready = not s.missing()
    weekly_on = ready and s.weekly_enabled
    since = await _active_since(session, "weekly", f"{s.weekly_day} {s.weekly_time}" if weekly_on else None, now)
    if since is not None:
        tz = await local_tz(session, registry)
        due = schedule.last_weekly(now, s.weekly_day, s.weekly_time, tz)
        key = f"weekly:{due.date().isoformat()}"
        if schedule.is_due(due, now, since) and not await _exists(session, key):
            start, end = schedule.week_before(due, tz)
            await _add(session, _new("weekly", await data.weekly(registry, start, end, tz, now), now, key=key))

    stays_on = ready and s.stay_enabled and registry.is_enabled("reservations")
    since = await _active_since(session, "stay", "check-out" if stays_on else None, now)
    if since is not None:
        today = now.date()
        rows = (await session.execute(select(Stay).where(
            Stay.cancelled_at.is_(None), Stay.departure_date >= today - timedelta(days=4),
            Stay.departure_date <= today + timedelta(days=1)).order_by(Stay.departure_date))).scalars().all()
        for st in rows:
            due = check_out_at(st)
            # The departure date is part of the key: a stay that was extended after its report gets a new one.
            key = f"stay:{st.id}:{st.departure_date.isoformat()}"
            if schedule.is_due(due, now, since) and st.created_at <= due and not await _exists(session, key):
                await _add(session, _new("stay", await data.stay_report(session, registry, st, now), now, key=key))


# ---- sending ---------------------------------------------------------------------------------------------------
async def deliver(session: AsyncSession, s: EmailSettings, message_id: uuid.UUID, now: datetime | None = None) -> EmailMessage | None:
    """One attempt to send a queued email. The row stays locked meanwhile, so it is never sent twice at once
    (None: something else is sending it, or it is no longer queued). Commits."""
    now = now or datetime.now(UTC)
    m = (await session.execute(select(EmailMessage).where(EmailMessage.id == message_id, EmailMessage.status == "queued")
                               .with_for_update(skip_locked=True).execution_options(populate_existing=True))).scalar_one_or_none()
    if m is None:
        await session.rollback()
        return None
    m.attempts += 1
    m.recipients = list(s.recipients)
    try:
        m.provider_id = (await mailgun.send(
            api_key=s.api_key.get_secret_value().strip(), domain=s.sending_domain, region=s.region,
            sender=formataddr((s.from_name, s.from_address)), to=m.recipients, subject=m.subject, html=m.html,
            text=m.text, tag=f"rvcc-{m.kind}"))[:300]
        m.status, m.sent_at, m.last_error = "sent", now, None
    except AdapterError as exc:
        m.last_error = str(exc)[:500]
        if isinstance(exc, mailgun.MailRejected) or now - m.queued_at >= schedule.GIVE_UP:
            m.status = "failed"
        else:
            m.next_attempt_at = now + schedule.retry_delay(m.attempts)
        log.warning("email %s (%s) not sent: %s", m.id, m.kind, exc)
    status, error = m.status, m.last_error
    await session.commit()
    if status == "sent":
        await _health(session, "ok", "The last email was accepted by Mailgun.")
    else:
        await _health(session, "error", error or "")
    return m


async def tick(session: AsyncSession, registry, now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    s = await load_settings(session, registry)
    await queue_due(session, registry, s, now)
    if s.missing():
        await _health(session, "unknown", f"Not set up yet: enter {' and '.join(s.missing())}.")
        return
    ids = (await session.execute(select(EmailMessage.id).where(
        EmailMessage.status == "queued", EmailMessage.next_attempt_at <= now).order_by(EmailMessage.created_at).limit(10))).scalars().all()
    for i in ids:
        await deliver(session, s, i, now)
    await session.execute(delete(EmailMessage).where(EmailMessage.status != "queued",
                                                     EmailMessage.created_at < now - timedelta(days=s.history_days)))
    await session.commit()


async def run_job(ctx: JobContext) -> None:
    async with database.session() as session:
        await tick(session, ctx.registry)


async def alert_conditions(session: AsyncSession, registry) -> list[AlertCondition]:
    """Info only: a report that could not be sent, until a later one is sent or it is sent again."""
    m = (await session.execute(select(EmailMessage).where(EmailMessage.kind != "test")
                               .order_by(EmailMessage.queued_at.desc()).limit(1))).scalar_one_or_none()
    if m is None or m.status != "failed":
        return []
    return [AlertCondition(key="email_reports:failed", severity="info", title="An email report could not be sent",
                           detail=f"{m.subject}. {m.last_error or ''}".strip(), module=MODULE)]


# ---- API -------------------------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/email-reports", tags=["email_reports"])
Adult = Depends(require_role(Role.adult))
Admin = Depends(require_role(Role.admin))


def _out(m: EmailMessage) -> dict:
    return {k: getattr(m, k) for k in ("id", "kind", "subject", "recipients", "status", "attempts", "last_error",
                                       "created_at", "next_attempt_at", "sent_at")} | {"scheduled": m.schedule_key is not None}


@router.get("/status")
async def status_(request: Request, _: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    reg = request.app.state.registry
    s = await load_settings(db, reg)
    now = datetime.now(UTC)
    tz = await local_tz(db, reg)
    nxt = None
    if reg.is_enabled("reservations"):
        rows = (await db.execute(select(Stay).where(Stay.cancelled_at.is_(None), Stay.departure_date >= now.date() - timedelta(days=1))
                                 .order_by(Stay.departure_date))).scalars().all()
        st = next((x for x in rows if check_out_at(x) > now), None)
        nxt = {"name": st.name, "at": check_out_at(st)} if st else None
    return {"missing": s.missing(), "from": s.from_address, "recipients": s.recipients,
            "weekly": {"enabled": s.weekly_enabled, "next_at": schedule.next_weekly(now, s.weekly_day, s.weekly_time, tz),
                       "timezone": tz.key},
            "stay": {"enabled": s.stay_enabled, "available": reg.is_enabled("reservations"), "next": nxt}}


async def _build(db: AsyncSession, reg, kind: str, stay_id: uuid.UUID | None, now: datetime) -> render.Report:
    if kind == "stay":
        if not reg.is_enabled("reservations"):
            raise HTTPException(409, detail={"code": "no_stays", "message": "The Reservations module is turned off."})
        st = await db.get(Stay, stay_id) if stay_id else None
        if st is None:
            raise HTTPException(404, detail={"code": "not_found", "message": "Choose a stay."})
        return await data.stay_report(db, reg, st, now)
    s = await load_settings(db, reg)
    tz = await local_tz(db, reg)
    start, end = schedule.week_before(schedule.last_weekly(now, s.weekly_day, s.weekly_time, tz), tz)
    return await data.weekly(reg, start, end, tz, now)


@router.get("/preview")
async def preview(request: Request, kind: Literal["weekly", "stay"] = "weekly", stay_id: uuid.UUID | None = None,
                  _: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    """The report as it would be sent now (the newest full week, or a stay so far). Sends nothing."""
    r = await _build(db, request.app.state.registry, kind, stay_id, datetime.now(UTC))
    return {"subject": r.subject, "html": render.html(r)}


class SendIn(BaseModel):
    kind: Literal["test", "weekly", "stay"]
    stay_id: uuid.UUID | None = None


async def _ready(db: AsyncSession, reg) -> EmailSettings:
    s = await load_settings(db, reg)
    if s.missing():
        raise HTTPException(409, detail={"code": "not_set_up", "message": f"First enter {' and '.join(s.missing())}."})
    return s


@router.post("/send")
async def send_now(body: SendIn, request: Request, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Send a test email or a report now, to the recipients in the settings."""
    reg = request.app.state.registry
    s = await _ready(db, reg)
    now = datetime.now(UTC)
    if body.kind == "test":
        report = render.Report("Test email from RV Command Center", "It works",
                               "Email reports can be sent from this RV Command Center.",
                               empty="The weekly report and the stay reports will come to this address.")
    else:
        report = await _build(db, reg, body.kind, body.stay_id, now)
    m = _new(body.kind, report, now, by=user.id)
    db.add(m)
    audit.record(db, "email_reports.send", actor_id=user.id, target=str(m.id), detail={"kind": body.kind})
    await db.commit()
    await deliver(db, s, m.id, now)
    await db.refresh(m)
    return _out(m)


@router.get("/messages")
async def messages(limit: int = Query(50, ge=1, le=200), _: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    rows = (await db.execute(select(EmailMessage).order_by(EmailMessage.created_at.desc()).limit(limit))).scalars().all()
    return {"items": [_out(m) for m in rows]}


async def _get(db: AsyncSession, message_id: uuid.UUID) -> EmailMessage:
    m = await db.get(EmailMessage, message_id)
    if m is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "That email is no longer kept."})
    return m


@router.get("/messages/{message_id}")
async def message(message_id: uuid.UUID, _: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    m = await _get(db, message_id)
    return _out(m) | {"html": m.html}


@router.post("/messages/{message_id}/retry")
async def retry(message_id: uuid.UUID, request: Request, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Try a failed or waiting email again now."""
    s = await _ready(db, request.app.state.registry)
    m = await _get(db, message_id)
    if m.status == "sent":
        raise HTTPException(409, detail={"code": "already_sent", "message": "This email was already sent."})
    now = datetime.now(UTC)
    m.status, m.queued_at, m.next_attempt_at = "queued", now, now
    audit.record(db, "email_reports.retry", actor_id=user.id, target=str(m.id))
    await db.commit()
    await deliver(db, s, m.id, now)
    await db.refresh(m)
    return _out(m)


manifest = ModuleManifest(
    id=MODULE, name="Email reports", version="0.1.0",
    description="Emails a weekly report, and a report for each stay on the day you leave, through your own Mailgun account.",
    depends_on=("control_center",), settings_model=EmailSettings,
    nav=[NavEntry(id="email_reports.page", label="Email reports", path="/email-reports", icon="mail", min_role="adult")],
    router=router, jobs=[JobSpec(name="send", interval_seconds=60, run=run_job)], alert_conditions=alert_conditions,
)
