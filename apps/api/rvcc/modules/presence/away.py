"""Leaving and coming home: one look around the RV after everybody left, and a short summary when somebody is back.

Both only read what other modules know, and both only talk. Nothing in this package can operate anything: presence never
moves an awning, never closes a valve and never starts an automation.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.modules import announcements as ann
from rvcc.modules import notifications as nt
from rvcc.modules.atlas import context as ctx
from rvcc.modules.atlas import words
from rvcc.modules.control_center.models import Alert
from rvcc.modules.homeassistant import cache as ha_cache

from . import core
from .settings import PresenceSettings, settings_from

log = logging.getLogger("rvcc.presence")

LATE = timedelta(minutes=15)  # a check or greeting that could not happen by then is dropped
KEY = "presence:departure"
SPOKEN = 200  # longer findings don't fit in one of Atlas's sentences: plain words then


@dataclass(frozen=True)
class Finding:
    kind: str
    text: str
    rank: int = 5  # lower comes first


@dataclass
class Look:
    findings: list[Finding] = field(default_factory=list)
    checked: list[str] = field(default_factory=list)
    unchecked: list[str] = field(default_factory=list)

    def out(self) -> dict:
        return {"findings": [{"kind": f.kind, "text": f.text} for f in self.findings], "checked": self.checked, "unchecked": self.unchecked}


class NoData(Exception):
    """This can't be judged right now. That is said, never taken for good news."""


def listed(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def to_f(value: float, unit: str) -> float:
    return value * 9 / 5 + 32 if unit == "°C" else value


def degrees(f: float, imperial: bool) -> str:
    return f"{round(f if imperial else (f - 32) * 5 / 9)}°"


async def shore_samples(session: AsyncSession, since: datetime) -> list[tuple[datetime, float]]:
    from rvcc.modules.tbb_power.models import TBBSample

    rows = (await session.execute(select(TBBSample.at, TBBSample.values).where(TBBSample.at >= since).order_by(TBBSample.at))).all()
    return [(at, v["ac_input_voltage"]) for at, v in rows if isinstance(v.get("ac_input_voltage"), int | float)]


def outages(samples: list[tuple[datetime, float]], now: datetime) -> tuple[list[timedelta], bool]:
    """(how long shore power was gone, each time; is it gone now). Only what starts after power was seen."""
    out, start, had = [], None, False
    for at, v in samples:
        if v >= ctx.SHORE_ON_V:
            if start is not None:
                out.append(at - start)
            start, had = None, True
        elif v <= ctx.SHORE_OFF_V and had and start is None:
            start = at
    if start is not None:
        out.append(now - start)
    return out, start is not None


# ---- the look around ---------------------------------------------------------------------------------------------------
async def _awnings(session, registry, s: PresenceSettings, now) -> list[Finding]:
    from rvcc.modules import awnings
    from rvcc.modules.awnings import protect

    p = await awnings.picture(session, registry, now)
    items = p.exposed()
    if not items:
        return []
    tz = await ann.local_tz(session, registry)
    risk = await protect.look(session, registry, p.s, now, None)
    worry = f" {protect._weather(risk.main, now, tz)}" if risk.known and risk.main else ""
    out = [x for x in items if x.exposure == "out"]
    unsure = [x for x in items if x.exposure == "unsure"] if worry else []
    found = []
    if out:
        found.append(Finding("awnings", f"{protect.cap(protect.names(out, len(items)))} {'are' if len(out) > 1 else 'is'} still extended.{worry}", 3))
    if unsure:
        found.append(Finding("awnings", f"I can't tell whether {protect.names(unsure, len(items))} {'are' if len(unsure) > 1 else 'is'} in.{'' if out else worry}", 4))
    return found


async def _weather(session, registry, s, now) -> list[Finding]:
    from rvcc.modules import awnings
    from rvcc.modules.awnings import protect

    risk = await protect.look(session, registry, awnings.settings_from(registry), now, None)
    if not risk.known:
        raise NoData
    if risk.main is None or risk.level < 2:
        return []
    return [Finding("weather", protect._weather(risk.main, now, await ann.local_tz(session, registry)), 5)]


async def _water(session, registry, s, now) -> list[Finding]:
    from rvcc.modules import water

    w = await water.snapshot(session, registry, now)
    if w["status"] in ("not_set", "not_found"):
        return []
    found = []
    if w["fill"]:
        found.append(Finding("fill", "The freshwater tank is still being filled.", 1))
    if w["flow_gpm"] is None or w["flow_stale"]:
        if not found:
            raise NoData
    elif w["running"] and not w["fill"]:
        cur = w["current"]
        for_ = f" It has been running for {_duration((now - cur['started_at']).total_seconds())}." if cur and cur["start_known"] else ""
        found.append(Finding("water", f"Water is still running inside the RV.{for_}", 1))
    return found


async def _smart(session, registry, now) -> list[dict]:
    from rvcc.modules import smart_devices

    d = await smart_devices.snapshot(session, registry)
    return [v for v in d["devices"] if v["enabled"]]


async def _leaks(session, registry, s, now) -> list[Finding]:
    views = [v for v in await _smart(session, registry, now) if v.get("leak")]
    wet = [v["name"] for v in views if v["leak"]["active"]]
    if wet:
        return [Finding("leak", f"There is water at {listed(wet)}.", 0)]
    if views and all(v["leak"]["state"] in ("offline", "unknown") for v in views):
        raise NoData
    return []


async def _doors(session, registry, s, now) -> list[Finding]:
    views = [v for v in await _smart(session, registry, now) if v.get("contact")]
    opened = [v["name"] for v in views if v["contact"]["state"] == "open"]
    if opened:
        return [Finding("doors", f"{listed(opened)} {'are' if len(opened) > 1 else 'is'} open.", 2)]
    if views and all(v["contact"]["state"] not in ("open", "closed") for v in views):
        raise NoData
    return []


async def _temperature(session, registry, s: PresenceSettings, now) -> list[Finding]:
    views = [v for v in await _smart(session, registry, now) if v.get("climate") and v["climate"]["include_in_average"]]
    if not views:
        return []
    temps = [(to_f(v["climate"]["temperature"], v["climate"]["unit"]), v["room"] or v["name"]) for v in views if v["climate"]["temperature"] is not None]
    if not temps:
        raise NoData
    imperial = views[0]["climate"]["unit"] == "°F"
    (cold, cold_at), (hot, hot_at) = min(temps), max(temps)
    if hot >= s.inside_high_f:
        return [Finding("temperature", f"It is {degrees(hot, imperial)} in {hot_at}.", 2)]
    if cold <= s.inside_low_f:
        return [Finding("temperature", f"It is only {degrees(cold, imperial)} in {cold_at}.", 2)]
    return []


async def _shore(session, registry, s, now) -> list[Finding]:
    on = await ctx.shore_power(session, registry)
    if on is None:
        raise NoData
    # Camping without hookups is not a problem: it has to have been there within the last day.
    if on is False and any(v >= ctx.SHORE_ON_V for _, v in await shore_samples(session, now - timedelta(hours=24))):
        return [Finding("shore", "Shore power is off.", 2)]
    return []


async def _alerts(session, registry, s, now) -> list[Finding]:
    from rvcc.modules.notifications.models import Item

    titles = list((await session.execute(select(Alert.title).where(Alert.cleared_at.is_(None), Alert.severity == "critical",
                                                                   Alert.key.not_like("smart:leak%")).order_by(Alert.raised_at))).scalars())
    titles += (await session.execute(select(Item.title).where(Item.state == "active", Item.source == "module", Item.severity.in_(("urgent", "critical")),
                                                              Item.category.not_in(("awnings", "water"))))).scalars()
    titles = list(dict.fromkeys(t.rstrip(".") for t in titles))
    return [Finding("alert", f"Still open: {'; '.join(titles[:2])}{f' and {len(titles) - 2} more' if len(titles) > 2 else ''}.", 1)] if titles else []


Check = Callable[..., Awaitable[list[Finding]]]
CHECKS: list[tuple[str, str | None, Check]] = [  # what it looks at, the module that knows, how
    ("Leak sensors", "smart_devices", _leaks), ("Running water", "water", _water), ("Urgent alerts", None, _alerts),
    ("Doors", "smart_devices", _doors), ("Shore power", "tbb_power", _shore), ("Temperature inside", "smart_devices", _temperature),
    ("Awnings", "awnings", _awnings), ("Wind and storms", "weather", _weather),
]


async def look(session: AsyncSession, registry, now: datetime | None = None) -> Look:
    """Everything worth a thought before the RV is left alone. Only reads."""
    now, s, out = now or ha_cache.now(), settings_from(registry), Look()
    for name, module, check in CHECKS:
        if module and not registry.is_enabled(module):
            continue
        try:
            async with session.begin_nested():
                found = await check(session, registry, s, now)
        except NoData:
            out.unchecked.append(name)
            continue
        except Exception:  # noqa: BLE001  (one broken check must not hide the others)
            log.exception("departure check %s failed", name)
            out.unchecked.append(name)
            continue
        out.checked.append(name)
        out.findings += found
    said = [f.text for f in out.findings if f.kind == "awnings"]
    out.findings = [f for f in out.findings if f.kind != "weather" or not any(f.text in x for x in said)]  # not twice
    out.findings.sort(key=lambda f: f.rank)
    return out


def _duration(seconds: float) -> str:
    return words.digits(words.duration_words(seconds))


def sentence(findings: list[Finding], most: int = 4) -> str:
    text = " ".join(f.text for f in findings[:most])
    more = len(findings) - most
    return text + (f" And {more} more {'thing' if more == 1 else 'things'}." if more > 0 else "")


def aloud(text: str) -> str:
    text = text.replace(" mph", " miles per hour")
    return words.digits_to_words(text.replace("°", " degrees"))


async def departure(session: AsyncSession, registry, left_at: datetime | None, now: datetime) -> Look:
    """Doesn't commit."""
    s = settings_from(registry)
    r = await look(session, registry, now)
    who = f"{s.address_name}, it" if s.address_name else "It"
    sent = "nothing"
    if r.findings:
        found = sentence(r.findings)
        sent = await nt.notify(session, registry, nt.Notice(
            module=core.MODULE, key=KEY, severity="warning", title="Before you are far away", category="presence", url="/presence",
            text=f"{who} looks like everyone has left. {found}", person=s.address_name or None, cooldown_seconds=0,
            event_id="presence.departure" if len(aloud(found)) <= SPOKEN else None, values={"found": aloud(found)}, written={"found": found},
            expires_at=now + timedelta(minutes=30)), now)
    elif s.departure_summary:
        missing = f" I could not check: {listed([x.lower() for x in r.unchecked])}." if r.unchecked else ""
        sent = await nt.notify(session, registry, nt.Notice(
            module=core.MODULE, key=KEY, severity="info", title="Everyone has left", category="presence", url="/presence", cooldown_seconds=0,
            text=f"{who} looks like everyone has left. I found nothing that needs you.{missing}", person=s.address_name or None,
            event_id=None if missing else "presence.departure_ok"), now)
    core.note(session, "departure", sentence(r.findings, 20) if r.findings else "Nothing needed attention.", now, **r.out(), notice=sent,
              left_at=left_at.isoformat() if left_at else None)
    return r


# ---- coming home ----------------------------------------------------------------------------------------------------------
async def while_away(session: AsyncSession, registry, left: datetime, now: datetime) -> list[str]:
    """What happened, in a few sentences. Only what RVCC measured or reported."""
    out = []
    if registry.is_enabled("tbb_power"):
        gone, still = outages(await shore_samples(session, left), now)
        gone = [g for g in gone if still and g is gone[-1] or g >= timedelta(minutes=1)]
        if still:
            out.append(f"Shore power has been off for {_duration(gone[-1].total_seconds())}.")
        elif len(gone) == 1:
            out.append(f"Shore power dropped for {_duration(gone[0].total_seconds())} while you were away. It is back now.")
        elif gone:
            out.append(f"Shore power dropped {len(gone)} times while you were away, {_duration(sum(gone, timedelta()).total_seconds())} in all. It is back now.")
    rows = (await session.execute(select(Alert.key, Alert.title, Alert.cleared_at).where(
        Alert.raised_at >= left, Alert.severity.in_(("warning", "critical"))).order_by(Alert.raised_at.desc()))).all()
    current = list(dict.fromkeys(t.rstrip(".") for _, t, c in rows if c is None))
    over = [t for t in dict.fromkeys(t.rstrip(".") for _, t, c in rows if c is not None) if t not in current]
    if current:
        out.append(f"Still needs a look: {current[0]}{f', and {len(current) - 1} more' if len(current) > 1 else ''}.")
    if over:
        out.append(f"Over again: {over[0]}{f', and {len(over) - 1} more' if len(over) > 1 else ''}.")
    return out


async def welcome(session: AsyncSession, registry, w: dict, now: datetime) -> None:
    """Said once, on the speakers. The speakers' quiet hours apply."""
    s = settings_from(registry)
    news = await while_away(session, registry, datetime.fromisoformat(w["left"]), now)
    row = await core.locked(session)
    if (row.data.get("pet") or {}).get("on"):
        news.append("Pet Mode is still on.")
    text = " ".join(news)
    if news or s.welcome_quiet:
        event = "presence.welcome" if news and len(aloud(text)) <= SPOKEN else None if news else "presence.welcome_quiet"
        n = nt.Notice(module=core.MODULE, key="presence:welcome", severity="info", title="Welcome back", category="welcome", url="/presence",
                      text=f"Welcome back{', ' + s.address_name if s.address_name else ''}. {text or 'Nothing happened while you were away.'}",
                      person=s.address_name or None, event_id=event, values={"news": aloud(text)}, written={"news": text}, cooldown_seconds=0,
                      expires_at=now + timedelta(minutes=10))
        sent = await nt.notify(session, registry, n, now)
        core.note(session, "welcome", text or "Nothing happened.", now, notice=sent, left_at=w["left"], back_at=w["back"])
        if sent == "off" and registry.is_enabled(ann.MODULE):  # without the notification service the speakers still can
            await ann.queue_text(session, n.text, None, kind="manual", severity="info", event_id=event, now=now,
                                 values={**n.values, **({"person": n.person} if n.person else {})})
    else:
        core.note(session, "welcome", "Nothing happened, so nothing was said.", now, left_at=w["left"], back_at=w["back"])


async def pending(session: AsyncSession, registry, now: datetime | None = None) -> None:
    """Do what the last departure or arrival asked for. It is written down first, so a restart loses nothing. Commits."""
    now = now or ha_cache.now()
    s = settings_from(registry)
    row = await session.get(core.PresenceState, 1, populate_existing=True)
    data = dict(row.data) if row else {}
    due = data.get("assess")
    if due:
        if s.departure_check and now - datetime.fromisoformat(due) <= LATE and data.get("settled") == core.AWAY:
            await departure(session, registry, core.parse(data.get("left_at")), now)
        await _done(session, "assess", due)
    if data.get("settled") == core.HOME and not due:
        if data.get("told_away"):
            await nt.resolve(session, KEY, "Somebody is back.", now)
            await _done(session, "told_away", data["told_away"])
    w = data.get("welcome")
    if w and now >= datetime.fromisoformat(w["at"]):
        if now - datetime.fromisoformat(w["at"]) <= LATE and row.state == core.HOME and s.welcome:
            await welcome(session, registry, w, now)
        await _done(session, "welcome", w)


async def _done(session: AsyncSession, key: str, value) -> None:
    row = await core.locked(session)
    data = dict(row.data)
    if data.get(key) == value:
        data.pop(key)
        if key == "assess":
            data["told_away"] = value
        row.data = data
    await session.commit()
    await core.changed()
