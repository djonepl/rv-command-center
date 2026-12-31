"""The stair lights: the one thing Atlas may operate (Luke, 2026-12-31).

request() finds out what somebody wants from the stair lights, by rules only. It would rather ask again than guess: a
sentence that also names other equipment, a later time, a condition, or two different wishes changes nothing.

respond() carries it out through the Lighting module's own command, with the role of the person who asks, the 50 % limit
and the override timer. Atlas has no path to any other equipment.
"""

import re

from fastapi import HTTPException

from . import words
from .intents import Intent, normalize

_STAIRS = r"(stairs?|stares|stairways?|staircases?|stairwells?|schod(y|ow|ach|om|ami)|schodk\w*)"
_POS = {"top": r"(top|upper|uppermost|highest|gorn\w*)", "middle": r"(middle|mid|center|centre|central|srodkow\w*)", "bottom": r"(bottom|lower|lowest|dol(ny|na|ne|nego|nej))"}
_ANY_POS = "(" + "|".join(_POS.values()) + ")"
_STEP = r"(steps?|stopien|stopnie|stopni|stopnia)"
# "Steps" alone may be the steps of a checklist: it needs a position, a light, or a stair word next to it.
_ABOUT = re.compile(rf"\b{_STAIRS}\b|\b{_ANY_POS}( (and|i|or) {_ANY_POS})? (light |lit |two |2 )?{_STEP}\b|\b{_STEP} lights?\b|\blights? (on|of|for) (the |our )?steps?\b"
                    rf"|\b(turn|switch) (on|off) (the |our )?steps\b|\b(turn|switch) (the |our )?steps (on|off)\b|\bdim (the |our )?steps?\b")

_QUESTION = re.compile(r"^(please |hey |atlas |ok |okay |so |and )*(is|are|was|were|did|do|does|has|have|had|why|when|how|what|which|who|where|should|czy|jak|jaka|kiedy|dlaczego|ile)\b")
_NOT = re.compile(r"\b(dont|do not|never|not|without|except|but|unless|besides|nie|oprocz)\b")
_LATER = re.compile(r"\b(at (\d+(?! percent)|noon|midnight|night|sunset|sunrise|dusk|dawn|\w+ (oclock|am|pm))|in (\w+ ){1,3}(seconds?|minutes?|hours?)|for (\w+ ){1,3}(seconds?|minutes?|hours?)|for the night"
                    r"|after|before|later|until|till|when|whenever|if|once (it|we|the|i)|every (day|night|evening|morning)|tomorrow|tonight|minutes?|hours?|oclock|jutro|wieczorem|gdy|kiedy|jesli|za \w+ (minut\w*|godzin\w*))\b")
# Anything else that could be switched, moved or asked about. Then it is not a request about the stairs alone.
_OTHER = re.compile(r"\b(awnings?|markiz\w*|slides?|level\w*|jacks?|pump|heater|generator|outlets?|plugs?|fan|fans|furnace|heat|ac|air|thermostat|tanks?|water|propane|doors?|hatch\w*|windows?|locks?|music|sonos|"
                    r"speakers?|volume|tv|camera\w*|scene|porch|kitchen|bed ?room|bath ?room|bunk\w*|living|desk|lamps?|overhead|accent|ceiling|outside|exterior|basement|everything|others?|rest|"
                    r"wszystk\w*|kuchni\w*|sypialni\w*|lazien\w*|wod\w*|pomp\w*)\b")
_ELSE_ASKED = re.compile(r"\b(temperatur\w*|warm|cold|humid\w*|leak\w*|maintenance|weather|checklist)\b")
_LIGHTS_ON = re.compile(rf"\b(the |our )?lights? (on|of|for|at) (the |our |all )*(?=({_ANY_POS} )?({_STAIRS}|{_STEP})\b)")
# "the outside stairs", "the entry steps": which stairs, not another light
_WHICH = re.compile(rf"\b(outside|outdoor|exterior|inside|indoor|entry|basement|bed ?room|living room) (?=({_ANY_POS} )?({_STAIRS}|{_STEP})\b)")
_RESUME = re.compile(r"\b(resume|restore|restart|return|reactivate|re enable|enable|start|use|follow|back|wznow|przywroc)\b.*\b(auto|automatic\w*|automation|schedule\w*|automat\w*|harmonogram\w*)\b"
                     r"|\b(turn|switch|set|put)\b.*\b(auto|automatic\w*|automation|schedule\w*)\b|\b(cancel|end|stop|clear|remove)\b.*\b(override|manual)\b")
_AUTO = re.compile(r"\b(auto|automatic\w*|automation|schedule\w*|override|manual|automat\w*|harmonogram\w*)\b")
_STOP_AUTO = re.compile(r"\b(off|disable|pause|suspend|kill)\b|\b(stop|cancel|end|remove)\b(?!.*\b(override|manual)\b)")

_ON = re.compile(r"\b(turn|switch|put|lights?|stairs?|steps?)\b.*\bon\b|\billuminate\b|\blight (up )?the\b|\b(wlacz|zapal|zaswiec)\b")
_OFF = re.compile(r"\boff\b|\bshut down\b|\b(wylacz|zgas)\b")
_DIM = re.compile(r"\b(dim|dimmer|darker|less bright|turn down|przyciemnij|sciemnij)\b|\bturn\b.*\bdown\b")
_BRIGHT = re.compile(r"\b(brighten|brighter|more light|turn up|rozjasnij|jasniej)\b|\bturn\b.*\bup\b")
_SET = re.compile(r"\b(set|make|change|put|adjust|lower|reduce|raise|increase|bring|ustaw)\b")
_DOWN = re.compile(r"\b(lower|reduce)\b|\bbring\b.*\bdown\b")
_UP = re.compile(r"\b(raise|increase)\b|\bbring\b.*\bup\b")
_LIGHTISH = re.compile(r"\b(lights?|lighting|bright\w*|percent|procent\w*|swiatl\w*)\b")

_ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2)}
_NUMBER = rf"(\d+|a hundred|one hundred|hundred|half|(?:{'|'.join(_TENS)})(?: (?:{'|'.join(list(_ONES)[1:10])}))?|{'|'.join(sorted(_ONES, key=len, reverse=True))})"
_PERCENT = r"(percent|procent\w*)"
_BY = re.compile(rf"\bby {_NUMBER}\b")
_AMOUNT = re.compile(rf"\b{_NUMBER} {_PERCENT}\b|\b(?:to|at|na|do) (?:about |around )?{_NUMBER}\b")
_MOST = re.compile(r"\b(full|fully|max|maximum|brightest|all the way up|as bright as)\b")


def _number(s: str) -> int:
    if s.isdigit():
        return int(s)
    if s == "half":
        return 50
    if s.endswith("hundred"):
        return 100
    return sum(_TENS.get(w, _ONES.get(w, 0)) for w in s.split())


def about(t: str) -> bool:
    return bool(_ABOUT.search(t))


def request(t: str, raw: str = "") -> Intent | None:
    """What a normalized sentence wants from the stair lights, or None when it is about something else.

    detail: on, off, set, dim, brighten (number: the percentage, or the difference), resume, status, or a reason why
    nothing is done: later, unclear, other, no_auto."""
    if "%" in raw:
        t = normalize(raw.replace("%", " percent "))
    t = re.sub(r"\bper cent\b", "percent", t)
    if not about(t):
        return None
    lightish = bool(_LIGHTISH.search(t))
    t = _WHICH.sub("", _LIGHTS_ON.sub("", t))

    def out(detail: str, number: int | None = None) -> Intent:
        return Intent("stairs", steps, number, detail=detail)

    steps = tuple(k for k, rx in _POS.items() if re.search(rf"\b{rx}\b", t) and not (k == "bottom" and re.search(rf"\blower (the |our )?({_STAIRS}|{_ANY_POS})\b", t) and "bottom" not in t))
    if len(steps) == 3:
        steps = ()
    if _QUESTION.search(t) and not re.match(r"(please |hey |atlas |ok |okay |so |and )*do (?!(we|you|the|i|they)\b)", t):
        return None if _OTHER.search(t) or _ELSE_ASKED.search(t) else out("status")
    on, off = bool(_ON.search(t)), bool(_OFF.search(t))
    down, up = bool(_DIM.search(t)), bool(_BRIGHT.search(t))
    if lightish:
        down, up = down or bool(_DOWN.search(t)), up or bool(_UP.search(t))
    auto = bool(_AUTO.search(t))
    amounts = [_number(next(g for g in m.groups() if g and not re.fullmatch(_PERCENT, g))) for m in _AMOUNT.finditer(_BY.sub(" ", t))]
    if re.search(r"\b(minus|point)\b", t) or re.search(r"\d[.,]\d|-\d", raw):
        return out("unclear") if on or off or down or up or amounts else out("status")
    by = _BY.search(t)
    most = bool(_MOST.search(t))
    if not (on or off or down or up or auto or amounts or most or _SET.search(t)):
        return out("status")  # "stair lights, please": say how they are
    # From here on somebody wants something done.
    if _NOT.search(t):
        return out("unclear")
    if _OTHER.search(t):
        return out("other")
    if auto:
        if re.search(r"\b(cancel|end|stop|clear|remove|turn off|switch off)\b.*\b(override|manual)\b", t):
            return out("resume")
        if _STOP_AUTO.search(t):
            return out("no_auto")
        return out("resume") if _RESUME.search(t) and not amounts and not down and not up else out("unclear")
    if _LATER.search(t):
        return out("later")
    if re.search(rf"\b(two|both|2|first|second|third|1st|2nd|3rd|one of|half (of )?the) .*\b{_STEP}\b", t) and not re.search(rf"\bboth (the )?{_ANY_POS} and\b", t):
        return out("unclear")
    if on and off or down and up or off and (amounts or by or most) or len(set(amounts)) > 1:
        return out("unclear")
    if amounts:
        pct = amounts[0]
        return out("unclear") if pct > 100 else out("off") if pct == 0 else out("set", pct)
    if by and (down or up):
        return out("dim" if down else "brighten", _number(by[1]))
    if most and (on or up or _SET.search(t)):
        return out("set", 100)
    if off:
        return out("off")
    if down or up:
        return out("dim" if down else "brighten")
    return out("on") if on else out("unclear") if lightish else None  # "raise the stairs": not the lights


# ---- doing it -------------------------------------------------------------------------------------------------------
UNCLEAR = "I am not sure what the stair lights should do, so I changed nothing. Say for example: dim the stairs to ten percent."
LATER = "I can only change the stair lights right now, not later or for a while. I changed nothing."
OTHER = "The stair lights are the only thing I may switch. Ask for them alone, please. I changed nothing."
NO_AUTO = "I can't turn the automatic stair schedule off. Changing the lights by hand pauses it for a while."


def _message(exc: HTTPException) -> str:
    d = exc.detail
    text = str(d.get("message") if isinstance(d, dict) else d or "")
    return words.digits_to_words(words.plain(text)).rstrip(".") or "Something went wrong"


def _time(seconds: int) -> str:
    minutes = max(1, round(seconds / 60))
    return "one hour" if minutes == 60 else words.duration_words(minutes * 60)


def _schedule(v: dict) -> tuple[str, str]:
    """(for the voice, for the screen)"""
    s = v.get("schedule") or {}
    if s.get("mode") == "automatic":
        return "The automatic schedule is in charge.", "Automatic"
    if s.get("mode") == "override":
        left = s.get("remaining_seconds")
        if s.get("paused"):
            return "The automatic schedule is overridden, and the timer is paused.", "Overridden (timer paused)"
        if left is None:
            return "The automatic schedule is overridden.", "Overridden"
        return f"The automatic schedule takes over again in {_time(left)}.", f"Overridden, {max(1, round(left / 60))} min left"
    return "I can't see whether the automatic schedule is active.", "Unknown"


def _names(steps: list[dict]) -> str:
    n = [x["name"].lower() for x in steps]
    return f"{n[0]} step" if len(n) == 1 else f"{', '.join(n[:-1])} and {n[-1]} steps"


async def respond(a, i: Intent):
    from rvcc.modules import compass

    from .answers import HA_DOWN, Part, _cap, _fact, _off

    if not a.on("compass"):
        return _off("Compass Connect")
    said = {"unclear": UNCLEAR, "later": LATER, "other": OTHER, "no_auto": NO_AUTO}.get(i.detail or "")
    if said:
        return Part(said, known=False)
    snap = await compass.snapshot(a.session, a.registry, a.user.role)
    v = next((d for d in snap["devices"] if d["submodule"] == "lighting" and d.get("steps") and d.get("schedule")), None)
    if v is None:
        return Part("I have no stair lights to look at.", known=False)
    if snap["connection"]["state"] != "connected":
        return Part(HA_DOWN.format(what="the stair lights are"), known=False)
    every = {x["key"]: x for x in v["steps"]}
    if any(k not in every for k in i.area):
        return Part("I don't know that step.", known=False)
    chosen = [every[k] for k in i.area]

    if i.detail == "status":
        return _status(v, chosen, _cap, _fact, Part)
    limit = v.get("max_brightness_pct") or 100
    try:
        if i.detail == "resume":
            was = v["schedule"]["mode"]
            v = await compass.resume_schedule(a.session, a.registry, a.user, v["key"])
            text = "The stair lights already follow the automatic schedule." if was == "automatic" else "Done. The stair lights follow the automatic schedule again."
            return Part(text, [_fact("Stair schedule", "Automatic")], None if was == "automatic" else "answer.stairs")
        if i.detail in ("dim", "brighten") and not chosen and not all(x["is_on"] for x in v["steps"]):
            chosen = [x for x in v["steps"] if x["is_on"]]  # the ones that are off stay off
        cmd, note = _command(i, v, chosen, limit)
        if cmd is None:
            return Part(note, known=False)
    except HTTPException as exc:
        return Part(f"That did not work. {_message(exc)}.", known=False)
    done, failed = [], []
    for step in chosen or [None]:
        try:
            v = await compass.send_command(a.session, a.registry, a.user, v["key"], compass.Command(**cmd, step=step and step["key"]))
            done.append(step)
        except HTTPException as exc:
            failed.append((step, _message(exc)))
    if not done:
        return Part(f"That did not work. {failed[0][1]}.", known=False)
    what = f"{_cap(_names([s for s in done if s]))}" if chosen else "Stair lights"
    pct = cmd.get("brightness_pct")
    if cmd["action"] == "on" and pct is None:  # what RV Central sent when nobody named a brightness
        now = {x["key"]: x for x in v.get("steps", [])}
        lamp = now.get(done[0]["key"]) if done[0] else v
        pct = ((lamp or {}).get("pending") or {}).get("brightness_pct") or (lamp or {}).get("brightness_pct")
        if len(done) > 1:
            pct = None
    state = "off" if cmd["action"] == "off" else f"on, {words.number_words(pct)} percent" if pct else "on"
    text = f"{what} {state}."
    if note:
        text += f" {note}"
    if failed:
        text += f" The {_names([s for s, _ in failed])} did not follow. {failed[0][1]}."
    left = v["schedule"].get("remaining_seconds")
    if v["schedule"]["mode"] == "override":
        text += f" The automatic schedule waits {_time(left)}." if left else " The automatic schedule waits."
    facts = [_fact(what, "Off" if cmd["action"] == "off" else f"On, {pct}%" if pct else "On"), _fact("Stair schedule", _schedule(v)[1])]
    return Part(text, facts, None if failed else "answer.stairs", not failed)


def _command(i: Intent, v: dict, chosen: list[dict], limit: int) -> tuple[dict | None, str]:
    """(the command, something to add), or (None, why not)."""
    if i.detail in ("on", "off"):
        return {"action": i.detail}, ""
    if i.detail == "set":
        if i.number > limit:
            return {"action": "on", "brightness_pct": limit}, f"{words.number_words(limit).capitalize()} percent is the most I may give them."
        return {"action": "on", "brightness_pct": i.number}, ""
    lamps = chosen or v["steps"]
    now = [x["brightness_pct"] for x in lamps if x.get("is_on") and x.get("brightness_pct")]
    if not now:
        return None, "No light is on there right now. Tell me a brightness, for example ten percent."
    if len(set(now)) > 1:
        return None, "Those steps have different brightness. Tell me a percentage, please."
    if i.detail == "dim":
        pct = now[0] - i.number if i.number else round(now[0] / 2)
        return {"action": "on", "brightness_pct": max(1, pct)}, ""
    if now[0] >= limit:
        return None, f"They are already at {words.number_words(now[0])} percent. I may not go above {words.number_words(limit)}."
    return {"action": "on", "brightness_pct": min(limit, now[0] + (i.number or 10))}, ""


def _status(v: dict, chosen: list[dict], cap, fact, part):
    def say(x: dict) -> str:
        if x["is_on"] is None:
            return "not reporting"
        return "off" if not x["is_on"] else f"on at {words.number_words(x['brightness_pct'])} percent" if x.get("brightness_pct") else "on"

    lamps = chosen or v["steps"]
    states = {say(x) for x in lamps}
    if len(states) == 1:
        text = f"{cap(_names(chosen)) if chosen else 'Stair lights'} {'is' if len(chosen) == 1 else 'are'} {states.pop()}."
    else:
        text = " ".join(f"{cap(x['name'].lower())} step is {say(x)}." for x in lamps)
    said, shown = _schedule(v)
    facts = [fact(f"{x['name']} step", "Not reporting" if x["is_on"] is None else "Off" if not x["is_on"] else f"On, {x['brightness_pct']}%" if x.get("brightness_pct") else "On") for x in lamps]
    return part(f"{text} {said}", [*facts, fact("Stair schedule", shown)], known=any(x["is_on"] is not None for x in lamps))
