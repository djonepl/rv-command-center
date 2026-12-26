"""Dump and refill events, inferred from the stepped level history or logged by hand, and tank usage.

The tank sensors report in steps (empty, 1/3, 2/3, full), so detection is deliberately cautious:

- A level only counts once it has held for `settle_minutes` (a setting, 20 by default). A brief
  bounce such as 66 -> 33 -> 66 is ignored.
- Grey/black: a settled drop from at least 1/3 to empty is an inferred dump. A drop of two steps or
  more (2/3 or full to empty) is unlikely to be sensor bounce at a step edge, so empty only has to
  hold for QUICK_SETTLE, unless the level then jumps straight back. That also catches a tank that starts filling again soon after the dump.
- Fresh: a settled rise of at least one step that ends at 2/3 or full is an inferred refill.
- An unavailable gap is skipped, never read as empty.
- A drop while a grey tank's valve is marked open is no dump: the water just runs out. Only the first
  drop after opening counts, when the tank had something in it before (opening it emptied it).
- Until a change has held long enough it is `pending`: shown as "confirming", not yet recorded.

Inferred events are always labelled inferred and can be dismissed. They never complete checklist
tasks or trigger anything; they only fill "last dump" and "last refill" and the usage figures.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

Period = tuple[datetime, datetime | None]  # a valve left open: from, to (None = still open)

EMPTY = 1.0
STEP = 30.0  # a rise or drop of one sensor step (33 %), with margin
QUICK_SETTLE = timedelta(minutes=10)
SAME_EVENT = timedelta(minutes=60)  # two records this close together are the same dump or refill


@dataclass(frozen=True)
class Inferred:
    kind: str  # dump, refill
    at: datetime
    from_pct: float
    to_pct: float


def hold_needed(prev: float | None, v: float, tank_type: str | None, settle: timedelta) -> timedelta:
    """How long level `v` must hold to count, coming from the settled level `prev`."""
    if tank_type in ("grey", "black") and prev is not None and v <= EMPTY and prev - v >= 2 * STEP:
        return min(QUICK_SETTLE, settle)
    return settle


def settled(points: list[tuple[datetime, float | None]], tank_type: str | None, settle: timedelta,
            now: datetime) -> list[tuple[datetime, float]]:
    """Levels that held long enough, in order, with consecutive repeats merged. Gaps are skipped."""
    out: list[tuple[datetime, float]] = []
    for i, (at, v) in enumerate(points):
        if v is None:
            continue
        until = points[i + 1][0] if i + 1 < len(points) else now
        prev = out[-1][1] if out else None
        following = next((x for _, x in points[i + 1:] if x is not None), None)
        jumped_back = prev is not None and following is not None and following >= prev
        if until - at < (settle if jumped_back else hold_needed(prev, v, tank_type, settle)):
            continue
        if out and out[-1][1] == v:
            continue
        out.append((at, v))
    return out


def drained_while_open(filled_at: datetime, emptied_at: datetime, opened: list[Period]) -> bool:
    """Whether the tank both filled and emptied during one open period."""
    return any(start <= filled_at and (end is None or emptied_at <= end) for start, end in opened)


def infer(points: list[tuple[datetime, float | None]], tank_type: str | None, settle: timedelta, now: datetime,
          opened: list[Period] | None = None) -> list[Inferred]:
    levels = settled(points, tank_type, settle, now)
    found: list[Inferred] = []
    for (prev_at, prev), (at, cur) in zip(levels, levels[1:], strict=False):
        if tank_type in ("grey", "black") and prev >= 33 - 2 and cur <= EMPTY:
            if drained_while_open(prev_at, at, opened or []):
                continue
            found.append(Inferred("dump", at, prev, cur))
        elif tank_type == "fresh" and cur - prev >= STEP and cur >= 66 - 2:
            found.append(Inferred("refill", at, prev, cur))
    return found


def recorded(kind: str, at: datetime, known: list[tuple[str, datetime]]) -> bool:
    """Whether this dump or refill is already in the log, inferred, dismissed or logged by hand."""
    return any(k == kind and abs(at - t) < SAME_EVENT for k, t in known)


def pending(points: list[tuple[datetime, float | None]], tank_type: str | None, settle: timedelta,
            known: list[tuple[str, datetime]], opened: list[Period] | None = None) -> dict | None:
    """The dump or refill the newest reading will become if it holds, unless it is already recorded."""
    if not points or points[-1][1] is None:
        return None
    at = points[-1][0]
    found = infer(points, tank_type, settle, at + settle, opened)
    if not found or found[-1].at != at or recorded(found[-1].kind, at, known):
        return None
    f = found[-1]
    return {"kind": f.kind, "at": at, "from_pct": f.from_pct, "to_pct": f.to_pct,
            "confirm_at": at + hold_needed(f.from_pct, f.to_pct, tank_type, settle)}


def usage(points: list[tuple[datetime, float | None]], events: list[dict], tank_type: str | None, now: datetime,
          opened: list[Period] | None = None) -> dict:
    """Usage figures for one tank from its history and its (not dismissed) events, newest last.

    - last_event: the newest dump (grey/black) or refill (fresh), manual or inferred.
    - average_days_between: mean gap between the last up to 6 such events (needs 2 or more).
    - steps_since_event: when the level first reached each step after the last event, so you can see
      how long the tank took to fill (grey/black) or use (fresh) a third.
    Time with the valve left open is not normal use: a gap that touches it is left out of the average,
    and steps stop at the moment it was opened.
    """
    kind = "refill" if tank_type == "fresh" else "dump"
    evs = sorted((e for e in events if e["kind"] == kind and not e.get("dismissed")), key=lambda e: e["at"])
    last = evs[-1] if evs else None
    recent = evs[-6:]
    gaps = [(b["at"] - a["at"]).total_seconds() / 86400 for a, b in zip(recent, recent[1:], strict=False)
            if not any(start < b["at"] and (end is None or end > a["at"]) for start, end in opened or [])]
    steps: list[dict] = []
    if last is not None:
        targets = (66.0, 33.0, 0.0) if kind == "refill" else (33.0, 66.0, 100.0)
        stop = min((max(start, last["at"]) for start, end in opened or [] if end is None or end > last["at"]), default=None)
        after = [(at, v) for at, v in points if at >= last["at"] and v is not None and (stop is None or at < stop)]
        for t in targets:
            hit = next((at for at, v in after if (v <= t + 2 if kind == "refill" else v >= t - 2)), None)
            if hit is not None and not (kind == "refill" and t == 66.0 and (last.get("to_pct") or 100) <= 68):
                steps.append({"level": t, "at": hit, "days_after": round((hit - last["at"]).total_seconds() / 86400, 1)})
    return {
        "kind": kind,
        "last_event": last,
        "days_since": round((now - last["at"]).total_seconds() / 86400, 1) if last else None,
        "average_days_between": round(sum(gaps) / len(gaps), 1) if gaps else None,
        "events_counted": len(recent),
        "steps_since_event": steps,
    }
