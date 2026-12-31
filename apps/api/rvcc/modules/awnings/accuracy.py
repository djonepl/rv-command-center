"""How good the position estimate is. Pure rules, no database.

Each time somebody looks at an awning, what RVCC had estimated is compared with what they saw. Nothing here changes a position:
not even a run of alike errors is a reason to call an awning retracted. Only a person's look does that.

A comparison covers the movements between two looks:
- error: the estimate minus what was seen, in points of the full travel. Above 0: the awning was further in than estimated.
- at an end: the running time was long enough to reach an end, and the estimate cannot go past one. Such a run says little.
- part of a calibration: the travel time comes from that very run, so it proves nothing about it.
Neither of the last two counts in the figures.
"""

import statistics
from dataclasses import dataclass, field
from datetime import datetime

from . import engine

EYE = engine.EYE
SCALE_FROM, SCALE_LAST, SCALE_MAX = 3, 10, 3.0
CURVE_FROM, CURVE_SPAN, CURVE_POINTS = 4, 30.0, 4.0


@dataclass
class Leg:
    direction: str
    seconds: float


@dataclass
class Look:
    """What somebody saw, what they had seen the time before, and the movements in between."""

    at: datetime
    start: float
    seen: float
    legs: list[Leg]
    exact: bool = True  # fully retracted or extended, not a percentage judged by eye
    calibration: bool = False
    said: float | None = None  # the estimate at that time, with the travel times in use then
    by: str | None = None


@dataclass
class Compared:
    look: Look
    estimate: float  # with the travel times in use today
    error: float
    margin: float  # what RVCC states today as the possible error of such an estimate
    at_end: bool
    direction: str  # opening, closing, both

    @property
    def counts(self) -> bool:
        return not (self.at_end or self.look.calibration)

    @property
    def allowed(self) -> float:
        return self.margin + (0 if self.look.exact else EYE)


def compare(look: Look, cfg: engine.Config) -> Compared | None:
    """None: nothing moved, or a travel time is missing."""
    if not look.legs or any(cfg.full(x.direction) is None for x in look.legs):
        return None
    pos, margin, at_end = look.start, 0.0 if look.start in (0, 100) else EYE, False
    for x in look.legs:
        new, over = engine.travelled(engine.State(position=pos), x.direction, x.seconds, cfg)
        margin += engine.growth(x.direction, abs(new - pos), cfg)
        pos, at_end = new, at_end or over > 0
    ways = {x.direction for x in look.legs}
    return Compared(look, pos, pos - look.seen, margin, at_end, ways.pop() if len(ways) == 1 else "both")


@dataclass
class Figures:
    count: int = 0
    bias: float | None = None  # the usual error with its sign
    typical: float | None = None  # the usual size of the error
    worst: float | None = None
    within: int = 0  # how many were inside the stated margin


def figures(items: list[Compared]) -> Figures:
    x = [c for c in items if c.counts]
    if not x:
        return Figures()
    e = [c.error for c in x]
    return Figures(len(x), statistics.median(e), statistics.median(map(abs, e)), max(map(abs, e)), sum(abs(c.error) <= c.allowed for c in x))


def scale(items: list[Compared]) -> float:
    """By how much to widen the stated error, from the latest comparisons, newest last. It is never made narrower than the rule."""
    x = [c for c in items if c.counts][-SCALE_LAST:]
    if len(x) < SCALE_FROM:
        return 1.0
    return min(SCALE_MAX, max(1.0, *(max(0.0, abs(c.error) - (0 if c.look.exact else EYE)) / c.margin for c in x)))


@dataclass
class Curve:
    """Whether the awning travels at an even speed. Only a finding: the estimate does not use it."""

    points: int = 0
    needed: int = CURVE_FROM
    result: str = "too_few"  # too_few, even, uneven
    bulge: float | None = None  # points by which the middle of the travel differs from an even speed


def curve(items: list[Compared], direction: str, cfg: engine.Config) -> Curve:
    """From single runs that began at an end and were judged by eye on the way: seen = u + c * u * (1 - u), u the share of the time."""
    begin = 0.0 if direction == engine.OPENING else 100.0
    pts = []
    for c in items:
        if c.direction == direction and c.look.start == begin and not c.look.exact and not c.at_end:
            u = sum(x.seconds for x in c.look.legs) / cfg.full(direction)
            pts.append((u, (c.look.seen if begin == 0 else 100 - c.look.seen) / 100 - u))
    out = Curve(len(pts))
    if len(pts) < CURVE_FROM or (max(u for u, _ in pts) - min(u for u, _ in pts)) * 100 < CURVE_SPAN:
        return out
    w = [u * (1 - u) for u, _ in pts]
    c = sum(a * d for a, (_, d) in zip(w, pts, strict=True)) / sum(a * a for a in w)
    before, after = sum(d * d for _, d in pts), sum((d - c * a) ** 2 for a, (_, d) in zip(w, pts, strict=True))
    out.bulge = c * 25  # at half the time, in points
    # Uneven only when it is more than an eye can be off by chance, and the curve explains most of what is seen.
    out.result = "uneven" if abs(out.bulge) >= CURVE_POINTS and after < before / 2 else "even"
    return out


@dataclass
class Report:
    compared: list[Compared] = field(default_factory=list)  # oldest first
    all: Figures = field(default_factory=Figures)
    extend: Figures = field(default_factory=Figures)
    retract: Figures = field(default_factory=Figures)
    both: Figures = field(default_factory=Figures)
    curves: dict[str, Curve] = field(default_factory=dict)
    scale: float = 1.0
    not_seen: int = 0  # looks that could not be compared because a movement in between was not fully seen


def report(looks: list[Look], cfg: engine.Config, not_seen: int = 0) -> Report:
    x = [c for c in (compare(k, cfg) for k in looks) if c is not None]

    def of(way: str) -> Figures:
        return figures([c for c in x if c.direction == way])

    return Report(x, figures(x), of(engine.OPENING), of(engine.CLOSING), of("both"),
                  {d: curve(x, d, cfg) if cfg.full(d) else Curve() for d in engine.MOVING}, scale(x), not_seen)
