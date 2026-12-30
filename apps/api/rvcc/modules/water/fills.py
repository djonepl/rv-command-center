"""Filling the freshwater tank.

A fill is a period, opened by a person (or suggested by RVCC and confirmed by one). The sessions in it
get the category "fresh_fill", and that category alone decides what is a fill and what is direct use,
so both views always add up to the total intake.

The tank sensor reports in steps (empty, 1/3, 2/3, full), so a reading means "at least this much". How
full the tank is between two steps is only known after the sensor stepped up during this fill; from
there the meter's gallons take over. Until then a range is given and no finishing time.
Nothing here can stop the water, and nothing here may be relied on to prevent an overflow.
"""

import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .models import WaterFill, WaterIntake, WaterSession

FILL = "fresh_fill"
SENSOR_STEP = 34.0  # percentage points between two sensor readings, at most
SAME_LEVEL = 5.0  # smaller changes are no step
MISMATCH = 15.0  # percentage points by which gallons and sensor may disagree, beyond the sensor's own steps
MIN_ETA_GPM = 0.2  # slower than this gives no useful time left
SMOOTH_SECONDS = 60.0  # how quickly the average flow follows the readings
PAUSED_LIMIT = timedelta(hours=6)  # a paused fill without water ends after this
LEVEL_LAG = timedelta(minutes=10)  # how long after the end the sensor may still step up
DETECT_WINDOW = timedelta(hours=3)


@dataclass(frozen=True)
class Tank:
    key: str | None
    name: str
    pct: float | None  # None: unknown
    capacity: float | None
    capacity_from: str | None  # water, tank, rv_info


async def tank(session: AsyncSession, registry, s) -> Tank:
    """The freshwater tank: its level from the Compass module, its capacity from the settings that exist."""
    from rvcc.modules.homeassistant import cache as ha_cache

    device = pct = None
    if registry is not None and registry.is_enabled("compass"):
        from rvcc.modules import compass
        from rvcc.modules.compass import history as hist

        device = next((d for d in hist.tracked(compass.settings_from(registry))
                       if d.kind == "holding_tank" and d.tank_type == "fresh"), None)
        if device is not None:
            v = (await ha_cache.values(session, [device.entity_id])).get(device.entity_id)
            if v is not None and v.available and v.value is not None:
                pct = max(0.0, min(100.0, v.value))
    capacity, source = s.fresh_capacity_gal, "water"  # only when somebody set another one here
    if not capacity and registry is not None and registry.is_enabled("rv_info"):
        from rvcc.modules.rv_info import RvInfoSettings

        capacity, source = RvInfoSettings.model_validate(registry.settings_for("rv_info")).fresh_gal, "rv_info"
    if not capacity and device is not None:
        capacity, source = device.capacity_gal, "tank"
    return Tank(device.key if device else None, device.name if device else "Fresh water", pct,
                capacity or None, source if capacity else None)


async def level_at(session: AsyncSession, key: str | None, at: datetime) -> float | None:
    if key is None:
        return None
    from rvcc.modules.compass.models import CompassSample

    return await session.scalar(select(CompassSample.value).where(
        CompassSample.device_key == key, CompassSample.at <= at, CompassSample.value.is_not(None))
        .order_by(CompassSample.at.desc()).limit(1))


async def active(session: AsyncSession) -> WaterFill | None:
    return (await session.execute(select(WaterFill).where(WaterFill.status == "active"))).scalars().first()


async def measured(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, dict]:
    """Per fill: gallons, the part without a session (recovered after an outage), running time and peak flow."""
    out = {i: {"gallons": 0.0, "recovered": 0.0, "flow_seconds": 0.0, "peak_gpm": 0.0, "sessions": 0, "estimated": False} for i in ids}
    if not ids:
        return out
    for x in (await session.execute(select(WaterSession).where(WaterSession.fill_id.in_(ids)))).scalars():
        o = out[x.fill_id]
        o["gallons"] += max(0.0, (x.gallons or 0.0) - x.before_fill_gallons)
        o["flow_seconds"] += max(0.0, x.flow_seconds - x.before_fill_seconds)
        o["peak_gpm"] = max(o["peak_gpm"], x.peak_gpm)
        o["sessions"] += 1
        o["estimated"] |= x.basis != "counter" or x.ended_at is None
    for fid, gal in (await session.execute(select(WaterIntake.fill_id, func.sum(WaterIntake.gallons))
                                           .where(WaterIntake.fill_id.in_(ids)).group_by(WaterIntake.fill_id))).all():
        out[fid]["gallons"] += gal
        out[fid]["recovered"] = gal
    return out


def estimate(*, start_pct: float | None, now_pct: float | None, step_pct: float | None, step_gallons: float | None,
             gallons: float, capacity: float | None, target: float | None, gpm: float | None, target_gallons: float | None = None,
             start_from: str | None = "sensor") -> dict:
    """How full the tank is, how much is left and how sure that is.

    est_pct is the working figure: the starting level (or the sensor's last step up) plus the metered gallons.
    low/high are the limits of what the readings allow. A sensor that stays behind never holds est_pct back:
    it may be stuck, and then the gallons are the only warning there is.
    """
    est = low = high = None
    precise = False
    warn = None
    if capacity:
        begun = start_pct + gallons / capacity * 100 if start_pct is not None else None
        if step_pct is not None and step_gallons is not None:
            est = low = high = step_pct + max(0.0, gallons - step_gallons) / capacity * 100
            precise = True
            expected = start_pct + step_gallons / capacity * 100 if start_pct is not None else None
            slack = MISMATCH + (0.0 if start_from == "person" else SENSOR_STEP)
            if expected is not None and step_pct > expected + slack:
                warn = "sensor_ahead"
        elif begun is not None:
            est = low = high = begun
            if start_from != "person" and start_pct < 100:
                high = low + SENSOR_STEP
        if est is not None and now_pct is not None:
            if now_pct < 100 and est > now_pct + SENSOR_STEP + MISMATCH:
                warn = "sensor_behind"
            elif now_pct > est + MISMATCH + (0.0 if start_from == "person" else SENSOR_STEP):
                warn = "sensor_ahead"
    if now_pct is not None:  # the sensor never says more than there is
        est = max(est if est is not None else now_pct, now_pct)
        low = max(low if low is not None else now_pct, now_pct)
        high = max(high if high is not None else now_pct + SENSOR_STEP, low)
        if now_pct < 100:  # and it has not stepped up yet, so the level is below the next step
            nxt = now_pct + SENSOR_STEP
            low, high = min(low, nxt), max(min(high, nxt), est if warn == "sensor_behind" else 0.0)
    clip = lambda v: None if v is None else max(0.0, min(100.0, v))  # noqa: E731
    est, low, high = clip(est), clip(low), clip(high)
    if target_gallons is not None:
        left = most = least = max(0.0, target_gallons - gallons)
        reached = left <= 0.05
        confidence = "high"
    else:
        goal = 100.0 if target is None else target
        need = (lambda v: max(0.0, goal - v) / 100 * capacity if capacity and v is not None else None)
        left, most, least = need(est), need(low), need(high)
        reached = est is not None and (est >= goal - 0.5 or (now_pct is not None and now_pct >= goal))
        confidence = "high" if precise else "medium" if capacity and start_from == "person" and start_pct is not None else "low"
    if warn is not None:
        confidence = "low" if target_gallons is None else "medium"
    if reached:
        left = 0.0
    eta = left / gpm * 60 if left and not reached and gpm and gpm > MIN_ETA_GPM else None
    return {"est_pct": est, "low_pct": low, "high_pct": high, "precise": precise and warn != "sensor_behind", "remaining_gal": left, "remaining_low_gal": least,
            "remaining_high_gal": most, "planned_gal": gallons + left if left is not None else None,
            "eta_seconds": round(eta) if eta else None, "target_reached": reached,
            "may_be_full": high is not None and high >= 99.5, "mismatch": warn, "confidence": confidence}


def of(f: WaterFill, *, gallons: float, now_pct: float | None, capacity: float | None, gpm: float | None = None) -> dict:
    return estimate(start_pct=f.start_pct, now_pct=now_pct, step_pct=f.step_pct, step_gallons=f.step_gallons, gallons=gallons, capacity=capacity,
                    target=f.target_pct, target_gallons=f.target_gallons, gpm=gpm, start_from=f.start_from)


async def _add_step(session: AsyncSession, f: WaterFill, pct: float | None) -> None:
    """Remember when the sensor stepped up: at that moment the level is known exactly."""
    if pct is None:
        return
    if f.start_from == "person" and f.step_pct is None:
        f.step_pct = pct  # where the sensor stood: only a step above it is one (without gallons it is no step yet)
    # A level somebody entered says nothing about the sensor's steps: those are compared with the sensor's own.
    best = max(v for v in (None if f.start_from == "person" else f.start_pct, f.step_pct, -100.0) if v is not None)
    if f.start_pct is None:
        f.start_pct, f.start_from = pct, "sensor"
    elif pct >= best + SAME_LEVEL:
        f.step_pct, f.step_gallons = pct, (await measured(session, [f.id]))[f.id]["gallons"]


async def _claim(session: AsyncSession, f: WaterFill, until: datetime) -> None:
    """The water of this period is the fill's, unless a person said otherwise."""
    await session.execute(update(WaterSession).where(
        WaterSession.fill_id.is_(None), WaterSession.category.is_(None), WaterSession.started_at <= until,
        (WaterSession.ended_at.is_(None)) | (WaterSession.ended_at > f.started_at)).values(fill_id=f.id, category=FILL)
        .execution_options(synchronize_session=False))
    await session.execute(update(WaterIntake).where(
        WaterIntake.fill_id.is_(None), WaterIntake.session_id.is_(None), WaterIntake.kind == "recovered",
        WaterIntake.start_at >= f.started_at, WaterIntake.end_at <= until).values(fill_id=f.id)
        .execution_options(synchronize_session=False))


async def release(session: AsyncSession, f: WaterFill) -> None:
    await session.execute(update(WaterSession).where(WaterSession.fill_id == f.id, WaterSession.category == FILL)
                          .values(category=None, before_fill_gallons=0, before_fill_seconds=0).execution_options(synchronize_session=False))
    for m in (WaterSession, WaterIntake):
        await session.execute(update(m).where(m.fill_id == f.id).values(fill_id=None).execution_options(synchronize_session=False))


async def begin(session: AsyncSession, f: WaterFill) -> None:
    """Water may already be running: only what comes from now on is the fill's."""
    session.add(f)
    await session.flush()
    await session.execute(update(WaterSession).where(WaterSession.ended_at.is_(None), WaterSession.category.is_(None))
                          .values(before_fill_gallons=func.coalesce(WaterSession.gallons, 0), before_fill_seconds=WaterSession.flow_seconds)
                          .execution_options(synchronize_session=False))


async def unfinished(session: AsyncSession, s, now: datetime) -> WaterFill | None:
    """A finished fill whose water never stopped."""
    return (await session.execute(select(WaterFill).join(WaterSession, WaterSession.fill_id == WaterFill.id).where(
        WaterFill.status == "done", WaterSession.category == FILL,
        (WaterSession.ended_at.is_(None)) | (WaterSession.ended_at >= now - timedelta(seconds=s.merge_seconds))).limit(1))).scalars().first()


async def finish(session: AsyncSession, f: WaterFill, at: datetime, by: str, pct: float | None) -> None:
    await _claim(session, f, at)
    f.status, f.ended_at, f.ended_by, f.end_pct, f.paused_at = "done", at, by, pct, None
    gallons = (await measured(session, [f.id]))[f.id]["gallons"]
    f.est_end_pct = of(f, gallons=gallons, now_pct=pct, capacity=f.capacity_gal)["est_pct"]


def _smooth(f: WaterFill, s, flow: float | None, now: datetime) -> None:
    """A flow that jumps with every reading would make the time left jump too."""
    if flow is None:
        return
    if flow <= s.min_flow_gpm:
        if f.flow_avg_at is not None and now - f.flow_avg_at > timedelta(seconds=SMOOTH_SECONDS):
            f.flow_avg = None  # it stopped: begin again with the next water
        return
    seconds = (now - f.flow_avg_at).total_seconds() if f.flow_avg_at else 0.0
    f.flow_avg = flow if f.flow_avg is None else f.flow_avg + (flow - f.flow_avg) * (1 - math.exp(-seconds / SMOOTH_SECONDS))
    f.flow_avg_at = now


async def follow(session: AsyncSession, registry, s, now: datetime, flow: float | None = None) -> None:
    """After every reading: attribute water to the running fill, notice steps, end a forgotten fill, suggest one."""
    f = await active(session)
    t = None
    if f is not None:
        t = await tank(session, registry, s)
        await _claim(session, f, now)
        await _add_step(session, f, t.pct)
        _smooth(f, s, flow, now)
        f.capacity_gal = t.capacity or f.capacity_gal
        last = await session.scalar(select(func.max(func.coalesce(WaterSession.ended_at, now))).where(WaterSession.fill_id == f.id))
        idle = PAUSED_LIMIT if f.paused_at is not None else timedelta(minutes=s.fill_idle_minutes)
        if now - max(last or f.started_at, f.started_at, f.paused_at or f.started_at) >= idle:
            if last is None:
                f.status, f.ended_at, f.ended_by = "cancelled", now, "idle"
            else:
                await finish(session, f, max(last, f.started_at), "idle", t.pct)
        return
    recent = (await session.execute(select(WaterFill).where(WaterFill.status.in_(("done", "suggested")), WaterFill.ended_at > now - LEVEL_LAG)
                                    .order_by(WaterFill.ended_at.desc()).limit(1))).scalars().first()
    if recent is not None:  # the sensor may be a little late
        t = await tank(session, registry, s)
        if t.pct is not None and t.pct > (recent.end_pct if recent.end_pct is not None else -1):
            recent.end_pct = t.pct
    if s.fill_detect:
        await detect(session, registry, s, now, t)


async def detect(session: AsyncSession, registry, s, now: datetime, t: Tank | None = None) -> None:
    """A finished session during which the tank level went up looks like a fill. Only a suggestion: a person decides."""
    rows = (await session.execute(select(WaterSession).where(
        WaterSession.ended_at > now - DETECT_WINDOW, WaterSession.category.is_(None), WaterSession.fill_id.is_(None),
        WaterSession.gallons >= s.fill_detect_gallons))).scalars().all()
    if not rows:
        return
    t = t or await tank(session, registry, s)
    if t.key is None:
        return
    for x in rows:
        # The sensor may be late, but a rise during the next session is that one's.
        following = await session.scalar(select(func.min(WaterSession.started_at)).where(WaterSession.started_at >= x.ended_at))
        until = min(x.ended_at + LEVEL_LAG, following or now)
        before, after = await level_at(session, t.key, x.started_at), await level_at(session, t.key, until)
        if before is None or after is None or after < before + SAME_LEVEL:
            continue
        f = WaterFill(id=uuid.uuid4(), status="suggested", source="detected", started_at=x.started_at, ended_at=x.ended_at,
                      start_pct=before, start_from="sensor", end_pct=after, capacity_gal=t.capacity)
        session.add(f)
        await session.flush()
        x.fill_id = f.id


async def classify(session: AsyncSession, registry, s, x: WaterSession, user_id: uuid.UUID) -> None:
    """A finished session was a fill after all: keep it as one, with the tank levels of that time."""
    t = await tank(session, registry, s)
    if x.fill_id is not None:
        f = await session.get(WaterFill, x.fill_id)
        if f is not None and f.status in ("suggested", "dismissed"):
            f.status, f.created_by = "done", user_id
        if f is not None:
            return
    f = WaterFill(id=uuid.uuid4(), status="done", source="classified", started_at=x.started_at, ended_at=x.ended_at, ended_by="person",
                  start_pct=await level_at(session, t.key, x.started_at), created_by=user_id, capacity_gal=t.capacity, start_from="sensor",
                  end_pct=await level_at(session, t.key, x.ended_at + LEVEL_LAG))
    session.add(f)
    await session.flush()
    x.fill_id = f.id


async def unclassify(session: AsyncSession, x: WaterSession) -> None:
    """This session was no fill. A fill without any water left disappears."""
    f = await session.get(WaterFill, x.fill_id) if x.fill_id else None
    x.fill_id, x.before_fill_gallons, x.before_fill_seconds = None, 0.0, 0.0
    await session.flush()
    if f is not None and f.status != "active":
        left = await session.scalar(select(func.count()).select_from(WaterSession).where(WaterSession.fill_id == f.id))
        if not left:
            await release(session, f)
            f.status = "dismissed" if f.source == "detected" else "cancelled"


def report_pct(v: float | None) -> float | None:
    return None if v is None else round(v, 1)


def fill_out(f: WaterFill, m: dict) -> dict:
    minutes = m["flow_seconds"] / 60
    end = f.ended_at
    return {"id": f.id, "status": f.status, "source": f.source, "started_at": f.started_at, "ended_at": end, "ended_by": f.ended_by,
            "start_pct": f.start_pct, "end_pct": f.end_pct, "est_end_pct": report_pct(f.est_end_pct),
            "start_from": f.start_from, "target_pct": f.target_pct, "target_gallons": f.target_gallons, "capacity_gal": f.capacity_gal,
            "gallons": round(m["gallons"], 4), "recovered_gallons": round(m["recovered"], 4), "estimated": m["estimated"],
            "duration_seconds": round((end - f.started_at).total_seconds()) if end else None,
            "flow_seconds": round(m["flow_seconds"]), "peak_gpm": round(m["peak_gpm"], 4), "sessions": m["sessions"],
            "avg_gpm": round((m["gallons"] - m["recovered"]) / minutes, 4) if minutes >= 0.1 else None}


async def current(session: AsyncSession, f: WaterFill, t: Tank, flow: float | None, now: datetime, *, contact: bool = True) -> dict:
    """The running fill for the page, the alerts and the announcements. contact: the meter is being read."""
    m = (await measured(session, [f.id]))[f.id]
    capacity = t.capacity or f.capacity_gal
    running = flow is not None and (await session.scalar(select(func.count()).select_from(WaterSession).where(
        WaterSession.fill_id == f.id, WaterSession.ended_at.is_(None)))) > 0
    gpm = (f.flow_avg if f.flow_avg is not None else flow) if running else None
    est = of(f, gallons=m["gallons"], now_pct=t.pct, capacity=capacity, gpm=gpm)
    if not contact:
        est |= {"confidence": "low", "eta_seconds": None}
    if not contact:
        phase = "no_contact"
    elif est["target_reached"]:
        phase = "over" if running else "reached"
    elif running:
        phase = "running"
    else:
        phase = "stopped" if m["gallons"] > 0 else "waiting"
    planned = est["planned_gal"]
    return {**fill_out(f, m), "tank_pct": t.pct, "tank_name": t.name, "capacity_gal": capacity, "capacity_from": t.capacity_from,
            "elapsed_seconds": round((now - f.started_at).total_seconds()), "flow_gpm": flow, "flow_avg_gpm": round(gpm, 4) if gpm else None,
            "paused_at": f.paused_at, "phase": phase, "counter_start": f.counter_start,
            "done_at": now + timedelta(seconds=est["eta_seconds"]) if est["eta_seconds"] else None,
            "progress_pct": round(min(100.0, m["gallons"] / planned * 100), 1) if planned else None,
            **{k: round(v, 2) if isinstance(v, float) else v for k, v in est.items()}}
