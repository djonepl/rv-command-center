"""History of the internet connection in use, from the router's live status (network module poll).

Each change is recorded once with what is known about why:
  automatic  the link in use went down or lost internet, and the router failed over; or a
             higher-priority link came back and the router returned to it
  manual     the priority order changed (in RVCC, by a named user, or on the router itself)
  start      the first observation
  unknown    the router switched without a visible cause
Durations are worked out when reading (until the next change), and the campground stay from the
stay's own check-in and check-out times.
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import CollectorStatus, WanChange

log = logging.getLogger("rvcc.network.archive")
MANUAL_WINDOW = timedelta(minutes=3)


def provider_of(w: dict | None) -> str | None:
    if not w:
        return None
    key, name = str(w.get("interface", "")).lower(), str(w.get("name", "")).lower()
    if key.startswith("modem") or "cell" in name or "lte" in name or "5g" in name:
        return "cellular"
    if "starlink" in name or key == "wan":
        return "starlink"
    return "other"


def _snapshot(value: dict) -> dict:
    wans = [w for w in value.get("wans") or [] if isinstance(w, dict)]
    active = value.get("active_wan")
    cur = next((w for w in wans if w.get("name") == active), None)
    return {"active": active, "provider": provider_of(cur), "carrier": (cur or {}).get("carrier"),
            "order": [w.get("interface") for w in sorted(wans, key=lambda w: w.get("priority") or 99)],
            "states": {w.get("name"): w.get("state") for w in wans},
            "rank": {w.get("name"): w.get("priority") or 99 for w in wans}}


async def _manual_actor(session: AsyncSession, now: datetime) -> str | None:
    try:
        from rvcc.core.models import AuditEvent, User

        row = (await session.execute(select(AuditEvent).where(
            AuditEvent.action == "network.priority_changed", AuditEvent.at >= now - MANUAL_WINDOW)
            .order_by(AuditEvent.at.desc()).limit(1))).scalar_one_or_none()
        if row is None:
            return None
        user = await session.get(User, row.actor_id) if row.actor_id else None
        return user.display_name if user else "someone"
    except Exception:  # noqa: BLE001
        return None


async def observe(session: AsyncSession, value: dict, now: datetime, router_id: str = "main") -> WanChange | None:
    """Compare with the last status; record a change. Commits."""
    if value.get("load_balance"):
        return None  # several links in use at once: no single active connection to follow
    snap = _snapshot(value)
    await session.execute(insert(CollectorStatus).values(
        router_id=router_id, source="connection", state="ok", consecutive_failures=0, runs=0, imported=0, duplicates=0,
        malformed=0, stale_skipped=0, missing_intervals=0, meta={}).on_conflict_do_nothing())
    st = (await session.execute(select(CollectorStatus).where(CollectorStatus.router_id == router_id,
                                                              CollectorStatus.source == "connection"))).scalar_one()
    prev = (st.meta or {}).get("snapshot")
    change = None
    if prev is None or prev.get("active") != snap["active"]:
        kind, reason = classify(prev, snap)
        actor = await _manual_actor(session, now) if prev is not None and kind != "automatic" else None
        if actor:
            kind, reason = "manual", f"Priority changed in RVCC by {actor}"
        change = WanChange(at=now, from_name=(prev or {}).get("active"), from_provider=(prev or {}).get("provider"),
                           to_name=snap["active"], to_provider=snap["provider"], kind=kind, reason=reason[:200],
                           carrier=snap["carrier"])
        session.add(change)
    elif prev.get("carrier") != snap["carrier"] and snap["provider"] == "cellular" and snap["carrier"]:
        change = WanChange(at=now, from_name=prev.get("active"), from_provider=prev.get("provider"), to_name=snap["active"],
                           to_provider=snap["provider"], kind="unknown",
                           reason=f"SIM changed: {prev.get('carrier') or '?'} → {snap['carrier']}", carrier=snap["carrier"])
        session.add(change)
    st.meta = {"snapshot": snap}
    st.state, st.last_success_at, st.heartbeat_at = "ok", now, now
    st.runs += 1
    await session.commit()
    return change


def classify(prev: dict | None, snap: dict) -> tuple[str, str]:
    if prev is None:
        return "start", "First observation"
    old, new = prev.get("active"), snap["active"]
    if new is None:
        return "automatic", f"No connection: {old or 'the link'} went {snap['states'].get(old) or 'down'}"
    if prev.get("order") != snap["order"]:
        return "manual", "Priority order changed on the router"
    old_state = snap["states"].get(old)
    if old is None:
        return "automatic", f"{new} came up"
    if old_state not in ("up", None):
        why = "lost internet" if old_state == "no_internet" else "went down"
        return "automatic", f"Failover: {old} {why}"
    rank = snap.get("rank") or {}
    if rank.get(new, 99) < rank.get(old, 99):
        return "automatic", f"{new} is back (higher priority)"
    return "unknown", ""


async def history(session: AsyncSession, start: datetime, end: datetime, now: datetime, stays: list | None = None) -> list[dict]:
    """Changes in [start, end] with durations; stays = [(id, name, check_in, check_out)]."""
    rows = (await session.execute(select(WanChange).where(WanChange.at <= end).order_by(WanChange.at))).scalars().all()
    out = []
    for i, r in enumerate(rows):
        nxt = rows[i + 1].at if i + 1 < len(rows) else None
        if (nxt or now) < start:
            continue
        stay = next(((sid, name) for sid, name, a, b in (stays or []) if a <= r.at < b), None)
        out.append({"id": r.id, "at": r.at, "from": r.from_name, "from_provider": r.from_provider, "to": r.to_name,
                    "to_provider": r.to_provider, "kind": r.kind, "reason": r.reason, "carrier": r.carrier,
                    "until": nxt, "duration_s": round(((nxt or now) - r.at).total_seconds()), "ongoing": nxt is None,
                    "stay": {"id": str(stay[0]), "name": stay[1]} if stay else None})
    return out


def active_share(changes: list[dict], start: datetime, end: datetime) -> dict[str, float]:
    """Seconds each provider was in use within [start, end], from the change history."""
    out: dict[str, float] = {}
    for c in changes:
        a = max(c["at"], start)
        b = min(c["until"] or end, end)
        if b > a and c["to_provider"]:
            out[c["to_provider"]] = out.get(c["to_provider"], 0.0) + (b - a).total_seconds()
    return out
