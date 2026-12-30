"""What is said while the freshwater tank fills: which moments matter, and the plain words for them.

Two kinds. Progress (started, flowing, 75%, about two minutes left, ...) is said once, only the most important one per reading, and
never again something that ranks below what was said already: a small or fast fill would otherwise talk without a break. Safety
(target reached, water still running, contact lost) also comes through a pause, repeats while it is true and ends only when the readings
say so. Somebody marking it as seen does not stop the water.

The facts, the urgency and the timing are decided here. Atlas may only choose the words of what is not urgent.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import engine, fills
from .models import WaterFill, WaterSession, WaterState

log = logging.getLogger("rvcc.water")

MODULE = "water"
GROUP = "water:fill"  # one for all fills: a new fill also replaces what the last one still says
FRESH_FOR = timedelta(minutes=2)  # a repeating warning lapses when it is not confirmed for this long
SAY_LOST_FOR = timedelta(minutes=10)  # a meter that stays away is not news any more after this
AFTER = timedelta(hours=6)  # how long a finished fill is still watched while its water runs
STOPPED_FOR = timedelta(seconds=90)  # a shorter stop is somebody moving the hose
BREATH = timedelta(seconds=45)  # at least this long between two pieces of small news
RANK = {"flowing": 1, "info": 2, "full": 3, "warn": 4, "soon": 5, "urgent": 6}


@dataclass(frozen=True)
class Notice:
    kind: str
    event_id: str
    severity: str  # info, warning, urgent, critical
    title: str
    text: str
    fill: str = ""
    person: str = ""
    values: dict = field(default_factory=dict)  # Atlas's placeholders, in words
    written: dict = field(default_factory=dict)  # the same with digits
    repeat_seconds: int | None = None
    expires_at: datetime | None = None

    @property
    def key(self) -> str:
        return f"water:fill:{self.fill}:{self.kind}"


@dataclass(frozen=True)
class Over:
    """These warnings no longer hold."""

    fill: str
    kinds: tuple[str, ...]


def _volume(gallons: float, unit: str) -> str:
    v, name = (gallons, "gallons") if unit == "gal" else (gallons * 3.785411784, "liters")
    return f"{v:.0f} {name}" if v >= 9.5 else f"{v:.1f} {name}"


def _minutes(seconds: float) -> str:
    n = max(1, round(seconds / 60))
    return f"{n} minute{'' if n == 1 else 's'}"


def _words(s, *, gallons: float | None = None, about: bool = False, pct: float | None = None, seconds: float | None = None) -> tuple[dict, dict]:
    """(for the ear, for the eye)"""
    from rvcc.modules.atlas import words

    spoken, written = {}, {}
    if gallons is not None and gallons >= 1:
        n = round(gallons if s.volume_unit == "gal" else gallons * 3.785411784)
        unit = ("gallon" if s.volume_unit == "gal" else "liter") + ("" if n == 1 else "s")
        rough = "about " if about else ""  # the counter has not confirmed it yet
        spoken["gallons"], written["gallons"] = f"{rough}{words.number_words(n)} {unit}", f"{rough}{n} {unit}"
    if pct is not None:
        spoken["percent"], written["percent"] = words.percent_words(pct), f"{pct:.0f}%"
    if seconds is not None:
        n = max(1, round(seconds / 60))
        spoken["minutes"], written["minutes"] = f"{words.number_words(n)} minute{'' if n == 1 else 's'}", _minutes(seconds)
    return spoken, written


def _named(s, text: str) -> str:
    return f"{s.address_name}, {text[0].lower()}{text[1:]}" if s.address_name else text


def full(c: dict) -> bool:
    """The target is reached, or more went in than the tank can hold."""
    return c["target_reached"] or bool(c["capacity_gal"] and c["gallons"] >= c["capacity_gal"])


def goal(c: dict, s) -> str:
    return _volume(c["target_gallons"], s.volume_unit) if c["target_gallons"] else f"{c['target_pct'] or 100:.0f}%"


def started(s, f: WaterFill, c: dict) -> list[Notice]:
    if not s.announce_fill or "started" in (f.notices or []):
        return []
    f.notices, f.notice_at = [*(f.notices or []), "started"], f.started_at
    need = c["planned_gal"]
    text = "Freshwater fill monitoring started."
    if need and not c["target_reached"]:
        text += f" About {_volume(need, s.volume_unit)} to {goal(c, s)}." if not c["target_gallons"] else f" The target is {goal(c, s)}."
    spoken, written = _words(s, gallons=need, about=True)
    return [Notice("progress", "water.fill_started", "info", "Freshwater fill started", text, str(f.id), s.address_name, spoken, written)]


def _complete(s, f: WaterFill, m: dict) -> Notice:
    gallons, seconds, about = m["gallons"], m["flow_seconds"], m["estimated"]
    spoken, written = _words(s, gallons=gallons, about=about, seconds=seconds if seconds >= 60 else None)
    text = f"Freshwater fill complete. {'About ' if about else ''}{_volume(gallons, s.volume_unit)} added" + (f" in {_minutes(seconds)}." if seconds >= 60 else ".")
    return Notice("progress", "water.fill_complete", "info", "Freshwater fill complete", text, str(f.id), s.address_name, spoken, written)


async def finished(session: AsyncSession, s, f: WaterFill, now: datetime) -> list:
    """A person ended the fill. Its water may still run: progress() goes on watching that."""
    m = (await fills.measured(session, [f.id]))[f.id]
    out: list = [Over(str(f.id), ("target", "over", "lost"))]
    if s.announce_fill and "complete" not in (f.notices or []) and m["gallons"] >= 1:
        f.notices = [*(f.notices or []), "complete"]
        out.append(_complete(s, f, m))
    return out


def cancelled(f: WaterFill) -> list:
    return [Over(str(f.id), ("progress", "target", "over", "lost"))]


async def watched(session: AsyncSession, now: datetime) -> WaterFill | None:
    """The running fill, or a finished one whose water never stopped."""
    f = await fills.active(session)
    if f is not None:
        return f
    return (await session.execute(select(WaterFill).join(WaterSession, WaterSession.fill_id == WaterFill.id).where(
        WaterFill.status == "done", WaterFill.ended_at > now - AFTER, WaterSession.category == fills.FILL, WaterSession.ended_at.is_(None),
        WaterSession.started_at < WaterFill.ended_at).limit(1))).scalars().first()


def lost_for(row: WaterState | None, flow: float | None, stale: bool, now: datetime, s) -> timedelta | None:
    """How long the flow has been unknown, once that is long enough to matter during a fill."""
    if flow is not None or row is None:
        return None
    at = engine.State.load(row.data).flow_at
    gone = now - at if at is not None else timedelta(0)
    return gone if stale or gone >= timedelta(minutes=s.fill_lost_minutes) else None


async def progress(session: AsyncSession, registry, s, now: datetime, flow: float | None, stale: bool = False) -> list:
    """After every reading: what there is to say, and which warnings are over."""
    f = await watched(session, now)
    if f is None:
        return await _settle(session, now)
    row = await session.get(WaterState, 1)
    lost = lost_for(row, flow, stale, now, s)
    c = await fills.current(session, f, await fills.tank(session, registry, s), flow, now, contact=flow is not None)
    said, fid, out = list(f.notices or []), str(f.id), []

    def done(*names: str) -> None:
        f.notices = [x for x in said if x not in names]
        said[:] = f.notices

    def mark(*names: str) -> None:
        f.notices = [*said, *(n for n in names if n not in said)]
        said[:] = f.notices

    if flow is None:
        water_was_on = f.status == "active" and not (full(c) and "complete" in said)
        if lost is not None and water_was_on and s.alert_fill:
            mark("lost")
            if lost <= SAY_LOST_FOR + timedelta(minutes=s.fill_lost_minutes):
                out.append(Notice("lost", "water.fill_lost", "critical", "Contact with the water meter lost during the fill",
                                  _named(s, "Contact with the water meter was lost while the freshwater tank fills. Check the tank and close the water."),
                                  fid, repeat_seconds=s.fill_repeat_seconds, expires_at=now + FRESH_FOR))
        return out
    if "lost" in said:
        done("lost")
        out.append(Over(fid, ("lost",)))
    running = flow > s.min_flow_gpm
    if f.status == "done" or full(c):
        return out + _past(s, f, c, now, running, mark, done, said)
    if f.reached_at is not None:  # another target, or the level was corrected
        f.reached_at = None
        done("target", "over", "complete")
        out.append(Over(fid, ("target", "over")))
    if f.paused_at is not None or not s.announce_fill:
        return out
    return out + (_running(s, f, c, now, mark, said) if running else await _stopped(session, s, f, c, now, mark, said))


def _past(s, f: WaterFill, c: dict, now: datetime, running: bool, mark, done, said: list) -> list:
    """The target is reached, or somebody ended the fill, and the water should be off."""
    fid = str(f.id)
    if not running:
        out: list = []
        if {"target", "over"} & set(said):
            done("target", "over")
            mark("closed")
            out.append(Over(fid, ("target", "over")))
        if f.status == "active" and "complete" not in said and c["gallons"] >= 1 and s.announce_fill:
            mark("complete")
            out.append(_complete(s, f, c))
        return out
    if not s.alert_fill:
        return []
    repeat = timedelta(seconds=s.fill_repeat_seconds)
    if f.reached_at is None:
        f.reached_at = now if f.status == "active" else f.ended_at
    if f.status == "done" and now - max(f.ended_at, f.reached_at) < repeat:
        return []  # a moment to walk to the tap
    text = (f"The freshwater fill has reached {goal(c, s)}. Shut off the water now." if full(c)
            else "The freshwater fill was finished, but water is still running. Shut off the water.")
    if "target" not in said and "over" not in said and f.status == "active":
        mark("target")
        return [Notice("target", "water.fill_full", "critical", "Freshwater fill target reached", _named(s, text), fid, expires_at=now + repeat)]
    if now - f.reached_at < repeat:
        return []
    mark("over")
    if full(c):
        extra = f" About {_volume(c['gallons'], s.volume_unit)} added so far."
        text = "Urgent. Water is still flowing past the fill target. Shut off the water immediately." + extra
    severity = "critical" if full(c) else "urgent"
    return [Notice("over", "water.fill_full", severity, "Water still running after the fill", text, fid,
                   repeat_seconds=s.fill_repeat_seconds, expires_at=now + FRESH_FOR)]


def _running(s, f: WaterFill, c: dict, now: datetime, mark, said: list) -> list[Notice]:
    share, eta = c["progress_pct"], c["eta_seconds"]
    due: list[tuple[str, str]] = []  # (what it is, its mark)
    if "flowing" not in said:
        due.append(("flowing", "flowing"))
    if share is not None:
        due += [("info", f"info:{m:g}") for m in s.fill_info_marks if share >= m]
        due += [("warn", f"warn:{m:g}") for m in s.fill_warn_marks if share >= m]
    if c["may_be_full"]:
        due.append(("full", "full"))
    if eta is not None and s.fill_soon_minutes and eta <= s.fill_soon_minutes * 60:
        due.append(("soon", "soon"))
    if eta is not None and s.fill_urgent_minutes and eta <= s.fill_urgent_minutes * 60:
        due.append(("urgent", "urgent"))
    new = [d for d in due if d[1] not in said]
    if not new:
        return []
    ranked = max((RANK[x.split(":")[0]] for x in said if x.split(":")[0] in RANK), default=0)
    mark(*(name for _, name in new))
    kind, name = max(new, key=lambda d: (RANK[d[0]], float(d[1].partition(":")[2] or 0)))
    if RANK[kind] < ranked or (RANK[kind] <= RANK["info"] and f.notice_at is not None and now - f.notice_at < BREATH and kind != "flowing"):
        return []
    f.notice_at = now
    left = f" About {_minutes(eta)} left." if eta is not None else ""
    added = f"About {_volume(c['gallons'], s.volume_unit)} added."
    pct = float(name.partition(":")[2] or 0)
    spoken, written = _words(s, gallons=c["gallons"], about=True, pct=pct or None, seconds=eta)
    make = lambda event, severity, title, text: [Notice("progress", event, severity, title, text, str(f.id), s.address_name, spoken, written)]  # noqa: E731
    if kind == "flowing":
        return make("water.fill_flowing", "info", "Water is flowing", "Water is flowing into the freshwater tank." + left)
    if kind == "info":
        return make("water.fill_level", "info", f"Freshwater fill: {pct:.0f}%", f"The freshwater fill is {pct:.0f} percent done. {added}{left}")
    if kind == "warn":
        return make("water.fill_nearly", "warning", f"Freshwater fill: {pct:.0f}%", f"The freshwater fill is {pct:.0f} percent done.{left} Head back to the tap.")
    if kind == "full":
        return make("water.fill_unsure", "warning", "The tank may be almost full",
                    "The tank sensor reports in steps, and the freshwater tank may already be almost full. Watch the tank.")
    if kind == "soon":
        return make("water.fill_nearly", "warning", "Freshwater fill almost done", f"The freshwater fill has about {_minutes(eta)} left. Head back to the tap.")
    return [Notice("progress", "water.fill_nearly", "urgent", "One minute left" if eta <= 60 else "Freshwater fill almost done",
                   _named(s, f"About {_minutes(eta)} left on the freshwater fill. Get ready to shut off the water."), str(f.id),
                   expires_at=now + timedelta(seconds=max(60, eta)))]


async def _stopped(session: AsyncSession, s, f: WaterFill, c: dict, now: datetime, mark, said: list) -> list[Notice]:
    if c["phase"] != "stopped" or c["gallons"] < 0.5:
        return []
    last = (await session.execute(select(WaterSession.ended_at).where(WaterSession.fill_id == f.id).order_by(WaterSession.started_at.desc())
                                  .limit(1))).scalar()
    name = f"stopped:{c['sessions']}"
    if last is None or now - last < STOPPED_FOR or name in said:
        return []
    mark(name)
    f.notice_at = now
    more = f" About {_volume(c['remaining_gal'], s.volume_unit)} are missing." if c["remaining_gal"] else ""
    spoken, written = _words(s, gallons=c["gallons"], about=c["estimated"])
    return [Notice("progress", "water.fill_stopped", "warning", "Water stopped before the target",
                   f"Water stopped before the fill target. About {_volume(c['gallons'], s.volume_unit)} added.{more}", str(f.id), s.address_name, spoken, written)]


async def _settle(session: AsyncSession, now: datetime) -> list:
    """The water of a finished fill stopped: take its warnings back."""
    f = (await session.execute(select(WaterFill).where(WaterFill.status.in_(("done", "cancelled")), WaterFill.ended_at > now - AFTER)
                               .order_by(WaterFill.ended_at.desc()).limit(1))).scalars().first()
    if f is None or not {"target", "over", "lost"} & set(f.notices or []):
        return []
    f.notices = [x for x in f.notices if x not in ("target", "over", "lost")]
    return [Over(str(f.id), ("target", "over", "lost"))]


# ---- handing it over -------------------------------------------------------------------------------------------
async def deliver(session: AsyncSession, registry, notices: list, now: datetime) -> None:
    """To the shared notification service. Without it, to the speakers: the warnings are then spoken from their alerts. Commits."""
    if not notices or registry is None:
        return
    service, left = _service(registry), notices
    if service is not None:
        left = []
        for n in notices:
            if isinstance(n, Over):
                for k in n.kinds:
                    await service.resolve(session, f"water:fill:{n.fill}:{k}", now=now)
                if "progress" in n.kinds:
                    await service.resolve(session, GROUP, "The fill was cancelled.", now=now)
            else:
                sent = await service.notify(session, registry, service.Notice(
                    module=MODULE, event_id=n.event_id, key=n.key if n.kind != "progress" else f"{n.key}:{n.event_id}:{int(now.timestamp())}",
                    severity=n.severity, title=n.title, text=n.text, values=n.values, written=n.written, person=n.person,
                    expires_at=n.expires_at or now + timedelta(minutes=10), repeat_seconds=n.repeat_seconds, ack_stops=False,
                    category="water", group=GROUP, url="/water"), now=now)
                if sent == "off":  # turned off there: the speakers still get it, as before that service existed
                    left.append(n)
        await session.commit()
    from rvcc.modules import announcements as ann

    if not registry.is_enabled(ann.MODULE):
        return
    for n in left:
        if isinstance(n, Over) or n.kind != "progress":
            continue
        await ann.queue_text(session, n.text, None, kind="manual", severity="info" if n.severity == "info" else "warning",
                             event_id=n.event_id if n.severity != "urgent" else None, authored=n.severity == "urgent", now=now, urgency=n.severity,
                             values={**n.values, **({"person": n.person} if n.person else {})})


def _service(registry):
    from rvcc.modules import notifications

    return notifications if registry.is_enabled("notifications") else None
