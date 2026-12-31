"""What the controller reports about an awning motor's load, run by run. Pure rules, no database.

The figures come from the OneControl test copy on Argus (integrations/onecontrol, from rvcc11), which reads them out of the motor's own
state reports. That they are amps is very likely and not proven: nobody has held a meter against it. A report comes every few seconds
and when something changes, so a short peak can be missed.

Nothing here moves or stops a motor, and nothing here changes a position, its confidence or a travel time. A load that rises at the end
fits an awning that has reached its stop. It fits an obstacle, a jammed arm or a gust just as well.
"""

import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import engine

STATES = {"extending": engine.OPENING, "retracting": engine.CLOSING}
SETTLED = 1.0  # seconds. What a motor draws right after starting is not its usual load
STEP = 0.5  # seconds
RISE = 1.5  # times the usual load. On 2026-12-31 it was 3.2 to 4.1 times in every full retraction
AT_END = 1.0  # seconds. An older report says nothing about the end
SAME_PUSH = timedelta(seconds=5)  # a run in the same direction this soon after: the switch was let go in between
ENOUGH = 3  # runs on each side for a comparison over time


class Report(BaseModel):
    """One finished run as the awning sensor carries it. Anything unexpected is refused."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)

    at: AwareDatetime
    state: str
    seconds: float = Field(ge=0, le=3600)
    ended_by: str = Field(max_length=60)
    start_seen: bool
    rested_s: float | None = Field(None, ge=0)
    longest_gap_s: float | None = Field(None, ge=0)
    longest_silence_s: float | None = Field(None, ge=0)
    amps_unverified: list[tuple[float, float | None]] = Field(max_length=200)
    fault_codes_unverified: list[int] = Field(default_factory=list, max_length=20)
    volts: list[tuple[float | None, float]] = Field(default_factory=list, max_length=200)

    @field_validator("state")
    @classmethod
    def _state(cls, v: str) -> str:
        if v not in STATES:
            raise ValueError("not a movement")
        return v

    @field_validator("amps_unverified")
    @classmethod
    def _amps(cls, v: list) -> list:
        if any(not 0 <= a <= 256 for _, a in v if a is not None):
            raise ValueError("not a current")
        return v

    def direction(self, swap: bool) -> str:
        d = STATES[self.state]
        return d if not swap else engine.CLOSING if d == engine.OPENING else engine.OPENING

    def data(self) -> dict:
        return {"ended_by": self.ended_by, "start_seen": self.start_seen, "rested_s": self.rested_s, "gap_s": self.longest_gap_s,
                "silence_s": self.longest_silence_s, "amps": self.amps_unverified, "faults": self.fault_codes_unverified, "volts": self.volts}


def read(attributes: dict | None) -> list[Report]:
    """The finished runs in a sensor's attributes. An older integration has none."""
    found = (attributes or {}).get("recent_runs")
    out = []
    for x in found[-20:] if isinstance(found, list) else []:
        try:
            out.append(Report.model_validate(x))
        except ValidationError:
            continue
    return out


@dataclass
class Load:
    usual: float | None  # the middle one of the reports while running, over the time, without the start and the end
    peak: float | None
    end: float | None  # the last report of the running motor
    end_before: float | None  # how long before the stop that was, in seconds
    rise: bool | None  # whether the load rose at the end. None: cannot be told
    volts: tuple[float, float] | None  # lowest and highest


def analyze(seconds: float, data: dict) -> Load:
    known = [(t, a) for t, a in data.get("amps") or [] if a is not None]
    seen = data.get("ended_by") == "stopped"
    running = [(t, a) for t, a in known if t < seconds] if seen else known  # the last one is the stop itself
    supply = data.get("volts") or []
    # A reading from before the start (without a time) can still be low from the run before. On 2026-12-31 one was: 13.375 V.
    volts = [v for t, v in supply if t is not None] or [v for _, v in supply]
    usual = _usual(running, seconds - AT_END)
    end, before = (running[-1][1], round(seconds - running[-1][0], 3)) if running and seen else (None, None)
    rise = None if usual is None or end is None or before > AT_END or usual <= 0 else end >= RISE * usual
    return Load(_r(usual), max((a for _, a in running), default=None), end, before, rise, (min(volts), max(volts)) if volts else None)


def _usual(reports: list[tuple[float, float]], until: float) -> float | None:
    """The mean load over the time, not over the reports: those come in bunches. Two much alike retractions of 2026-12-31
    gave 4.2 and 5.0 A as the middle report, and 4.6 and 4.8 A over the time."""
    until = min(until, reports[-1][0]) if reports else 0.0
    if len([t for t, _ in reports if SETTLED <= t]) < 2 or until - SETTLED < 2 * STEP:
        return None
    at, i, t = [], 0, SETTLED
    while t <= until:
        while reports[i + 1][0] <= t and i + 2 < len(reports):
            i += 1
        at.append(reports[i][1])  # a report comes when something changes, so the last one holds until the next
        t += STEP
    return statistics.fmean(at)


def _r(v: float | None) -> float | None:
    return None if v is None else round(v, 2)


@dataclass
class Run:
    direction: str
    at: datetime
    seconds: float
    load: Load


def went_on(run: Run, later: Run | None) -> float | None:
    """The pause in seconds when the next run went on in the same direction right after. later: the next one of this awning."""
    if later is None or later.direction != run.direction:
        return None
    pause = later.at - (run.at + timedelta(seconds=run.seconds))
    return round(max(pause.total_seconds(), 0.0), 2) if pause <= SAME_PUSH else None


@dataclass
class Summary:
    runs: int = 0
    interrupted: int = 0  # went on right after
    interrupted_rise: int = 0
    others: int = 0  # not interrupted, and the end was reported in time
    others_rise: int = 0
    usual: float | None = None  # the latest runs
    before: float | None = None  # the ones before those
    change: float | None = None  # share


def summarize(runs: list[Run], direction: str) -> Summary:
    """runs: of one awning, oldest first, both directions."""
    out, usual = Summary(), []
    for i, r in enumerate(runs):
        if r.direction != direction:
            continue
        out.runs += 1
        paused = went_on(r, runs[i + 1] if i + 1 < len(runs) else None) is not None
        # The load falls on the way in, from 6 to 3 A. So a part of the way cannot be compared with a whole one.
        if r.load.usual is not None and not paused and not (i and went_on(runs[i - 1], r) is not None):
            usual.append(r.load.usual)
        if r.load.rise is None:
            continue
        if paused:
            out.interrupted, out.interrupted_rise = out.interrupted + 1, out.interrupted_rise + r.load.rise
        else:
            out.others, out.others_rise = out.others + 1, out.others_rise + r.load.rise
    if usual:
        out.usual = _r(statistics.median(usual[-ENOUGH:]))
    if len(usual) >= 2 * ENOUGH:
        out.before = _r(statistics.median(usual[:-ENOUGH]))
        out.change = None if not out.before else round(out.usual / out.before - 1, 3)
    return out
