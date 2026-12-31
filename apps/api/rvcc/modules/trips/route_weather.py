"""The weather along the drive to the next stay, on the travel day.

  1. target()   which stay is next, and is today the day?
  2. build()    the road there from where the RV is now (adapters/routing.py), and the forecast for places along it at the
                hour the RV is expected to pass them, plus the official US alerts at those places.
  3. describe() puts what stands out into words. Nothing here ever calls a drive or a wind speed safe.

The report is kept in the telemetry store, so it is still there without internet, with its age. The job (step) renews it on
the travel day, before leaving and on the road. For a trip in the coming days a report is only made when somebody asks.
"""

import asyncio
import logging
import math
from bisect import bisect_left
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError, geocode, routing
from rvcc.adapters import weather as wx
from rvcc.modules import announcements as ann
from rvcc.modules import notifications as nt
from rvcc.modules.control_center import telemetry
from rvcc.modules.reservations import timing
from rvcc.modules.reservations.models import Stay

from .models import TripStop
from .names import KM_PER_MILE, km

log = logging.getLogger("rvcc.trips")

REPORT, PLAN, LOCATION = "trips.route_weather", "trips.route_plan", "location.fix"
AT_STAY_KM = 2.0
SPACING_KM = 40.0  # one forecast for about every 25 miles
MOST_POINTS = 24
MOST_LINE = 500  # points kept for the map
PREVIEW_DAYS = 7
SAME_START_KM = 1.5  # while parked, the road doesn't need to be asked for again
ROUTE_LIFE = timedelta(hours=12)
RETRY = timedelta(minutes=5)
OLD = timedelta(hours=2)
NAME_PAUSE = 1.1  # the public place lookup allows one request a second
NAME_TRIES = 2

_lock = asyncio.Lock()
_last: dict[str, Any] = {}  # the last failed try: {"at", "error", "stay_id"}


@dataclass(frozen=True)
class Target:
    stay: Stay
    travel_day: bool
    on: date  # the day of the drive
    here: Stay | None
    position: tuple[float, float] | None
    on_road: bool


@dataclass(frozen=True)
class Drive:
    """What a report is made for. Plain values, so that no database row is needed while waiting for the internet."""

    stay_id: str
    name: str
    end: tuple[float, float]
    start: tuple[float, float]
    on: date
    travel_day: bool
    on_road: bool
    leave: datetime
    basis: str  # chosen, check_out, assumed, now, on_road
    tz: str


# ---- which trip -------------------------------------------------------------------------------------------------------
async def _position(session: AsyncSession) -> tuple[tuple[float, float] | None, bool]:
    row = (await telemetry.latest(session, [LOCATION])).get(LOCATION)
    v = row.value if row is not None and row.source != telemetry.SIMULATED and isinstance(row.value, dict) else None
    if not v or v.get("latitude") is None or v.get("longitude") is None:
        return None, False
    return (v["latitude"], v["longitude"]), bool(v.get("moving")) and telemetry.status_of(row) == "live"


async def target(session: AsyncSession, registry, now: datetime) -> Target | None:
    """The next stay the RV isn't at yet."""
    if not registry.is_enabled("reservations"):
        return None
    pos, moving = await _position(session)
    stays = list((await session.execute(select(Stay).where(
        Stay.cancelled_at.is_(None), Stay.departure_date >= now.date() - timedelta(days=1)).order_by(Stay.arrival_date, Stay.departure_date))).scalars())
    stops = list((await session.execute(select(TripStop).where(TripStop.source != "demo").order_by(TripStop.arrived_at))).scalars())
    parked = next((p for p in reversed(stops) if p.departed_at is None), None)
    visited = {p.stay_id for p in stops if p.stay_id}
    phase = {s.id: timing.timing(s.arrival_date, s.departure_date, s.timezone, s.check_in_time, s.check_out_time, now).phase for s in stays}

    def at(s: Stay) -> bool:
        if parked is not None and parked.stay_id == s.id:
            return True
        return pos is not None and s.latitude is not None and km(*pos, s.latitude, s.longitude) <= AT_STAY_KM

    # A late start keeps the RV at a stay past its check-out time, so stays that ended today or yesterday count as well.
    here = next((s for s in reversed(stays) if phase[s.id] != "upcoming" and at(s)), None)
    for s in stays:
        today = timing.local_today(s.timezone, now)
        if s is here or phase[s.id] == "past" or s.departure_date <= today:
            continue
        if here is not None and s.arrival_date <= here.arrival_date or s.id in visited and phase[s.id] == "current":
            continue
        away = (s.arrival_date - today).days
        on_road = here is None and (moving or bool(stops) and parked is None)
        leaving = here is not None and here.departure_date <= today and away <= 2
        travel = away <= 0 or leaving or on_road and away <= 1
        day = today if travel else here.departure_date if here is not None and 0 <= (s.arrival_date - here.departure_date).days <= 2 else s.arrival_date
        return Target(s, travel, day, here, pos, on_road and travel)
    return None


async def _plan(session: AsyncSession, t: Target) -> dict:
    row = (await telemetry.latest(session, [PLAN])).get(PLAN)
    v = row.value if row is not None and isinstance(row.value, dict) else {}
    same = v.get("stay_id") == str(t.stay.id) and (v.get("on") == t.on.isoformat() or t.on_road)  # a drive can go past midnight
    return (dict(v) if same else {"stay_id": str(t.stay.id)}) | {"on": t.on.isoformat()}


async def _drive(session: AsyncSession, registry, s, t: Target, plan: dict, now: datetime) -> Drive:
    tz = await ann.local_tz(session, registry)
    chosen = _time(plan.get("leave"))
    if t.on_road:
        leave, basis = now, "on_road"
    elif chosen:
        leave, basis = chosen, "chosen"
    elif t.here is not None and t.here.departure_date <= t.on:
        cout = timing.timing(t.here.arrival_date, t.here.departure_date, t.here.timezone, t.here.check_in_time, t.here.check_out_time, now).check_out_at
        leave, basis = cout.astimezone(UTC), "check_out"
    else:
        leave, basis = datetime.combine(t.on, time.fromisoformat(s.route_leave_time), tz).astimezone(UTC), "assumed"
    if leave < now and basis != "on_road":
        leave, basis = now, "now"
    return Drive(str(t.stay.id), t.stay.name, (t.stay.latitude, t.stay.longitude), t.position, t.on, t.travel_day, t.on_road, leave, basis, tz.key)


# ---- the road ------------------------------------------------------------------------------------------------------------
async def vehicle(session: AsyncSession, registry) -> dict[str, float]:
    """The hitched rig's size for the route server (metres, tonnes), only what is entered under Equipment. For anything
    left out the server assumes a full-size semi truck, which errs on the careful side."""
    if not registry.is_enabled("rv_info"):
        return {}
    from rvcc.modules.rv_info import service

    b = await service.load(session, registry)
    inches = {"height": max((x for x in (b.rig.height_in, b.rv.height_in, b.truck.height_in) if x), default=None),
              "width": max((x for x in (b.rv.width_in, b.truck.width_in) if x), default=None), "length": b.rig.length_in}
    out = {k: round(v * 0.0254, 2) for k, v in inches.items() if v}
    if b.rv.gvwr_lb and b.truck.gvwr_lb:
        out["weight"] = round((b.rv.gvwr_lb + b.truck.gvwr_lb) * 0.00045359237, 2)
    return out


def _km(a, b) -> float:
    return km(a[0], a[1], b[0], b[1])


def _bearing(a, b) -> float:
    la1, la2, d = math.radians(a[0]), math.radians(b[0]), math.radians(b[1] - a[1])
    return math.degrees(math.atan2(math.sin(d) * math.cos(la2), math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(d))) % 360


def sample(r: routing.Route) -> list[dict]:
    """Places along the road, start and end included. They are counted back from the destination, so that they stay the
    same places when the route is asked for again on the way."""
    along = [0.0]
    for a, b in zip(r.line, r.line[1:]):
        along.append(along[-1] + _km(a, b))
    whole = along[-1]
    gap = max(SPACING_KM, math.ceil(whole / (MOST_POINTS - 1) / 10) * 10)
    marks = [0.0] + sorted(whole - i * gap for i in range(int(whole / gap) + 1) if whole - i * gap > gap / 4) if whole > gap / 4 else [0.0, whole]
    out = []
    for m in marks:
        i = min(max(1, bisect_left(along, m)), len(along) - 1)
        seg = along[i] - along[i - 1]
        f = min(1.0, max(0.0, (m - along[i - 1]) / seg)) if seg else 0.0
        a, b = r.line[i - 1], r.line[i]
        ahead, behind = min(len(along) - 1, bisect_left(along, m + 2)), max(0, bisect_left(along, m - 2) - 1)
        out.append({"latitude": round(a[0] + (b[0] - a[0]) * f, 5), "longitude": round(a[1] + (b[1] - a[1]) * f, 5),
                    "km": round(m * r.distance_km / whole, 1) if whole else 0.0, "seconds": round(r.seconds[i - 1] + (r.seconds[i] - r.seconds[i - 1]) * f),
                    "heading": round(_bearing(r.line[behind], r.line[ahead])) % 360, "name": None, "tries": 0})
    return out


def _thin(line: list) -> list[list[float]]:
    step = max(1, math.ceil(len(line) / MOST_LINE))
    pts = line[::step]
    return [[round(a, 5), round(b, 5)] for a, b in (pts if pts[-1] == line[-1] else [*pts, line[-1]])]


async def _road(d: Drive, size: dict, s, prev: dict | None, now: datetime) -> dict:
    if (prev and prev["stay_id"] == d.stay_id and _km(prev["start"], d.start) <= SAME_START_KM and list(d.end) == list(prev["end"])
            and prev["size"] == size and prev["top_mph"] == s.route_top_speed_mph and now - _time(prev["route_at"]) < ROUTE_LIFE):
        return {k: prev[k] for k in ("start", "end", "size", "top_mph", "route_at", "for_rv", "distance_km", "seconds", "line")} | {
            "points": [{k: p[k] for k in ("latitude", "longitude", "km", "seconds", "heading", "name", "tries")} for p in prev["points"]]}
    top = s.route_top_speed_mph * KM_PER_MILE
    for_rv = True
    try:
        r = await routing.route(d.start, d.end, _km, base_url=s.route_server, vehicle=size, top_speed_kph=top)
    except routing.NoRoute:  # a campground road closed to trucks, for example. Said on the report
        r, for_rv = await routing.route(d.start, d.end, _km, base_url=s.route_server, top_speed_kph=top), False
    points = sample(r)
    known = [p for p in (prev or {}).get("points", []) if p.get("name")]
    for p in points:
        p["name"] = next((q["name"] for q in known if _km((p["latitude"], p["longitude"]), (q["latitude"], q["longitude"])) < 8), None)
    points[-1]["name"] = d.name
    return {"start": list(d.start), "end": list(d.end), "size": size, "top_mph": s.route_top_speed_mph, "route_at": now.isoformat(), "for_rv": for_rv,
            "distance_km": round(r.distance_km, 1), "seconds": round(r.duration), "line": _thin(r.line), "points": points}


# ---- the weather on it -----------------------------------------------------------------------------------------------------
def _with_breaks(seconds: float, s) -> float:
    """Driving time plus the breaks taken by then: one after every two hours."""
    return seconds + int(max(0.0, seconds - 1) // 7200) * s.route_break_minutes * 60


async def _alerts(points: list[dict]) -> tuple[list[dict], int]:
    """Active US alerts that apply where and while the RV passes. Also how many places couldn't be checked."""
    gate = asyncio.Semaphore(4)

    async def one(p: dict):
        async with gate:
            try:
                return await wx.alerts(p["latitude"], p["longitude"])
            except AdapterError:
                return None

    answers = await asyncio.gather(*(one(p) for p in points))
    found: dict[str, dict] = {}
    for i, (p, got) in enumerate(zip(points, answers)):
        at = _time(p["at"])
        for a in got or []:
            starts, ends = _time(a.get("starts")), _time(a.get("expires"))
            if starts and starts > at + timedelta(hours=1) or ends and ends < at - timedelta(hours=1):
                continue
            x = found.setdefault(a.get("id") or a["event"], {**a, "places": []})
            x["places"].append(i)
    order = {"critical": 0, "warning": 1}
    return sorted(found.values(), key=lambda a: (order.get(a["severity"], 2), a["places"][0])), sum(x is None for x in answers)


async def build(d: Drive, size: dict, s, w: dict, prev: dict | None, now: datetime) -> dict:
    """Asks the internet services. Raises AdapterError; the previous report then stays."""
    road = await _road(d, size, s, prev, now)
    points = road["points"]
    for p in points:
        p["at"] = (d.leave + timedelta(seconds=_with_breaks(p["seconds"], s))).isoformat()
    arrive = _time(points[-1]["at"])
    # +2: the forecast days are counted in each place's own time zone.
    data = await wx.along([(p["latitude"], p["longitude"]) for p in points], base_url=w.get("open_meteo_url") or wx.OPEN_METEO_URL,
                          days=(arrive.date() - now.date()).days + 2)
    for p, x in zip(points, data):
        # Gusts and rain are given for the hour that ends at the time stamp.
        p["timezone"], p["weather"] = x["timezone"] or d.tz, x["hours"].get(math.ceil(_time(p["at"]).timestamp() / 3600) * 3600)
    checked = bool(w.get("us_alerts", True))
    alerts, missed = await _alerts(points) if checked else ([], 0)
    return road | {"stay_id": d.stay_id, "name": d.name, "on": d.on.isoformat(), "travel_day": d.travel_day, "on_road": d.on_road,
                   "leave": d.leave.isoformat(), "basis": d.basis, "arrive": arrive.isoformat(), "tz": d.tz, "built_at": now.isoformat(),
                   "alerts": alerts, "alerts_checked": checked, "alerts_missed": missed}


async def _name_places(report: dict, url: str) -> bool:
    """Town names for the places on the way, one lookup a second."""
    todo = [p for p in report["points"] if not p["name"] and p["tries"] < NAME_TRIES]
    for n, p in enumerate(todo):
        if n:
            await asyncio.sleep(NAME_PAUSE)
        p["tries"] += 1
        try:
            p["name"] = (await geocode.reverse(p["latitude"], p["longitude"], base_url=url))["label"]
        except AdapterError as exc:
            log.info("no place name on the route: %s", exc)
    return bool(todo)


# ---- what stands out --------------------------------------------------------------------------------------------------------
LOW_VISIBILITY_M = 800  # half a mile
HEAVY_RAIN_MM = 7.6  # an hour, 0.3 in
WET_MM, SNOW_CM = 0.1, 0.1
RANK = {"alert": 0, "ice": 1, "wind": 2, "storm": 3, "snow": 4, "fog": 5, "rain": 6}


def _hazards_at(p: dict, s) -> dict[str, tuple[int, float]]:
    """kind -> (1 take care or 2 serious, how much)"""
    w, out = p.get("weather"), {}
    if not w:
        return out
    gust = max(w["gust_kph"] or 0, w["wind_kph"] or 0) / KM_PER_MILE
    if gust >= s.route_gust_mph:
        out["wind"] = (2 if gust >= s.route_high_gust_mph else 1, gust)
    if w["thunder"]:
        out["storm"] = (2, 0)
    snow, rain, temp = w["snow_cm"] or 0, w["rain_mm"] or 0, w["temperature_c"]
    if snow >= SNOW_CM or w["code"] in (71, 73, 75, 77, 85, 86):
        out["snow"] = (2 if snow >= 1 or w["code"] in (75, 86) else 1, snow)
    elif w["code"] in (48, 56, 57, 66, 67) or temp is not None and temp <= 0.5 and rain >= WET_MM:
        out["ice"] = (2, 0)
    if rain >= HEAVY_RAIN_MM or w["code"] in (65, 82):
        out["rain"] = (1, rain)
    if w["visibility_m"] is not None and w["visibility_m"] <= LOW_VISIBILITY_M or w["code"] in (45, 48):
        out["fog"] = (1, w["visibility_m"] or 0)
    return out


def wind_side(p: dict) -> str | None:
    """Where the wind comes from, seen from the driver's seat."""
    d = (p.get("weather") or {}).get("wind_from")
    if d is None:
        return None
    x = math.radians(d - p["heading"])
    return "side" if abs(math.sin(x)) >= 0.6 else "front" if math.cos(x) > 0 else "behind"


def rough(at: datetime) -> datetime:
    """To the nearest five minutes: nobody knows it better than that."""
    return datetime.fromtimestamp(round(at.timestamp() / 300) * 300, UTC)


def clock(at: datetime, tz: str | None, day: date | None = None) -> str:
    t = at.astimezone(ZoneInfo(tz or "UTC"))
    text = f"{(t.hour - 1) % 12 + 1}:{t:%M} {'AM' if t.hour < 12 else 'PM'}"
    return f"{text} on {t:%A}" if day is not None and t.date() != day else text


def place(p: dict, imperial: bool) -> str:
    if p["name"]:
        return p["name"]
    return f"mile {round(p['km'] / KM_PER_MILE)}" if imperial else f"kilometer {round(p['km'])}"


def _where(points: list[dict], first: int, last: int, day: date, imperial: bool) -> str:
    a, b = points[first], points[last]
    ta, tb = clock(rough(_time(a["at"])), a["timezone"], day), clock(rough(_time(b["at"])), b["timezone"], day)
    if " on " in ta and ta.split(" on ")[1] == tb.partition(" on ")[2]:
        ta = ta.split(" on ")[0]  # the day once is enough
    if first == last or place(a, imperial) == place(b, imperial):
        return f"near {place(a, imperial)}, around {ta}"
    return f"between {place(a, imperial)} and {place(b, imperial)}, about {ta} to {tb}"


def _words(kind: str, level: int, points: list[dict], peak: float, imperial: bool) -> str:
    if kind == "wind":
        sides = [wind_side(p) for p in points]
        side = {"side": ", from the side", "front": ", head-on", "behind": ", from behind"}.get(max(set(sides), key=sides.count) or "", "")
        if "side" in sides:
            side = ", from the side" if set(sides) == {"side"} else ", partly from the side"
        return f"Gusts up to {f'{round(peak)} mph' if imperial else f'{round(peak * KM_PER_MILE)} km/h'}{side}"
    return {"storm": "Thunderstorms", "ice": "Freezing rain or ice possible", "snow": "Heavy snow" if level > 1 else "Snow", "rain": "Heavy rain",
            "fog": "Fog or poor visibility"}[kind]


def hazards(report: dict, s, imperial: bool) -> list[dict]:
    points, day, out = report["points"], date.fromisoformat(report["on"]), []
    seen = [_hazards_at(p, s) for p in points]
    for kind in RANK:
        runs, run = [], []
        for i, x in enumerate(seen):
            if kind in x:
                run.append(i)
            elif run:
                runs, run = [*runs, run], []
        for r in [*runs, run] if run else runs:
            level, peak = max(seen[i][kind][0] for i in r), max(seen[i][kind][1] for i in r)
            words = _words(kind, level, [points[i] for i in r], peak, imperial)
            out.append({"kind": kind, "level": level, "places": r, "text": f"{words} {_where(points, r[0], r[-1], day, imperial)}."})
    for a in report["alerts"]:
        level = {"critical": 2, "warning": 1}.get(a["severity"], 0)
        out.append({"kind": "alert", "level": level, "places": a["places"], "headline": a["headline"], "instruction": a.get("instruction"),
                    "text": f"{a['event']} {_where(points, a['places'][0], a['places'][-1], day, imperial)}."})
    return sorted(out, key=lambda h: (-h["level"], RANK[h["kind"]], h["places"][0]))


def _long(seconds: float) -> str:
    m = max(1, round(seconds / 300) * 5) if seconds >= 300 else max(1, round(seconds / 60))
    h, m = divmod(m, 60)
    return " ".join(x for x in (f"{h} hour{'' if h == 1 else 's'}" if h else "", f"{m} minutes" if m else "") if x)


def describe(report: dict, s, imperial: bool, now: datetime) -> dict:
    """The report as the app shows it."""
    found = hazards(report, s, imperial)
    leave, arrive, points = _time(report["leave"]), _time(report["arrive"]), report["points"]
    unknown = sum(1 for p in points if not p["weather"])
    whole = (arrive - leave).total_seconds()
    dist = f"{round(report['distance_km'] / KM_PER_MILE)} miles" if imperial else f"{round(report['distance_km'])} kilometers"
    day, end_tz = date.fromisoformat(report["on"]), points[-1]["timezone"]
    start = ("Arriving" if report["on_road"] else "Leaving now, arriving" if report["basis"] == "now"
             else f"Leaving at {clock(leave, points[0]['timezone'], day)}, arriving")
    summary = (f"{dist} to {report['name']}, about {_long(whole)}{' with breaks' if whole > report['seconds'] + 60 else ''}. "
               f"{start}"
               f" around {clock(rough(arrive), end_tz, day)}.")
    gaps = []
    if unknown:
        gaps.append(f"There is no forecast for {unknown} of {len(points)} places on the way.")
    if report["alerts_missed"]:
        gaps.append("The official weather alerts could not be checked for the whole route.")
    names = {i: [h["kind"] for h in found if i in h["places"] and h["level"]] for i in range(len(points))}
    return {
        **{k: report[k] for k in ("stay_id", "name", "on", "travel_day", "on_road", "leave", "basis", "arrive", "tz", "built_at", "for_rv",
                                  "distance_km", "alerts_checked")},
        "drive_seconds": report["seconds"], "height_in": round(report["size"]["height"] / 0.0254) if report["size"].get("height") else None,
        "old": now - _time(report["built_at"]) > OLD, "summary": summary, "level": max((h["level"] for h in found), default=0),
        "hazards": found, "gaps": gaps,
        "points": [{**{k: p[k] for k in ("latitude", "longitude", "km", "at", "timezone")}, "name": place(p, imperial), "wind_side": wind_side(p),
                    "flags": names[i], "weather": None if not p["weather"] else {k: v for k, v in p["weather"].items() if k != "code"}}
                   for i, p in enumerate(points)],
    }


def telling(v: dict) -> str:
    """The report as one message. "Nothing stands out" is all that is ever said about a quiet forecast."""
    main = [h["text"] for h in v["hazards"] if h["level"]]
    if main:
        more = len(main) - 3
        said = " ".join(main[:3]) + (f" And {more} more {'thing' if more == 1 else 'things'} on the Trips page." if more > 0 else "")
    elif v["gaps"]:
        said = "Nothing stands out in the part of the forecast I have."
    else:
        said = "Nothing stands out in the forecast along the way."
    return " ".join([v["summary"], said, *v["gaps"]])


# ---- keeping it up to date ---------------------------------------------------------------------------------------------------
def _time(v) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(v))
    except ValueError:
        return None
    return t if t.tzinfo else None


def is_imperial(registry) -> bool:
    return registry.settings_for("control_center").get("units", "imperial") == "imperial"


async def stored(session: AsyncSession, t: Target | None = None) -> dict | None:
    """The last report, or only the one for this trip."""
    row = (await telemetry.latest(session, [REPORT])).get(REPORT)
    v = row.value if row is not None and isinstance(row.value, dict) else None
    if v is None or t is not None and (v["stay_id"] != str(t.stay.id) or v["on"] != t.on.isoformat() or v["end"] != [t.stay.latitude, t.stay.longitude]):
        return None
    return v


async def _write(session: AsyncSession, entity: str, value: dict, now: datetime) -> None:
    await telemetry.write(session, "trips", [telemetry.Reading(entity, value, source="route", observed_at=now, freshness_seconds=7200)])


def _missing(registry, t: Target | None) -> str | None:
    if t is None:
        return "none"
    if t.stay.latitude is None:
        return "no_coordinates"
    if t.position is None:
        return "no_position"
    if not registry.is_enabled("weather") or registry.settings_for("weather").get("provider") != "open_meteo":
        return "no_weather"
    return None


async def refresh(session: AsyncSession, registry, s, now: datetime, *, leave: datetime | None = None, reset: bool = False) -> str | None:
    """Make a new report for the next trip. Returns what is missing, or raises AdapterError. Commits."""
    async with _lock:
        return await _refresh(session, registry, s, now, leave=leave, reset=reset)


async def _refresh(session: AsyncSession, registry, s, now: datetime, *, leave: datetime | None = None, reset: bool = False) -> str | None:
    t = await target(session, registry, now)
    if missing := _missing(registry, t):
        return missing
    if (t.on - now.date()).days > PREVIEW_DAYS:
        return "later"
    plan = await _plan(session, t)
    if leave is not None or reset:
        plan["leave"] = leave.isoformat() if leave else None
        await _write(session, PLAN, plan, now)
    d, size = await _drive(session, registry, s, t, plan, now), await vehicle(session, registry)
    prev, w = await stored(session), registry.settings_for("weather")
    await session.commit()  # nothing is held open while waiting for the internet
    try:
        report = await build(d, size, s, w, prev, now)
    except AdapterError as exc:
        _last.update(at=now, error=str(exc), stay_id=d.stay_id)
        raise
    _last.clear()
    await _write(session, REPORT, report, now)
    return None


async def step(session: AsyncSession, registry, s, now: datetime | None = None) -> None:
    """The job: a fresh report on the travel day, town names for it, and one message in the morning."""
    now = now or telemetry.now()
    async with _lock:
        t = await target(session, registry, now)
        if _missing(registry, t):
            return
        report = await stored(session, t)
        if t.travel_day:
            due = (report is None or not report["travel_day"] or report["on_road"] != t.on_road
                   or now - _time(report["built_at"]) >= timedelta(minutes=s.route_refresh_minutes))
            if due and (not _last or now - _last["at"] >= RETRY):
                try:
                    await _refresh(session, registry, s, now)
                except AdapterError as exc:
                    log.warning("no route weather: %s", exc)
                # Read again: what was loaded before the commit is not current any more.
                t = await target(session, registry, now)
                report = await stored(session, t) if t is not None else None
        if report is None:
            return
        url = registry.settings_for("location").get("nominatim_url") or geocode.NOMINATIM_URL
        await session.commit()
        if await _name_places(report, url):
            await _write(session, REPORT, report, _time(report["built_at"]))
        if t.travel_day and s.route_notify:
            await _tell(session, registry, s, t, report, now)


async def _tell(session: AsyncSession, registry, s, t: Target, report: dict, now: datetime) -> None:
    """Once in the morning (or when leaving earlier), and again only when it gets worse."""
    if now - _time(report["built_at"]) > timedelta(hours=1):
        return
    local = now.astimezone(ZoneInfo(report["tz"]))
    if local.time() < time.fromisoformat(s.route_notify_time) and not report["on_road"] and _time(report["leave"]) - now > timedelta(hours=1):
        return
    v, plan = describe(report, s, is_imperial(registry), now), await _plan(session, t)
    told = plan.get("told")
    if told is not None and v["level"] <= told:
        return
    key = f"route_weather:{report['stay_id']}:{report['on']}"
    sent = await nt.notify(session, registry, nt.Notice(
        module="trips", key=f"{key}:{v['level']}", group=key, severity="warning" if v["level"] else "info",
        title="Weather on today's drive" if told is None else "Weather on today's drive has changed", text=telling(v), category="weather",
        url="/trips", cooldown_seconds=0, expires_at=now + timedelta(hours=2)), now)
    if sent != "off":
        await _write(session, PLAN, plan | {"told": v["level"]}, now)


async def view(session: AsyncSession, registry, s, now: datetime | None = None) -> dict:
    """For the app: the next trip and, when there is one, the report."""
    now = now or telemetry.now()
    if not s.route_weather:
        return {"state": "off", "trip": None, "report": None, "error": None}
    t = await target(session, registry, now)
    missing = _missing(registry, t)
    report = await stored(session, t) if t is not None and missing in (None, "no_position", "no_weather") else None
    trip = None if t is None else {"stay_id": str(t.stay.id), "name": t.stay.name, "on": t.on.isoformat(), "travel_day": t.travel_day, "on_road": t.on_road}
    error = _last.get("error") if t is not None and _last.get("stay_id") == str(t.stay.id) else None
    if report:
        state = "ready"
    elif missing:
        state = missing
    elif (t.on - now.date()).days > PREVIEW_DAYS:
        state = "later"
    else:
        state = "pending" if t.travel_day else "ask"
    return {"state": state, "trip": trip, "report": describe(report, s, is_imperial(registry), now) if report else None, "error": error}
