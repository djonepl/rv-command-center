"""When a raised tank alert may end.

The tank sensors report in steps, so a tank right at a step edge flips between two readings (1/3 and
2/3) for hours. Ending the alert on every lower reading would raise, and announce, it again on every
higher one. A raised alert therefore stays, at its severity, until one of these:

- a dump (grey/black) or refill (fresh) was recorded, by hand or by detection, since it was raised;
- the level is two steps past the alert's threshold (2/3 to empty) and has been for CLEAR_FAR;
- the level has stayed on the good side of the threshold for CLEAR_STEP without going back.
"""

from collections.abc import Callable
from datetime import datetime, timedelta

from .events import QUICK_SETTLE, STEP

CLEAR_FAR = QUICK_SETTLE
# One step is no proof of a real change. A grey/black tank only goes down when dumped, so wait long;
# a fresh tank can really be topped up by one step.
CLEAR_STEP = {"fresh": timedelta(hours=3)}
CLEAR_STEP_WASTE = timedelta(hours=12)


def good_since(points: list, at_level: Callable[[float], bool], now: datetime) -> datetime:
    """Since when every known reading has been on the good side. Gaps count neither way."""
    since = None
    for at, v in points:
        if v is None:
            continue
        if at_level(v):
            since = None
        elif since is None:
            since = at
    return since or now  # the newest reading may not be stored yet


def may_clear(tank_type: str | None, pct: float, threshold: float, since: datetime, now: datetime, emptied: bool) -> bool:
    """Pure: may an alert raised at `threshold` end, now that the level reads `pct` on its good side?"""
    if emptied:
        return True
    past = pct - threshold if tank_type == "fresh" else threshold - pct
    held = now - since
    return held >= CLEAR_STEP.get(tank_type or "", CLEAR_STEP_WASTE) or (past >= 2 * STEP and held >= CLEAR_FAR)
