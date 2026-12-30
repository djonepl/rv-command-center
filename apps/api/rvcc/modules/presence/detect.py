"""Is a phone here? Pure rules over what the network already told RVCC.

What counts as being connected now ("current"):
  unifi     the phone is associated with an access point, in a current list of the UniFi controller
  router    the GL.iNet client list has it online: on the router's own Wi-Fi, or (weaker) behind its cable port, where the
            access points are. The weaker kind is ignored for a phone that uses the access points while UniFi itself reports
  neighbor  the router reached it within the last 150 seconds
  ha        a Home Assistant tracker that an admin chose for this phone says "home"
Recent traffic only moves "last seen". DHCP leases, stale neighbor entries and an unanswered ping say nothing at all.

Nothing is concluded from silence alone: a phone is Away only when it is gone for the whole grace period while the source
that would have seen it worked during all of that time. When no source works, it becomes Unknown instead.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

HOME, AWAY, UNKNOWN, UNSET = "home", "away", "unknown", "unset"
SOURCES = {"unifi": "Wi-Fi access points", "router": "Router", "neighbor": "Router", "ha": "Home Assistant", "traffic": "Network traffic"}


@dataclass(frozen=True)
class Sighting:
    source: str
    at: datetime
    current: bool = True
    link: str | None = None  # unifi or router, when it says how the phone is connected
    weak: bool = False  # the router's list, without knowing that the phone is on its own Wi-Fi


@dataclass
class Health:
    """Since when each source works (ok) or doesn't (bad)."""

    ok: dict[str, datetime] = field(default_factory=dict)
    bad: dict[str, datetime] = field(default_factory=dict)

    def update(self, working: dict[str, bool], now: datetime, gap: bool) -> None:
        """gap: nobody looked for a while (a restart), so nothing is known about the time in between."""
        if gap:
            self.ok, self.bad = {}, {}
        for name, works in working.items():
            good, other = (self.ok, self.bad) if works else (self.bad, self.ok)
            other.pop(name, None)
            good.setdefault(name, now)


@dataclass(frozen=True)
class Timing:
    grace: timedelta = timedelta(minutes=10)
    router_grace: timedelta = timedelta(minutes=20)
    confirm: timedelta = timedelta(seconds=30)


def watcher(link: str | None, h: Health, t: Timing) -> tuple[datetime, timedelta] | None:
    """Which source would notice this phone: (working since, grace), or None."""
    if "unifi" in h.ok and link != "router":
        return h.ok["unifi"], t.grace
    if "router" in h.ok:
        return h.ok["router"], max(t.grace, t.router_grace)
    return None


def usable(seen: Iterable[Sighting], link: str | None, h: Health) -> list[Sighting]:
    """Without what a router keeps repeating about a phone the access points no longer have."""
    better = link == "unifi" and "unifi" in h.ok
    return [x for x in seen if not (better and (x.weak or x.source == "traffic"))]


def step(d, seen: Iterable[Sighting], h: Health, t: Timing, now: datetime) -> str | None:
    """Move one phone on (d is changed in place). Returns "arrived" or "left" when that became certain."""
    seen = usable(seen, d.link, h)
    for x in sorted(seen, key=lambda x: x.at):
        if d.last_seen_at is None or x.at >= d.last_seen_at:
            d.last_seen_at, d.last_source = x.at, x.source
        if x.link and x.current:
            d.link = x.link
    if any(x.current and x.link == "unifi" for x in seen):
        d.link = "unifi"
    if any(x.current for x in seen):
        if d.state == HOME:
            return None
        d.seen_since = d.seen_since or now
        if now - d.seen_since < t.confirm:
            return None
        d.state = HOME
        if d.arrived_at is None or (d.departed_at is not None and d.departed_at >= d.arrived_at):
            first = d.arrived_at is None and d.departed_at is None
            d.arrived_at = d.seen_since
            return None if first else "arrived"
        return None
    if d.state != HOME:
        d.seen_since = None
    w = watcher(d.link, h, t)
    if w is not None and d.last_seen_at is not None:
        if d.state != AWAY and now - max(d.last_seen_at, w[0]) >= w[1]:
            was = d.departed_at is None or (d.arrived_at is not None and d.departed_at < d.arrived_at)
            d.state, d.seen_since = AWAY, None
            if was:
                d.departed_at = max(d.last_seen_at, d.arrived_at or d.last_seen_at)
                return "left"
        return None
    if d.state != UNKNOWN:
        blind = max([x for x in (d.last_seen_at, *h.bad.values()) if x is not None], default=now)
        if now - blind >= t.grace:
            d.state, d.seen_since = UNKNOWN, None
    return None


def person_state(devices: list) -> str | None:
    """None: no phone of this person counts."""
    states = [d.state for d in devices if d.counts]
    if not states:
        return None
    return HOME if HOME in states else AWAY if all(s == AWAY for s in states) else UNKNOWN


def household(people: list[tuple[str, str | None]]) -> str:
    """(mode, state) of everybody. Without anybody whose absence counts, nobody can be away: not set up."""
    states = [(m, s) for m, s in people if m != "off" and s is not None]
    must = [s for m, s in states if m == "enabled"]
    if not must:
        return UNSET
    if any(s == HOME for _, s in states):
        return HOME
    return AWAY if all(s == AWAY for s in must) else UNKNOWN
