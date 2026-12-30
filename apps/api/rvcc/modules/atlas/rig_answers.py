"""Answers about the truck and the RV as vehicles: size, weights, ratings, the last scale ticket, and a job's due date.

Only what somebody entered or a scale printed. A published figure is called published, a missing one is called missing,
and nothing here ever says that the rig is safe.
"""

import math
import re
from datetime import date

from . import words
from .answers import Ask, Part, _cap, _fact, _list, _off
from .intents import Intent

RATING = {"truck_gvwr": "the truck's gross weight rating", "front_axle": "the front axle rating", "rear_axle": "the rear axle rating",
          "gcwr": "the combined weight rating", "trailer_gvwr": "the RV's gross weight rating", "trailer_axles": "the trailer axle rating",
          "towing": "the truck's fifth-wheel towing capacity", "hitch": "the hitch rating", "hitch_vertical": "the hitch's vertical load limit"}


def _metric(a: Ask) -> bool:
    return a.registry.settings_for("control_center").get("units", "imperial") != "imperial"


def _size(a: Ask, inches: float) -> tuple[str, str]:
    """(spoken, written). Rounded up, so a height never sounds lower than it is."""
    if _metric(a):
        m = math.ceil(round(inches * 0.254, 4)) / 10
        return f"{words.decimal_words(m)} meters", f"{m:.1f} m"
    whole = math.ceil(round(inches, 2))
    ft, rest = divmod(whole, 12)
    spoken = f"{words.number_words(ft)} feet" + (f" {words.number_words(rest)} inch{'' if rest == 1 else 'es'}" if rest else "")
    return spoken, f"{ft}′ {rest}″"


def _weight(a: Ask, lb: float) -> tuple[str, str]:
    n, unit, short = (lb * 0.45359237, "kilograms", "kg") if _metric(a) else (lb, "pounds", "lb")
    return f"{words.number_words(n)} {unit}", f"{round(n):,} {short}"


def _on(a: Ask, d: date) -> str:
    if d == a.today:
        return "today"
    return f"on {d:%B} {words.ordinal_words(d.day)}" + (f", {d.year}" if d.year != a.today.year else "")


def _day(d: date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


def _doubt(source: str | None, truck: bool = True) -> str:
    if source in ("label", "measured"):
        return ""
    return f" Nobody has confirmed that rating from the {'truck' if truck else 'RV'}'s label yet."


async def rig(a: Ask, i: Intent) -> Part:
    if not a.on("rv_info"):
        return _off("Equipment")
    from rvcc.modules.rv_info import service

    b = await service.load(a.session, a.registry)
    return await _PARTS[i.detail or "over"](a, i, b)


# ---- size -----------------------------------------------------------------------------------------------------------
async def _dimension(a: Ask, i: Intent, b, key: str) -> Part:
    tall = key == "height_in"
    what = "height" if tall else "length"
    if "truck" in i.area:
        v, src = getattr(b.truck, key), b.truck_sources.get(key)
        if v is None:
            return Part(f"The truck's {what} is not entered yet, so I don't know.", known=False)
        said, shown = _size(a, v)
        how = {"measured": ", measured", "published": ", by its published figure", "label": ""}.get(src or "", ". Nobody noted where that figure came from")
        return Part(f"The truck is {said} {'tall' if tall else 'long'}{how}.", [_fact(f"Truck {what}", shown)])
    v = getattr(b.rig, key)
    if v is not None and "trailer" not in i.area:
        said, shown = _size(a, v)
        on = b.rig.height_on if tall else b.rig.length_on
        when = f", measured {_on(a, on)}" if on else ", measured"
        return Part(f"Hitched up, {'our highest point is ' + said if tall else 'we are ' + said + ' long'}{when}.",
                    [_fact(f"Hitched {what}", shown)] + ([_fact("Measured", _day(on))] if on else []))
    alone, measured = getattr(b.rv, key), tall and b.rv.height_measured
    missing = "" if "trailer" in i.area else f"Nobody has entered a measured {what} of the hitched rig. "
    if alone is None:
        return Part((missing or f"The RV's {what} is not entered. ") + "So I don't know.", known=False)
    said, shown = _size(a, alone)
    text = f"{missing}The RV {'by itself ' if missing else ''}is {said} {'tall' if tall else 'long'}, {'measured' if measured else 'by its published figure'}."
    if tall and not measured:
        text += " Please measure it before you rely on that at a low bridge."
    elif missing:
        text += " That is without the truck." if not tall else " On the truck it can sit higher or lower."
    return Part(text, [_fact(f"RV {what}, {'measured' if measured else 'published'}", shown)], known=not missing)


async def height(a, i, b):
    return await _dimension(a, i, b, "height_in")


async def length(a, i, b):
    return await _dimension(a, i, b, "length_in")


# ---- weights --------------------------------------------------------------------------------------------------------
def _never(what: str) -> Part:
    return Part(f"I don't know. No weighing {what} is entered yet.", known=False)


def _check(b, key: str) -> tuple[dict | None, object | None]:
    w = b.last("hitched")
    return (next(c for c in b.analyses[w.id]["checks"] if c["key"] == key), w) if w else (None, None)


def _left(a: Ask, c: dict, w) -> tuple[str, list[dict]]:
    """"had 540 pounds left", for a check that could be made."""
    said, shown = _weight(a, abs(c["remaining"]))
    over = c["status"] == "exceeded"
    return f"{said} {'over' if over else 'left'}", [_fact(f"{c['label']}, {_day(w.weighed_on)}", f"{shown} {'over' if over else 'left'}")]


async def payload(a, i, b):
    c, w = _check(b, "truck_gvwr")
    sticker = ""
    if b.truck.payload_lb:
        sticker = f" The payload sticker says {_weight(a, b.truck.payload_lb)[0]} in total, before anything is loaded."
    if c is None or c["status"] == "unknown":
        missing = c["missing"] if c else [*([] if b.truck.gvwr_lb else ["the truck's GVWR"]), "a scale weighing with the RV hitched"]
        return Part(f"I can't tell. I am missing {_list([m.replace('GVWR', 'gross weight rating') for m in missing])}.{sticker}", known=False)
    left, facts = _left(a, c, w)
    text = f"At the weighing {_on(a, w.weighed_on)}, hitched up, the truck " + (
        f"was {left.removesuffix(' over')} over its gross weight rating." if c["status"] == "exceeded" else f"had {left} before its gross weight rating.")
    rear = next(x for x in b.analyses[w.id]["checks"] if x["key"] == "rear_axle")
    event = "answer.attention" if c["status"] in ("exceeded", "close") else None
    if rear["remaining"] is not None and rear["remaining"] < c["remaining"]:
        r, more = _left(a, rear, w)
        text += f" The rear axle is closer to its limit, with {r}."if rear["status"] != "exceeded" else f" The rear axle was {r} its rating."
        facts += more
        event = "answer.attention" if rear["status"] in ("exceeded", "close") else event
    return Part(text + _doubt(c["limit_source"]), facts, event)


async def truck_weight(a, i, b):
    found = b.truck_alone()
    hitched = b.last_with("truck")
    if found is None and hitched is None:
        if b.truck.curb_lb:
            said, shown = _weight(a, b.truck.curb_lb)
            return Part(f"The truck has not been on a scale yet. Its entered curb weight is {said}, without people and cargo.", [_fact("Curb weight", shown)], known=False)
        return _never("of the truck")
    said, facts = [], []
    if found:
        (v, w), (s, shown) = found, _weight(a, found[0]["lb"])
        said.append(f"The truck alone weighed {s} {_on(a, w.weighed_on)}.")
        facts.append(_fact(f"Truck alone, {_day(w.weighed_on)}", shown))
    if hitched:
        (v, w), (s, shown) = hitched, _weight(a, hitched[0]["lb"])
        said.append(f"With the RV hitched, its axles carried {s} {_on(a, w.weighed_on)}.")
        facts.append(_fact(f"Truck hitched, {_day(w.weighed_on)}", shown))
    return Part(" ".join(said), facts)


async def trailer_weight(a, i, b):
    if found := b.last_with("trailer"):
        s, shown = _weight(a, found[0]["lb"])
        return Part(f"The RV weighed {s} {_on(a, found[1].weighed_on)}, pin weight included.", [_fact(f"RV, {_day(found[1].weighed_on)}", shown)])
    w = next((w for w in b.weighings if w.trailer_lb), None)
    if w:
        s, shown = _weight(a, w.trailer_lb)
        return Part(f"The RV's axles carried {s} {_on(a, w.weighed_on)}. The pin weight on top of that is not known, so I don't know the total.",
                    [_fact(f"Trailer axles, {_day(w.weighed_on)}", shown)], known=False)
    if b.rv.dry_weight_lb:
        s, shown = _weight(a, b.rv.dry_weight_lb)
        return Part(f"The RV has not been on a scale yet. Its published dry weight is {s}, before water and our things.", [_fact("Published dry weight", shown)], known=False)
    return _never("of the RV")


async def pin(a, i, b):
    if found := b.last_with("pin"):
        s, shown = _weight(a, found[0]["lb"])
        return Part(f"The pin weight was {s} {_on(a, found[1].weighed_on)}, calculated from the scale tickets.", [_fact(f"Pin weight, {_day(found[1].weighed_on)}", shown)])
    w = b.last("hitched")
    text = "I don't know the actual pin weight. " + (b.analyses[w.id]["pin_problem"] if w else "It needs one weighing hitched up and one of the truck alone, with the same load.")
    facts = []
    if b.rv.pin_weight_lb:
        s, shown = _weight(a, b.rv.pin_weight_lb)
        text += f" The published figure is {s}, for an empty RV."
        facts.append(_fact("Published pin weight", shown))
    return Part(words.plain(text), facts, known=False)


async def gross(a, i, b):
    found = b.last_with("total")
    if not found:
        return _never("of truck and RV together")
    s, shown = _weight(a, found[0]["lb"])
    return Part(f"Truck and RV together weighed {s} {_on(a, found[1].weighed_on)}.", [_fact(f"Combined, {_day(found[1].weighed_on)}", shown)])


async def last_weighing(a, i, b):
    if not b.weighings:
        return Part("No weighing is entered yet.", known=False)
    w = b.weighings[0]
    r = b.analyses[w.id]
    said, facts = [], [_fact("Weighed", _day(w.weighed_on) + (f", {w.location}" if w.location else ""))]
    where = f" at {words.digits_to_words(w.location)}" if w.location else ""
    who = "the truck alone" if w.kind == "truck_only" else "truck and RV together"
    if r["total"]:
        s, shown = _weight(a, r["total"]["lb"])
        said.append(f"At the last weighing, {_on(a, w.weighed_on)}{where}, {who} weighed {s}.")
        facts.append(_fact("Total", shown))
    else:
        said.append(f"The last weighing was {_on(a, w.weighed_on)}{where}. Its total is not entered.")
    axles = [(n, v) for n, v in (("steer axle", w.steer_lb), ("drive axle", w.drive_lb), ("trailer axles", w.trailer_lb)) if v]
    if axles:
        said.append(_cap(_list([f"{n} {_weight(a, v)[0]}" for n, v in axles])) + ".")
        facts += [_fact(_cap(n), _weight(a, v)[1]) for n, v in axles]
    over = [c for c in r["checks"] if c["status"] == "exceeded"]
    if over:
        said.append(f"That was over {_list([RATING[c['key']] for c in over])}.")
    return Part(" ".join(said), facts, "answer.attention" if over else None)


async def over(a, i, b):
    w = b.last("hitched")
    if w is None:
        return _never("with the RV hitched")
    checks = b.analyses[w.id]["checks"]
    by = {s: [c for c in checks if c["status"] == s] for s in ("exceeded", "close", "ok", "unknown")}
    when = f"At the weighing {_on(a, w.weighed_on)}"
    facts = [_fact(c["label"], f"{_weight(a, abs(c['remaining']))[1]} {'over' if c['status'] == 'exceeded' else 'left'}") for c in checks if c["remaining"] is not None]
    if by["exceeded"]:
        text = f"Yes. {when} we were over {_list([f'{RATING[c['key']]} by {_weight(a, -c['remaining'])[0]}' for c in by['exceeded']])}."
    elif not by["close"] and not by["ok"]:
        return Part(f"I can't tell. No rating could be compared with the weighing {_on(a, w.weighed_on)}. The Combined Rig page shows what is missing.", known=False)
    else:
        text = f"{when} we were not over any rating that I could check."
        if by["close"]:
            text += f" Close to its limit: {_list([RATING[c['key']] for c in by['close']])}."
    if by["unknown"]:
        text += f" I could not check {_list([RATING[c['key']] for c in by['unknown']][:3], max(0, len(by['unknown']) - 3))}."
    elif not by["exceeded"]:
        text += " What we loaded since then I do not know."
    return Part(text, facts, "answer.attention" if by["exceeded"] or by["close"] else None, known=not by["unknown"] or bool(by["exceeded"]))


# ---- ratings --------------------------------------------------------------------------------------------------------
def _ratings(a: Ask, b, keys: tuple[str, ...]) -> Part:
    from rvcc.modules.rv_info import rig as rules

    ratings = rules.Ratings(b.truck, b.truck_sources, b.rv)
    said, facts, known, doubt = [], [], 0, ""
    for key in keys:
        limit, source = ratings.of(next(c[3] for c in rules.CHECKS if c[0] == key))
        if limit is None:
            said.append(f"{_cap(RATING[key])} is not entered yet.")
            continue
        known += 1
        s, shown = _weight(a, limit)
        said.append(f"{_cap(RATING[key])} is {s}.")
        facts.append(_fact(_cap(RATING[key].removeprefix("the ")), shown))
        c, w = _check(b, key)
        if c and c["remaining"] is not None:
            left, more = _left(a, c, w)
            said.append(f"{_cap(_on(a, w.weighed_on))} we {'were' if c['status'] == 'exceeded' else 'had'} {left}.")
            facts += more
        doubt = doubt or _doubt(source, not key.startswith("trailer"))
    return Part(" ".join(said) + (doubt.replace("that rating", "these ratings") if known > 1 else doubt), facts, known=known > 0)


async def axle(a, i, b):
    keys = tuple(k for x, k in (("front", "front_axle"), ("rear", "rear_axle"), ("trailer", "trailer_axles")) if x in i.area)
    return _ratings(a, b, keys or ("front_axle", "rear_axle"))


async def gvwr(a, i, b):
    return _ratings(a, b, ("trailer_gvwr",) if "trailer" in i.area else ("truck_gvwr",) if "truck" in i.area else ("truck_gvwr", "trailer_gvwr"))


async def gcwr(a, i, b):
    return _ratings(a, b, ("gcwr",))


async def towing(a, i, b):
    return _ratings(a, b, ("towing",))


async def hitch(a, i, b):
    return _ratings(a, b, ("hitch", "hitch_vertical"))


async def tires(a, i, b):
    t = b.truck
    rows = [(n, v) for n, v in (("front", t.tire_front_psi), ("rear", t.tire_rear_psi)) if v]
    if not rows:
        return Part("The truck's recommended tire pressures are not entered yet, so I don't know.", known=False)
    return Part(f"The recommended pressure is {_list([f'{words.number_words(v)} P S I in the {n} tires' for n, v in rows])}. What is in them now I can't see.",
                [_fact(f"{_cap(n)} tires", f"{v:g} psi") for n, v in rows])


async def water_weight(a, i, b):
    from rvcc.modules.rv_info import rig as rules
    from rvcc.modules.rv_info import service

    w = rules.fresh_water(b.rv, (await service.tank_levels(a.session, a.registry))["fresh_pct"])
    if w is None:
        return Part("The size of the fresh water tank is not entered, so I can't tell.", known=False)
    s, shown = _weight(a, w["full_lb"])
    metric = _metric(a)
    size = f"{words.number_words(w['gallons'] * 3.785412)} liters" if metric else f"{words.number_words(w['gallons'])} gallons"
    text, facts = f"A full fresh water tank holds {size} and weighs about {s}.", [_fact("Full tank", shown)]
    if w["to_fill_lb"] is None:
        text += " How full it is now I can't see."
    elif w["level_pct"] >= 99:
        text += " It is full now, so that weight is already on board."
    else:
        s, shown = _weight(a, w["to_fill_lb"])
        text += f" It is {words.fill_words(w['level_pct'])} now, so filling it up adds about {s}."
        facts += [_fact("Tank now", f"{w['level_pct']:.0f}%"), _fact("Added by filling up", shown)]
    return Part(text, facts)


_PARTS = {"height": height, "length": length, "payload": payload, "truck_weight": truck_weight, "trailer_weight": trailer_weight, "pin": pin,
          "gross": gross, "last_weighing": last_weighing, "over": over, "axle": axle, "gvwr": gvwr, "gcwr": gcwr, "towing": towing, "hitch": hitch,
          "tires": tires, "water_weight": water_weight}


# ---- one maintenance job --------------------------------------------------------------------------------------------
_UNITS = {"mi": "miles", "km": "kilometers", "h": "hours"}


def spoken_due(text: str) -> str:
    """"Due in 45 days or 1,200 mi" for the voice."""
    t = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    t = re.sub(r"\b(mi|km|h)\b", lambda m: _UNITS[m[1]], t)
    return re.sub(r"\d+(?:\.\d+)?", lambda m: words.decimal_words(float(m[0])) if "." in m[0] else words.number_words(int(m[0])), t)


async def job(a: Ask, i: Intent, snap) -> Part:
    """When one kind of job is due, such as the next oil change. The truck's comes first."""
    word = i.detail.removeprefix("job:")
    name = {"oil": "oil change", "tire": "tire job", "filter": "filter change", "brake": "brake job"}.get(word, f"{word} job")
    items = [st for st in snap.all() if word in st.item.name.lower() and st.due.status != "inactive"]
    if "truck" in i.area:
        items = [st for st in items if st.vehicle.kind == "truck"]
    if not items:
        whose = " for the truck" if "truck" in i.area else ""
        return Part(f"No {name}{whose} is entered in Maintenance, so I don't know when it is due.", known=False)
    from rvcc.modules.maintenance.service import is_general

    items.sort(key=lambda st: (st.vehicle.kind != "truck", st.vehicle.name, st.item.name))
    said, facts = [], []
    for st in items[:3]:
        what = words.digits_to_words(words.plain(st.item.name)) + ("" if is_general(st.vehicle) else f" for the {words.digits_to_words(st.vehicle.name)}")
        if st.due.status == "unknown":
            said.append(f"{_cap(what)}: nobody entered when it was last done, so I can't tell when it is due.")
        else:
            said.append(f"{_cap(what)}: {spoken_due(st.detail[:1].lower() + st.detail[1:])}." + (f" It was last done {_on(a, st.done.on)}." if st.done.on else ""))
        if st.due.missing and st.due.status != "unknown":
            said.append("Part of that could not be checked, because a reading is missing.")
        facts.append(_fact(st.item.name if is_general(st.vehicle) else f"{st.item.name}, {st.vehicle.name}", st.detail))
    return Part(" ".join(said), facts, "answer.attention" if any(st.due.status in ("due_soon", "overdue") for st in items[:3]) else None,
                known=any(st.due.status != "unknown" for st in items[:3]))
