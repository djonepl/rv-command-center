"""Counting water from the meter's readings. Pure logic: readings go in one at a time, effects come out.

The meter's cumulative counter is the only source of gallons that are counted. A few things make that
harder than subtracting numbers, and shape this file:

* The counter was seen to move only when the water stops. So a rise belongs to the session that just
  ran, not to the second it arrived. The flow readings say how to spread it over the hours.
* The meter also counts each run by itself (the session reading). It moves while water runs, so it says best
  how much a running session used, and it checks the finished one. It never adds to the totals.
* Bluetooth drops out. Water that ran meanwhile shows up as one jump afterwards. It is counted, but
  only as "used between then and now": no session and no time of day is made up for it.

Unavailable or unknown readings are None here and never mean zero. The state is a plain dict-like
dataclass that is stored after every step, so a restart continues where it was.
"""

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta

EPS = 0.005  # gallons: smaller differences are rounding (for example after converting liters)
AWAIT_LIMIT = timedelta(hours=1)  # how long a finished session may wait for a late counter update
JUMP_SLACK = 100.0  # gallons a counter may always rise at once (a long fill that began before we looked)


@dataclass(frozen=True)
class Obs:
    """What the meter said at one moment, in gallons and gallons per minute. None = not available."""

    at: datetime
    counter: float | None = None
    flow: float | None = None
    once: float | None = None
    # True when nothing can have been missed since the previous reading (replayed from Home Assistant's history).
    continuous: bool = False


@dataclass(frozen=True)
class Config:
    min_flow_gpm: float = 0.02
    merge_seconds: float = 30
    settle_seconds: float = 120
    max_gap_seconds: float = 180
    lost_flow_seconds: float = 600
    reset_confirm_seconds: float = 60
    max_gpm: float = 15


@dataclass
class Session:
    id: str
    started_at: datetime
    since: datetime  # the water may have been running from here (equal to started_at when the start was seen)
    start_known: bool = True
    ended_at: datetime | None = None
    end_known: bool = True
    estimate: float = 0.0  # gallons from the flow readings
    booked: float = 0.0  # gallons from the counter
    counted_after_end: bool = False
    shared: bool = False  # one counter rise covered this session and the one before: neither can claim it
    hours: dict[str, float] = field(default_factory=dict)
    peak: float = 0.0
    flow_seconds: float = 0.0
    once_before: float | None = None
    resumed: bool = False
    estimate_counted: float | None = None  # the flow estimate at the counter's last move: only water after it is pending
    carried: float = 0.0  # uncounted gallons of an earlier session waiting for the same counter move
    # The meter's own session reading, across restarts of it during this session. It may or may not have gone on from
    # the previous session's value; which of the two it was is decided by the flow (meter()).
    meter_done: float = 0.0
    meter_now: float | None = None
    meter_from: float = 0.0

    def meter(self) -> float | None:
        """Gallons of this session by the meter's session reading, None when it says nothing believable."""
        if self.meter_now is None:
            return None
        fits = [v for v in {self.meter_now, self.meter_now - self.meter_from}
                if EPS < self.meter_done + v and self.estimate / 2 - 1 <= self.meter_done + v <= self.estimate * 2 + 1]
        return min((self.meter_done + v for v in fits), key=lambda v: abs(v - self.estimate), default=None)

    def best(self) -> tuple[float, str]:
        """Gallons without the counter."""
        m = self.meter()
        return (self.estimate, "estimate") if m is None else (m, "meter")

    def gallons(self) -> tuple[float, str]:
        if self.booked <= EPS or self.shared:
            return self.best()
        if self.ended_at is None and self.uncounted() > EPS:  # the counter moved, and water went on running
            return self.booked + self.uncounted(), "estimate"
        return self.booked, "counter"

    def uncounted(self) -> float:
        """Water of this session that is not in the totals yet: shown as estimated until the counter moves."""
        if self.counted_after_end:
            return 0.0
        if self.estimate_counted is None:
            return max(0.0, self.best()[0] - self.booked) + self.carried
        return max(0.0, self.estimate - self.estimate_counted) + self.carried


@dataclass
class State:
    source: str | None = None  # the counter's entity id
    last_at: datetime | None = None
    lost_at: datetime | None = None  # last contact before the readings stopped
    counter: float | None = None
    confirmed_at: datetime | None = None  # last time the counter was read
    changed_at: datetime | None = None  # last time it moved
    drop_since: datetime | None = None
    before_reset: float | None = None
    reset_counted: float = 0.0
    flow: float | None = None
    flow_at: datetime | None = None
    once: float | None = None
    fast_since: datetime | None = None  # the flow has been above the limit for a high flow since then
    session: Session | None = None
    awaiting: Session | None = None  # finished, but the counter has not moved for it yet

    def dump(self) -> dict:
        def plain(v):
            if isinstance(v, datetime):
                return v.isoformat()
            if isinstance(v, dict):
                return {k: plain(x) for k, x in v.items()}
            return v
        return plain(asdict(self))

    @classmethod
    def load(cls, data: dict | None) -> "State":
        data = dict(data or {})
        times = {"last_at", "lost_at", "confirmed_at", "changed_at", "drop_since", "flow_at", "fast_since", "started_at", "since", "ended_at"}

        def parse(d: dict, kind):
            known = {k: v for k, v in d.items() if k in kind.__dataclass_fields__}
            return kind(**{k: datetime.fromisoformat(v) if k in times and v else v for k, v in known.items()})
        for k in ("session", "awaiting"):
            if data.get(k):
                data[k] = parse(data[k], Session)
        return parse(data, cls)


# ---- effects: what has to be written down ----------------------------------------------------------
@dataclass(frozen=True)
class Book:
    """Gallons to count once. hours: how they spread over UTC hours, or None when only the window is known."""

    kind: str
    start: datetime
    end: datetime
    gallons: float
    hours: dict[datetime, float] | None
    session_id: str | None
    counter_from: float
    counter_to: float


@dataclass(frozen=True)
class Flowed:
    hour: datetime
    seconds: float
    peak: float


@dataclass(frozen=True)
class Covered:
    start: datetime
    end: datetime


@dataclass(frozen=True)
class SaveSession:
    session: Session


@dataclass(frozen=True)
class Note:
    at: datetime
    kind: str
    detail: dict


def pending(st: State, now: datetime) -> dict[datetime, float]:
    """{UTC hour: gallons} that ran but that the counter has not shown yet."""
    out: dict[datetime, float] = {}
    for s in (st.session, st.awaiting):
        if s is None or (s.ended_at is not None and now - s.ended_at >= AWAIT_LIMIT):
            continue
        gallons = s.uncounted()
        if gallons <= EPS:
            continue
        total = sum(s.hours.values())
        weights = {datetime.fromisoformat(k): v / total for k, v in s.hours.items()} if total > 0 else {hour_of(s.started_at): 1.0}
        for h, w in weights.items():
            out[h] = out.get(h, 0.0) + gallons * w
    return out


Effect = Book | Flowed | Covered | SaveSession | Note


def hour_of(t: datetime) -> datetime:
    return t.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def by_hour(start: datetime, end: datetime) -> list[tuple[datetime, float]]:
    """[(UTC hour, seconds of the span inside it)]"""
    out, t = [], start
    while t < end:
        h = hour_of(t)
        stop = min(end, h + timedelta(hours=1))
        out.append((h, (stop - t).total_seconds()))
        t = stop
    return out


class _Step:
    def __init__(self, st: State, o: Obs, cfg: Config) -> None:
        self.st, self.o, self.cfg = st, o, cfg
        self.out: list[Effect] = []
        self.gap = False

    def older(self, t: datetime | None, seconds: float) -> bool:
        return t is not None and (self.o.at - t).total_seconds() > seconds

    def run(self) -> list[Effect]:
        st, o = self.st, self.o
        if st.last_at is not None and o.at <= st.last_at:
            return []  # a duplicate, or out of order
        if st.last_at is not None and st.lost_at is None:
            if o.counter is None or (not o.continuous and self.older(st.last_at, self.cfg.max_gap_seconds)):
                st.lost_at = st.last_at
            else:
                self.out.append(Covered(st.last_at, o.at))
        elif o.counter is None and st.lost_at is None:
            st.lost_at = o.at
        self.gap = self.older(st.lost_at, self.cfg.max_gap_seconds)
        self.flow()
        self.meter()
        self.counter()
        self.settle()
        if o.counter is not None:
            st.lost_at = None
        if o.once is not None:
            st.once = o.once
        st.last_at = o.at
        return self.out

    # ---- flow and sessions ----
    def flow(self) -> None:
        st, o, cfg = self.st, self.o, self.cfg
        s = st.session
        if self.gap:
            st.awaiting = None  # what the counter shows now includes water nobody watched
            if s is not None and s.ended_at is None:
                self.lose(s)
                s = None
        if o.flow is None:
            if s is not None and s.ended_at is None and self.older(st.flow_at, cfg.lost_flow_seconds):
                self.lose(s)
            return
        known_before = st.flow_at is not None and not self.gap and (
            o.continuous or not self.older(st.flow_at, cfg.max_gap_seconds))
        if s is not None and s.ended_at is None and known_before:
            self.integrate(s)
        if o.flow > cfg.min_flow_gpm:
            if s is not None and s.ended_at is not None:
                if self.older(s.ended_at, cfg.merge_seconds):
                    self.finish(s)
                    s = None
                else:
                    s.ended_at, s.resumed = None, True  # a short pause: the same session goes on
            if s is None:
                since = o.at if known_before or st.last_at is None else (st.flow_at or st.last_at)
                s = st.session = Session(id=str(uuid.uuid4()), started_at=o.at, since=since,
                                         start_known=known_before, once_before=st.once)
            s.peak = max(s.peak, o.flow)
            self.out.append(Flowed(hour_of(o.at), 0.0, o.flow))
            self.out.append(SaveSession(s))
        elif s is not None and s.ended_at is None:
            s.ended_at = o.at
            self.out.append(SaveSession(s))
        st.flow, st.flow_at = o.flow, o.at

    def meter(self) -> None:
        """Follow the meter's session reading for the session that runs, or that just ended."""
        prev, now, s = self.st.once, self.o.once, self.st.session or self.st.awaiting
        if s is None or now is None or prev is None or self.gap or abs(now - prev) < EPS:
            return
        if s.ended_at is not None and self.o.at - s.ended_at > AWAIT_LIMIT:
            return
        if now < prev:  # it started over: at the start of this session, or after a short pause in it
            if s.meter_now is not None:
                s.meter_done = s.meter() or s.meter_done
            s.meter_from = 0.0
        elif s.meter_now is None:
            s.meter_from = prev
        s.meter_now = now
        self.out.append(SaveSession(s))

    def integrate(self, s: Session) -> None:
        """Home Assistant holds a value until the next one, so the flow until now was the previous reading."""
        rate = self.st.flow or 0.0
        if rate <= self.cfg.min_flow_gpm:
            return
        for hour, seconds in by_hour(self.st.flow_at, self.o.at):
            gal = rate * seconds / 60
            s.estimate += gal
            s.flow_seconds += seconds
            key = hour.isoformat()
            s.hours[key] = s.hours.get(key, 0.0) + gal
            self.out.append(Flowed(hour, seconds, rate))

    def lose(self, s: Session) -> None:
        """Contact was lost while water ran: the session ends at the last reading, marked as such."""
        s.ended_at, s.end_known = max(self.st.flow_at or s.started_at, s.started_at), False
        self.finish(s)

    def finish(self, s: Session) -> None:
        st, w = self.st, self.st.awaiting
        st.session = None
        never = s.estimate_counted is None and s.booked <= EPS
        if (never or (s.shared and not s.counted_after_end)) and s.uncounted() > EPS and not self.gap:
            if w is not None:  # still nothing counted for the one before either: they wait together
                s.shared, s.since, s.carried = True, w.since, s.carried + w.uncounted()
                for k, v in w.hours.items():
                    s.hours[k] = s.hours.get(k, 0.0) + v
            st.awaiting = s
        self.out.append(SaveSession(s))

    def settle(self) -> None:
        s = self.st.session
        if s is None or s.ended_at is None:
            return
        if self.older(s.ended_at, self.cfg.settle_seconds) or (
                s.counted_after_end and self.older(s.ended_at, self.cfg.merge_seconds)):
            self.finish(s)

    # ---- the counter ----
    def rebase(self, c: float) -> None:
        self.st.counter = c
        self.st.changed_at = self.st.confirmed_at = self.o.at
        self.st.drop_since = None

    def possible(self) -> float:
        """The most water that can have passed since the counter last moved."""
        return self.cfg.max_gpm * (self.o.at - (self.st.changed_at or self.o.at)).total_seconds() / 60

    def counter(self) -> None:
        st, o = self.st, self.o
        c = o.counter
        if c is None:
            return
        if st.counter is None:
            self.rebase(c)
            self.out.append(Note(o.at, "started", {"counter": round(c, 3)}))
            return
        rise = c - st.counter
        if abs(rise) < EPS:
            st.confirmed_at, st.drop_since = o.at, None
            return
        if rise < 0:
            return self.dropped(c)
        st.drop_since = None
        if st.before_reset is not None:
            if c >= st.before_reset - EPS and rise > self.possible() + 1:
                # The "reset" was a hiccup: the old count is back. Count only what is new since then.
                rise = max(0.0, c - st.before_reset - st.reset_counted)
                self.out.append(Note(o.at, "restored", {"from": round(st.counter, 3), "to": round(c, 3), "counted": round(rise, 3)}))
            st.before_reset, st.reset_counted = None, 0.0
        if rise > JUMP_SLACK + self.possible():
            self.out.append(Note(o.at, "jump_ignored", {"from": round(st.counter, 3), "to": round(c, 3)}))
        elif rise > EPS:
            self.book(rise, c)
        self.rebase(c)

    def dropped(self, c: float) -> None:
        """A lower count is a reset or a new battery, but a single low reading is often a reconnect hiccup: wait."""
        st, o = self.st, self.o
        if st.drop_since is None:
            st.drop_since = o.at
            return
        if not self.older(st.drop_since, self.cfg.reset_confirm_seconds):
            return
        # A counter that restarted from zero shows what passed since. Anything else is not evidence of use.
        counted = c if EPS < c <= st.counter / 2 and c <= self.possible() + 1 else 0.0
        self.out.append(Note(o.at, "reset", {"from": round(st.counter, 3), "to": round(c, 3), "counted": round(counted, 3)}))
        old = st.counter
        if counted:
            self.book(counted, c, reset=True)
        self.rebase(c)
        st.before_reset, st.reset_counted = old, counted

    def book(self, gallons: float, c: float, reset: bool = False) -> None:
        st, o = self.st, self.o
        s, w = st.session, st.awaiting
        kind, start, end, sid = "flow", st.confirmed_at or o.at, o.at, None
        hours: dict[datetime, float] | None = {hour_of(o.at): gallons}
        if self.gap or reset:
            kind, hours = "reset" if reset else "recovered", None
        elif s is not None or (w is not None and o.at - w.ended_at <= AWAIT_LIMIT):
            one = s or w
            weights = dict(one.hours)
            start, end, kind = one.since, one.ended_at or o.at, "session"
            if s is not None and w is not None:  # the previous session's water arrives together with this one's
                s.shared = True
                start = w.since
                for k, v in w.hours.items():
                    weights[k] = weights.get(k, 0.0) + v
            if not one.shared:
                sid = one.id
                one.booked += gallons
            one.counted_after_end = one.ended_at is not None
            one.estimate_counted, one.carried = one.estimate, 0.0
            total = sum(weights.values())
            hours = {datetime.fromisoformat(k): gallons * v / total for k, v in weights.items()} if total > 0 else {hour_of(end): gallons}
            if not one.start_known:
                hours = None  # it ran before we saw it: the flow readings do not say when
            self.out.append(SaveSession(one))
        st.awaiting = None
        if hours is None and hour_of(start) == hour_of(end):
            hours = {hour_of(end): gallons}
        self.out.append(Book(kind, start, end, gallons, hours, sid, st.counter, c))


def step(st: State, o: Obs, cfg: Config | None = None) -> list[Effect]:
    """Take one reading into account. Changes st; returns what to store."""
    return _Step(st, o, cfg or Config()).run()
