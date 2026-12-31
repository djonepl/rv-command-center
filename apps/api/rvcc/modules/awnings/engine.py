"""Where an awning is, worked out from what its motor was seen doing. Pure rules: no database, no clock, no Home Assistant.

The motor's state says only "opening", "closing" or "stopped". There is no position sensor. So a position is always one of:
  visual     somebody looked and said so, and nothing has moved or gone unobserved since
  estimated  a known starting point plus measured travel times
  uncertain  the last estimate, after something that may have made it wrong
  unknown    nobody can say

Two rules hold everywhere:
- "Stopped" never means retracted.
- Travel time never proves that an awning is physically closed. The best a full retraction can give is "estimated 0%".

Durations use Home Assistant's own time stamps, not the moment RVCC happened to hear about a change, so a short push of the
switch counts for what it was.
"""

import statistics
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime, timedelta

VISUAL, ESTIMATED, UNCERTAIN, UNKNOWN = "visual", "estimated", "uncertain", "unknown"
RANK = {UNKNOWN: 0, UNCERTAIN: 1, ESTIMATED: 2, VISUAL: 3}
OPENING, CLOSING, STOPPED, UNAVAILABLE, UNVERIFIED = "opening", "closing", "stopped", "unavailable", "unverified"
MOVING = (OPENING, CLOSING)
OVERRUN = 25.0  # percent of travel past an end before the estimate is taken to have been wrong
EDGE = 2.0  # closer than this to an end counts as the end
AT_END = 0.5  # a running motor this close to an end by the estimate would be shown as being there
LONG = 5.0  # percent of travel past an end from which the travel time itself is in doubt
# How far off an estimate may be, in points of the full travel. Every push adds the time the motor takes to start and stop, and
# every distance adds what the travel time itself may be wrong by. Rules of thumb: accuracy.py checks them against what people see.
PUSH_SECONDS = 0.2
SHARE, SHARE_FEW = 0.03, 0.05  # of the distance. FEW: fewer than three measurements, or a time entered by hand
EYE = 5.0  # a partial position judged by looking
MAX_ERROR = 25.0  # an estimate that may be off by more is not one any more


@dataclass
class Config:
    extend_seconds: float | None = None  # full travel, from the calibration
    retract_seconds: float | None = None
    reliable: bool = True  # False: the calibration cycles disagreed
    grace_seconds: float = 5  # a shorter silence cannot hide a movement that matters
    max_moves: int = 12  # estimated movements in a row before the position needs a look
    extend_share: float = SHARE_FEW
    retract_share: float = SHARE_FEW
    slower: bool = False  # it has been taking longer than calibrated, so the estimate is ahead of the awning. See speed.py

    def full(self, direction: str) -> float | None:
        return self.extend_seconds if direction == OPENING else self.retract_seconds


@dataclass
class Obs:
    """One observation of the motor. changed_at: when the motor entered this state, by Home Assistant's clock."""

    at: datetime
    motor: str
    changed_at: datetime | None = None
    missed: bool = False  # something happened since the last observation that nobody saw


@dataclass
class State:
    motor: str = UNAVAILABLE
    motor_since: datetime | None = None
    seen_at: datetime | None = None  # last time the motor's state was really known
    position: float | None = None  # at rest, or where the running movement began
    confidence: str = UNKNOWN
    reason: str = "never_confirmed"  # why the confidence is what it is
    move_started: datetime | None = None
    move_start_known: bool = True
    move_quality: str = UNKNOWN  # the confidence the running movement began with
    moves: int = 0  # since somebody last looked
    error: float | None = None  # how far off the position may be, in points, before error_scale. None: from before 0.55.0
    error_scale: float = 1.0  # how much larger the errors turned out to be when somebody looked. See accuracy.scale
    gap_since: datetime | None = None  # the motor's state has been unknown since then
    confirmed_position: float | None = None
    confirmed_kind: str | None = None  # retracted, extended, custom
    confirmed_at: datetime | None = None
    confirmed_by: str | None = None
    intact: bool = False  # nothing moved and nothing was missed since the confirmation
    last_direction: str | None = None
    last_move_at: datetime | None = None
    last_retracted_at: datetime | None = None
    source: str | None = None  # the entity all this came from

    def dump(self) -> dict:
        return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in asdict(self).items()}

    @classmethod
    def load(cls, data: dict | None) -> "State":
        known = {f.name for f in fields(cls)}
        times = {"motor_since", "seen_at", "move_started", "gap_since", "confirmed_at", "last_move_at", "last_retracted_at"}
        return cls(**{k: datetime.fromisoformat(v) if k in times and isinstance(v, str) else v
                      for k, v in (data or {}).items() if k in known})


@dataclass
class Moved:
    """A finished movement."""

    direction: str
    started_at: datetime
    ended_at: datetime
    seconds: float | None  # None: its beginning or its end was not seen
    from_position: float | None
    to_position: float | None
    confidence: str
    start_known: bool = True
    end_known: bool = True


@dataclass
class Note:
    """Something for the history: confidence, interrupted, resumed."""

    at: datetime
    kind: str
    data: dict = field(default_factory=dict)


def _s(a: datetime, b: datetime) -> float:
    return max(0.0, (b - a).total_seconds())


def travelled(st: State, direction: str, seconds: float, cfg: Config) -> tuple[float | None, float]:
    """(position after moving for this long, percent of travel it ran past the end)"""
    full = cfg.full(direction)
    if full is None or st.position is None:
        return None, 0.0
    raw = st.position + (100 if direction == OPENING else -100) * seconds / full
    pos = min(100.0, max(0.0, raw))
    return pos, abs(raw - pos)


def growth(direction: str, distance: float, cfg: Config, over: float = 0.0) -> float:
    """What one movement over this distance (points) adds to the possible error. over: how far it ran past the end."""
    full = cfg.full(direction)
    share = cfg.extend_share if direction == OPENING else cfg.retract_share
    return (PUSH_SECONDS / full * 100 if full else 0.0) + max(share * distance, over if over >= LONG else 0.0)


def margin(st: State, at: datetime, cfg: Config) -> float | None:
    """How far off the position may be right now, in points either way. It says nothing about movements nobody saw."""
    pos = now_at(st, at, cfg)
    if pos is None:
        return None
    known = st.error if st.error is not None else st.moves * SHARE_FEW * 50  # an older state: about half a travel each
    if st.motor in MOVING and st.move_started is not None and st.position is not None:
        over = travelled(st, st.motor, _s(st.move_started, at), cfg)[1]
        known += growth(st.motor, abs(pos - st.position), cfg, over)
    return min(100.0, known * st.error_scale)


def now_at(st: State, at: datetime, cfg: Config) -> float | None:
    """The estimate for this moment, also while it moves."""
    if st.motor in MOVING and st.move_started is not None:
        return travelled(st, st.motor, _s(st.move_started, at), cfg)[0]
    return st.position


def _trust(st: State, confidence: str, reason: str, at: datetime, out: list) -> None:
    if confidence != st.confidence:
        out.append(Note(at, "confidence", {"from": st.confidence, "to": confidence, "reason": reason, "position": st.position}))
    st.confidence, st.reason = confidence, reason


def _begin(st: State, direction: str, at: datetime, known: bool) -> None:
    st.move_started, st.move_start_known, st.move_quality = at, known, st.confidence
    st.last_direction, st.last_move_at, st.intact = direction, at, False


def _end(st: State, at: datetime, cfg: Config, out: list, *, seen: bool) -> None:
    """The running movement is over. seen=False: contact was lost while it ran, so nobody knows how far it got."""
    direction, began, start = st.motor, st.move_started or at, st.position
    seconds = _s(began, at)
    whole = seen and st.move_start_known
    pos, over = travelled(st, direction, seconds, cfg) if whole else (None, 0.0)
    before = st.move_quality
    st.error = margin(replace(st, error_scale=1.0), at, cfg) if whole else None
    st.position, st.move_started, st.last_move_at = pos, None, at
    st.moves += 1
    if not seen:
        grade, why = UNKNOWN, "lost_while_moving"
    elif not st.move_start_known:
        grade, why = UNKNOWN, "start_not_seen"
    elif cfg.full(direction) is None:
        grade, why = UNKNOWN, "not_calibrated"
    elif pos is None or before == UNKNOWN:
        grade, why = UNKNOWN, "start_unknown"
    elif before == UNCERTAIN:
        grade, why = UNCERTAIN, st.reason
    elif over > OVERRUN:
        grade, why = UNCERTAIN, "ran_past_end"  # it moved much longer than there was room for: something was off
    elif not cfg.reliable:
        grade, why = UNCERTAIN, "calibration_varies"
    elif st.error is not None and st.error * st.error_scale > MAX_ERROR:
        grade, why = UNCERTAIN, "error_grown"
    elif st.moves >= cfg.max_moves:
        grade, why = UNCERTAIN, "many_moves"
    else:
        grade, why = ESTIMATED, "travel_time"
    if direction == CLOSING and pos is not None and pos <= EDGE:
        st.last_retracted_at = at
    _trust(st, grade, why, at, out)
    out.append(Moved(direction, began, at, round(seconds, 2) if whole else None, start, pos, grade, st.move_start_known, seen))


def _broken(st: State, at: datetime, why: str, out: list) -> None:
    """Something may have moved it while nobody was looking."""
    st.intact = False
    if st.confidence in (VISUAL, ESTIMATED):
        _trust(st, UNCERTAIN, why, at, out)


def silence(st: State, at: datetime, cfg: Config) -> float:
    """Seconds for which the motor's state has not been known."""
    since = st.gap_since or st.seen_at
    return _s(since, at) if since is not None and at > since else 0.0


def step(st: State, o: Obs, cfg: Config) -> list:
    """Take one observation into account. Returns the finished movements and notes, in order."""
    out: list = []
    changed = o.changed_at or o.at
    first = st.motor_since is None
    if o.motor in (UNAVAILABLE, UNVERIFIED):
        if st.motor in MOVING:
            _end(st, changed, cfg, out, seen=False)
        if st.gap_since is None:
            st.gap_since = st.seen_at if o.missed and st.seen_at else changed
            if not first and st.motor != o.motor:
                out.append(Note(changed, "interrupted", {"motor": o.motor}))
        if st.motor != o.motor or first:
            st.motor, st.motor_since = o.motor, changed
        if _s(st.gap_since, o.at) > cfg.grace_seconds:
            _broken(st, o.at, "contact_lost" if o.motor == UNAVAILABLE else "unverified_code", out)
        return out

    back = st.gap_since is not None
    if back:
        lasted = _s(st.gap_since, max(changed, st.gap_since) if o.motor != st.motor else o.at)
        if lasted > cfg.grace_seconds or o.missed:
            _broken(st, changed, "contact_lost", out)
        out.append(Note(changed, "resumed", {"seconds": round(lasted)}))
        st.gap_since = None
    elif o.missed and not first:
        if st.motor in MOVING:
            _end(st, st.seen_at or changed, cfg, out, seen=False)
            st.motor = STOPPED
        _broken(st, changed, "missed", out)
        if o.motor == STOPPED and st.confidence == UNCERTAIN and st.motor_since != changed:
            st.last_move_at = changed  # a change of state nobody caught: it probably moved for a moment
    if o.motor != st.motor or first or (o.motor in MOVING and st.move_started is None):
        if st.motor in MOVING:
            _end(st, changed, cfg, out, seen=True)
        if o.motor in MOVING:
            # Found already moving, or after a silence: how long it had been running is not known.
            _begin(st, o.motor, changed, known=not first and not o.missed and not (back and lasted > cfg.grace_seconds))
        st.motor, st.motor_since = o.motor, changed
    elif o.missed:
        st.motor_since = changed
    st.seen_at = max(o.at, st.seen_at) if st.seen_at else o.at
    return out


def confirm(st: State, at: datetime, kind: str, position: float | None, by: str | None) -> list:
    """Somebody looked. kind: retracted, extended, custom or unknown. Not while it moves."""
    out: list = []
    st.move_started = None
    if st.motor in MOVING:  # the last thing heard before contact was lost. Somebody is looking at it now
        st.motor, st.motor_since = STOPPED, at
    if kind == "unknown":
        st.position, st.intact, st.error = None, False, None
        st.confirmed_position = st.confirmed_kind = st.confirmed_at = st.confirmed_by = None
        _trust(st, UNKNOWN, "marked_unknown", at, out)
        return out
    st.position = {"retracted": 0.0, "extended": 100.0}.get(kind, position)
    st.confirmed_position, st.confirmed_kind, st.confirmed_at, st.confirmed_by = st.position, kind, at, by
    st.moves, st.intact, st.error = 0, True, 0.0 if kind in ("retracted", "extended") else EYE
    if st.gap_since is not None:
        st.gap_since = at  # what happened before does not matter any more, what happens from now on is still not seen
    st.seen_at = max(st.seen_at, at) if st.seen_at else at
    _trust(st, VISUAL, "confirmed", at, out)
    return out


@dataclass
class View:
    """What may be said about an awning right now."""

    motor: str
    position: float | None
    confidence: str
    reason: str
    status: str  # confirmed_retracted, estimated_retracted, partial, extended, moving, unknown
    exposure: str  # safe, probably_in, out, unsure
    contact: bool
    error: float | None = None  # points either way. None where there is no position
    past_end: bool = False  # still running although the estimate has reached the end: the estimate is wrong, or it is held there
    doubtful: bool = False  # the estimate says retracted, but the awning has been slower than its calibration


def view(st: State, at: datetime, cfg: Config, *, contact: bool) -> View:
    """contact: the motor's state is known right now (Home Assistant, the gateway and the sensor all answer)."""
    motor = st.motor if contact else UNAVAILABLE
    pos, conf, why = now_at(st, at, cfg), st.confidence, st.reason
    moving = motor in MOVING
    if moving:
        if not st.move_start_known or cfg.full(motor) is None or st.position is None:
            pos, conf, why = None, UNKNOWN, "not_calibrated" if cfg.full(motor) is None else "start_unknown"
        else:
            conf = min((ESTIMATED, st.move_quality), key=RANK.get)
    elif not contact and st.motor in MOVING:
        pos, conf, why = None, UNKNOWN, "lost_while_moving"
    elif not contact and silence(st, at, cfg) > cfg.grace_seconds and RANK[conf] > RANK[UNCERTAIN]:
        conf, why = UNCERTAIN, "contact_lost"
    if conf == UNKNOWN:
        pos = None
    if moving:
        status = "moving"
    elif pos is None or conf in (UNKNOWN, UNCERTAIN):
        status = "unknown"
    elif pos <= EDGE:
        # Confirmed means: a person said "fully retracted" and nothing has happened since. Never an elapsed time.
        status = "confirmed_retracted" if conf == VISUAL and st.confirmed_kind == "retracted" and st.intact else "estimated_retracted"
    else:
        status = "extended" if pos >= 100 - EDGE else "partial"
    exposure = ("out" if moving or status in ("extended", "partial") else "safe" if status == "confirmed_retracted"
                else "probably_in" if status == "estimated_retracted"
                else "out" if conf == UNCERTAIN and pos is not None and pos > 10 else "unsure")
    past = moving and pos is not None and (pos <= AT_END if motor == CLOSING else pos >= 100 - AT_END)
    doubtful = status == "estimated_retracted" and cfg.slower
    if doubtful:
        exposure = "unsure"
    error = margin(st, at, cfg) if pos is not None and conf != UNCERTAIN else None
    return View(motor, None if pos is None else round(pos, 1), conf, why, status, exposure, contact, None if error is None else round(error, 1), past, doubtful)


# ---- calibration ---------------------------------------------------------------------------------------------------
SPREAD_OK, SPREAD_BAD = 0.05, 0.12  # difference between the slowest and the fastest cycle, as a share of the middle one


@dataclass
class Measured:
    seconds: float
    samples: int
    spread: float  # share of the median
    quality: str  # low (one cycle), medium, high, inconsistent


def summarize(seconds: list[float]) -> Measured | None:
    """The travel time from several supervised runs in one direction."""
    if not seconds:
        return None
    mid = statistics.median(seconds)
    spread = (max(seconds) - min(seconds)) / mid if mid else 0.0
    n = len(seconds)
    quality = "inconsistent" if spread > SPREAD_BAD else "low" if n == 1 else "high" if n >= 3 and spread <= SPREAD_OK else "medium"
    return Measured(round(mid, 2), n, round(spread, 3), quality)


OUTLIER = 0.10  # a run closer than this to the middle one is never an outlier
OUTLIER_MADS = 3.5 * 1.4826  # the usual limit for the modified z-score, times what turns a MAD into a standard deviation


@dataclass
class Sample:
    """One measured travel. choice: what a person decided about it (auto, use, exclude)."""

    id: str
    seconds: float
    parts: int = 1
    choice: str = "auto"
    old: bool = False  # from before the calibration that took the place of the earlier ones
    first: bool = False  # the first run in this direction after a long rest. See speed.rests

    @property
    def continuous(self) -> bool:
        return self.parts <= 1


@dataclass
class Combined:
    """One direction's travel time out of all its measurements. It is only used to estimate a position: it says nothing about
    where the awning physically is, and nothing stops a motor because of it."""

    seconds: float | None = None
    samples: int = 0
    spread: float = 0.0
    quality: str = "none"  # how far to trust the travel time: none, low, medium, high, inconsistent
    consistency: str = "unknown"  # how alike the runs are: unknown (fewer than two), good, fair, poor
    method: str | None = None  # single, average (two runs), median (three and more)
    used: list[str] = field(default_factory=list)
    flags: dict[str, list[str]] = field(default_factory=dict)  # by sample: excluded, superseded, interrupted, after_rest, outlier, disagree
    first: float | None = None  # how much longer the first run after a rest takes than the repeated ones, as a share


def consistency(samples: int, spread: float) -> str:
    return "unknown" if samples < 2 else "good" if spread <= SPREAD_OK else "fair" if spread <= SPREAD_BAD else "poor"


REPEATED = 2  # repeated runs it takes before a first run after a rest can be told apart from them


def apart(runs: list[Sample]) -> tuple[set[str], float | None]:
    """First runs after a rest that differ from the repeated ones, and by how much the first runs differ in the middle. Mixed
    together they look like bad measurements, although each kind may be alike."""
    again, first = [s.seconds for s in runs if not s.first], [s for s in runs if s.first]
    if len(again) < REPEATED or not first:
        return set(), None
    mid = statistics.median(again)
    return ({s.id for s in first if s.choice != "use" and abs(s.seconds / mid - 1) > SPREAD_OK},
            round(statistics.median(s.seconds for s in first) / mid - 1, 3))


def combine(samples: list[Sample]) -> Combined:
    """The representative travel time. Runs without a pause count first, interrupted ones only when there are no others. A run far
    from the rest is flagged and left out unless a person chose to use it. With two runs that disagree nobody can say which one is
    wrong, so both stay and are flagged. A first run after a rest that differs from the repeated ones is kept apart."""
    out = Combined(flags={s.id: [] for s in samples})
    left = [s for s in samples if s.choice != "exclude" and (not s.old or s.choice == "use")]
    whole = [s for s in left if s.continuous]
    aside, out.first = apart(whole)
    base = [s for s in whole if s.id not in aside] or left
    for s in samples:
        if s.choice == "exclude":
            out.flags[s.id].append("excluded")
        elif s.old:
            out.flags[s.id].append("superseded")
        if not s.continuous:
            out.flags[s.id].append("interrupted")
        if s.id in aside:
            out.flags[s.id].append("after_rest")
    if not left:
        return out
    mid = statistics.median(s.seconds for s in base)
    limit = max(OUTLIER * mid, OUTLIER_MADS * statistics.median(abs(s.seconds - mid) for s in base))
    odd = {s.id for s in samples if s.id not in aside and (not s.old or s in left) and abs(s.seconds - mid) > limit and (s not in base or len(base) >= 3)}
    if len(base) == 2 and abs(base[0].seconds - base[1].seconds) > SPREAD_BAD * mid:
        for s in base:
            out.flags[s.id].append("disagree")
    for i in odd:
        out.flags[i].append("outlier")
    used = [s for s in left if s.choice == "use" or (s in base and s.id not in odd)]
    m = summarize([s.seconds for s in used])
    if m is None:
        return out
    out.seconds, out.samples, out.spread, out.quality, out.used = m.seconds, m.samples, m.spread, m.quality, [s.id for s in used]
    out.method = "single" if m.samples == 1 else "average" if m.samples == 2 else "median"
    out.consistency = consistency(m.samples, m.spread)
    if out.quality != "inconsistent":
        dropped = sum(1 for s in base if s.id in odd and s not in used)
        if not any(s.continuous for s in used):
            out.quality = "low"  # pauses only: starting and stopping takes time of its own
        elif out.quality == "high" and (not all(s.continuous for s in used) or dropped * 4 >= len(base)):
            out.quality = "medium"
    return out


WIZARD_LIFE = timedelta(hours=2)
MIN_TRAVEL = 3.0  # seconds. A full extension or retraction cannot be shorter


@dataclass
class Wizard:
    """A supervised calibration. RVCC only watches: the person moves the awning with the factory switch."""

    id: str
    by: str
    started_at: datetime
    touched_at: datetime
    step: str = "confirm_retracted"  # confirm_retracted, extend, retract, review
    seconds: float = 0.0  # measured so far in this step
    parts: int = 0  # how many pushes of the switch it took
    running_since: datetime | None = None
    problem: str | None = None  # wrong_direction, interrupted, not_seen
    extend: list[float] = field(default_factory=list)
    retract: list[float] = field(default_factory=list)

    def dump(self) -> dict:
        return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in asdict(self).items()}

    @classmethod
    def load(cls, d: dict | None) -> "Wizard | None":
        if not d:
            return None
        return cls(**{k: datetime.fromisoformat(v) if k in ("started_at", "touched_at", "running_since") and v else v for k, v in d.items()})

    @property
    def wanted(self) -> str | None:
        return {"extend": OPENING, "retract": CLOSING}.get(self.step)

    def expired(self, now: datetime) -> bool:
        return now - self.touched_at > WIZARD_LIFE

    def reset(self, step: str, now: datetime) -> None:
        self.step, self.seconds, self.parts, self.running_since, self.problem, self.touched_at = step, 0.0, 0, None, None, now

    def follow(self, st: State, effects: list, now: datetime) -> None:
        """What the motor did while the wizard waits for it."""
        if self.wanted is None:
            return
        for e in effects:
            if isinstance(e, Moved):
                self.running_since = None
                if e.direction != self.wanted:
                    self.problem = "wrong_direction"
                elif e.seconds is None:
                    self.problem = "interrupted"
                else:
                    self.seconds, self.parts = round(self.seconds + e.seconds, 2), self.parts + 1
                self.touched_at = max(self.touched_at, e.ended_at)
            elif isinstance(e, Note) and e.kind == "interrupted":
                self.problem = "interrupted"
        if st.motor in MOVING and st.move_started is not None:
            self.running_since = st.move_started
            if st.motor != self.wanted:
                self.problem = "wrong_direction"
        else:
            self.running_since = None
