"""Dump and refill events, inferred from the stepped level history or logged by hand, and tank usage.

The tank sensors report in steps (empty, 1/3, 2/3, full), so detection is deliberately cautious:

- A level only counts once it has held for `settle_minutes` (a setting, 20 by default). A brief
  bounce such as 66 -> 33 -> 66 is ignored.
- Grey/black: a settled drop from at least 1/3 to empty is an inferred dump.
- Fresh: a settled rise of at least one step that ends at 2/3 or full is an inferred refill.
- An unavailable gap is skipped, never read as empty.

Inferred events are always labelled inferred and can be dismissed. They never complete checklist
tasks or trigger anything; they only fill "last dump" and "last refill" and the usage figures.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

EMPTY = 1.0
STEP = 30.0  # a rise or drop of one sensor step (33 %), with margin


@dataclass(frozen=True)
class Inferred:
    kind: str  # dump, refill
    at: datetime
    from_pct: float
    to_pct: float


def settled(points: list[tuple[datetime, float | None]], settle: timedelta, now: datetime) -> list[tuple[datetime, float]]:
    """Levels that held for at least `settle`, in order, with consecutive repeats merged. Gaps are skipped."""
    out: list[tuple[datetime, float]] = []
    for i, (at, v) in enumerate(points):
        if v is None:
            continue
        until = points[i + 1][0] if i + 1 < len(points) else now
        if until - at < settle:
            continue
        if out and out[-1][1] == v:
            continue
        out.append((at, v))
    return out


def infer(points: list[tuple[datetime, float | None]], tank_type: str | None, settle: timedelta, now: datetime) -> list[Inferred]:
    levels = settled(points, settle, now)
    found: list[Inferred] = []
    for (_, prev), (at, cur) in zip(levels, levels[1:], strict=False):
        if tank_type in ("grey", "black") and prev >= 33 - 2 and cur <= EMPTY:
            found.append(Inferred("dump", at, prev, cur))
        elif tank_type == "fresh" and cur - prev >= STEP and cur >= 66 - 2:
            found.append(Inferred("refill", at, prev, cur))
    return found


def usage(points: list[tuple[datetime, float | None]], events: list[dict], tank_type: str | None, now: datetime) -> dict:
    """Usage figures for one tank from its history and its (not dismissed) events, newest last.

    - last_event: the newest dump (grey/black) or refill (fresh), manual or inferred.
    - average_days_between: mean gap between the last up to 6 such events (needs 2 or more).
    - steps_since_event: when the level first reached each step after the last event, so you can see
      how long the tank took to fill (grey/black) or use (fresh) a third.
    """
    kind = "refill" if tank_type == "fresh" else "dump"
    evs = sorted((e for e in events if e["kind"] == kind and not e.get("dismissed")), key=lambda e: e["at"])
    last = evs[-1] if evs else None
    recent = evs[-6:]
    gaps = [(b["at"] - a["at"]).total_seconds() / 86400 for a, b in zip(recent, recent[1:], strict=False)]
    steps: list[dict] = []
    if last is not None:
        targets = (66.0, 33.0, 0.0) if kind == "refill" else (33.0, 66.0, 100.0)
        after = [(at, v) for at, v in points if at >= last["at"] and v is not None]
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
