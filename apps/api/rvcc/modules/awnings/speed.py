"""Whether an awning still travels as fast as when it was calibrated. Pure rules, no database.

Every movement over the whole travel is a measurement, also outside a calibration. It is compared with the travel time in use.
What follows from a difference:
- the stated error of the estimate gets larger, at once;
- two runs in a row that differ in the same way are called a change of speed, and a new calibration is suggested.
Nothing here changes a travel time or a position. A motor that ran longer may also have been held at the end of its travel, so a
long run is no proof of where the awning is.

The first run in a direction after a rest took longer than the ones right after it, in all eight cases measured on 2026-12-31
(3 to 15%). Why is not known. So the rest before each run is worked out, and first runs are compared with first runs.
"""

import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from . import engine

SIGNIFICANT = 0.05  # a smaller difference is the usual scatter
RECENT = 3  # runs per direction that count for the stated error
ENOUGH = 2  # runs in a row that make a change of speed
RESTED = timedelta(minutes=20)  # a run after this much rest is a first run. A starting value: series had a minute or so between runs
MATTERS = 0.5  # a shorter movement than this share of the run does not end a rest


@dataclass
class Move:
    direction: str
    started_at: datetime
    ended_at: datetime
    seconds: float | None
    from_position: float | None = None


@dataclass
class Run:
    """One movement over the whole travel."""

    direction: str
    seconds: float
    at: datetime
    confirmed: bool  # somebody saw both ends. Otherwise the estimate says so, and only a run that reached the end is known as one
    change: float  # against the travel time in use, as a share of it. First runs after a rest: against what those took in the calibration


def rests(moves: list[Move]) -> list[timedelta | None]:
    """How long the motor had not run in the same direction before each movement, as far as RVCC saw. moves: oldest first.
    None: nothing earlier is known. The same direction, because the first retraction right after the first extension was slow too."""
    out: list[timedelta | None] = []
    for i, m in enumerate(moves):
        end = next((x.ended_at for x in reversed(moves[:i]) if x.direction == m.direction
                    and (x.seconds is None or m.seconds is None or x.seconds >= MATTERS * m.seconds)), None)
        out.append(None if end is None else m.started_at - end)
    return out


def is_first(rest: timedelta | None) -> bool:
    return rest is not None and rest >= RESTED


@dataclass
class Speed:
    runs: list[Run] = field(default_factory=list)  # newest first
    change: float | None = None  # a change of speed: the usual difference of the latest runs, above 0: slower
    count: int = 0  # how many runs in a row say so
    shares: dict[str, float] = field(default_factory=dict)  # by direction: what the estimate may be wrong by because of it

    @property
    def slower(self) -> bool:
        return self.change is not None and self.change > 0


def full_runs(moves: list[Move], looks: list[tuple[datetime, float | None]], cfg: engine.Config, since: dict[str, datetime],
              first: dict[str, float] | None = None) -> list[Run]:
    """first: by direction, how much longer the first run after a rest took in the calibration. moves and looks oldest first. looks: when somebody said where it is (None: unknown). since: when each travel time was put to use."""
    out = []
    rested = rests(moves)
    for i, m in enumerate(moves):
        full = cfg.full(m.direction)
        if full is None or m.seconds is None or (m.direction in since and m.started_at < since[m.direction]):
            continue
        begin, end = (0.0, 100.0) if m.direction == engine.OPENING else (100.0, 0.0)
        before = [p for at, p in looks if at <= m.started_at and (i == 0 or at >= moves[i - 1].ended_at)][-1:]
        after = [p for at, p in looks if at >= m.ended_at and (i + 1 == len(moves) or at <= moves[i + 1].started_at)][:1]
        if (before and before[0] != begin) or (after and after[0] != end):
            continue  # somebody saw it elsewhere
        reached = (m.from_position is not None and abs(m.from_position - begin) <= engine.EDGE
                   and full <= m.seconds <= full * (1 + engine.OVERRUN / 100))
        if (before and after) or reached:
            usual = full * (1 + (first or {}).get(m.direction, 0.0)) if is_first(rested[i]) else full
            out.append(Run(m.direction, m.seconds, m.ended_at, bool(before and after), m.seconds / usual - 1))
    return out[::-1]


def judge(runs: list[Run]) -> Speed:
    """runs: newest first."""
    out = Speed(runs)
    row: list[float] = []
    for r in runs:
        if abs(r.change) < SIGNIFICANT or (row and (r.change > 0) != (row[0] > 0)):
            break
        row.append(r.change)
    if len(row) >= ENOUGH:
        out.change, out.count = statistics.median(row), len(row)
    for d in engine.MOVING:
        mine = [abs(r.change) for r in runs if r.direction == d][:RECENT]
        most = max(mine) if mine else abs(out.change or 0)
        out.shares[d] = most if most >= SIGNIFICANT else 0.0
    return out


@dataclass
class Session:
    """What one calibration session says about one direction, on its own."""

    seconds: float | None
    samples: int
    valid: bool  # good enough to take the place of all earlier measurements


def session(seconds: list[float], parts: list[int], first: list[bool] | None = None) -> Session:
    """A session replaces older ones only with two or more uninterrupted runs that agree. A slow first one does not spoil them."""
    runs = [engine.Sample(str(i), s, p, first=f) for i, (s, p, f) in enumerate(zip(seconds, parts, first or [False] * len(parts), strict=True)) if p <= 1]
    aside, _ = engine.apart(runs)
    m = engine.summarize([x.seconds for x in runs if x.id not in aside])
    return Session(None, 0, False) if m is None else Session(m.seconds, m.samples, m.samples >= ENOUGH and m.spread <= engine.SPREAD_OK)
