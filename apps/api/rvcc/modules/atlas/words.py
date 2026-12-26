"""Turning readings, names and alert texts into words that sound right when spoken. Pure functions only."""

import re

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()

# Words that are written with a capital in equipment names but are ordinary words in a sentence.
_COMMON = set("""tank tanks grey gray black fresh water galley kitchen bathroom bath shower bedroom bunk bunkroom bunkhouse
living room main master side driver passenger left right front rear back upper lower top bottom storage hatch door
window screen entry entrance basement bay compartment cabinet cupboard sink toilet fridge refrigerator freezer furnace
heater pump battery sensor leak light lights outside outdoor inside indoor garage loft hall hallway closet pantry
laundry washer dryer propane gas power solar camera under the behind near at of and in on slide office deck
ladder pass-through thermostat temperature humidity""".split())
_EXPAND = {"drv": "driver", "drvr": "driver", "psg": "passenger", "pass": "passenger", "temp": "temperature"}


def number_words(n: float) -> str:
    """0 to 999,999 in English words; anything else as digits. Halves and such are rounded."""
    i = round(n)
    if i < 0:
        return "minus " + number_words(-i)
    if i < 20:
        return _ONES[i]
    if i < 100:
        return _TENS[i // 10] + (f"-{_ONES[i % 10]}" if i % 10 else "")
    if i < 1000:
        return f"{_ONES[i // 100]} hundred" + (f" {number_words(i % 100)}" if i % 100 else "")
    if i < 1_000_000:
        return f"{number_words(i // 1000)} thousand" + (f" {number_words(i % 1000)}" if i % 1000 else "")
    return str(i)


def percent_words(pct: float) -> str:
    return f"{number_words(max(0, min(100, pct)))} percent"


def share_words(pct: float) -> str:
    """A share as people say it: "two thirds" for a stepped tank sensor's 66%, else "forty percent"."""
    for value, words in ((100 / 3, "one third"), (200 / 3, "two thirds")):
        if abs(pct - value) <= 4:
            return words
    return percent_words(pct)


def fill_words(pct: float) -> str:
    """How full: "empty", "two thirds full", "forty percent full", "full"."""
    if pct <= 1:
        return "empty"
    if pct >= 99:
        return "full"
    return f"{share_words(pct)} full"


def degrees_words(value: float) -> str:
    n = round(value)
    return f"{number_words(n)} degree{'' if abs(n) == 1 else 's'}"


def duration_words(seconds: float) -> str:
    """Rounded the way people say it: "thirty minutes", "two hours", "three days"."""
    minutes = max(1, round(seconds / 60))
    if minutes < 100:
        n, unit = minutes, "minute"
    elif minutes < 36 * 60:
        n, unit = round(minutes / 60), "hour"
    else:
        n, unit = round(minutes / 1440), "day"
    return f"{number_words(n)} {unit}{'' if n == 1 else 's'}"


def spoken_name(name: str) -> str:
    """An equipment name inside a sentence: "Grey Tank 1" -> "grey tank one", "DRV Side Tank" -> "driver side tank".
    Words that are not ordinary equipment words (a person's name, a brand) keep their spelling."""
    out = []
    for w in re.sub(r"[_#()\[\]]+", " ", name).split():
        low = w.lower()
        if low in _EXPAND:
            out.append(_EXPAND[low])
        elif low in _COMMON:
            out.append(low)
        elif w.isdigit() and len(w) <= 3:
            out.append(number_words(int(w)))
        else:
            out.append(w)
    return " ".join(out)


def sentence_case(text: str) -> str:
    """A capital at the start of the text and after . ! ? (values are filled in in lower case)."""
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)


# Sentences that explain a reading on the dashboard but are noise when spoken.
_NOISE = re.compile(r"[^.!?]*\b(reports? in steps|jump back and forth|usually while idle|raw|estimated?)\b[^.!?]*[.!?]?", re.I)
_ENTITY = re.compile(r"\b[a-z][a-z0-9_]*\.[a-z0-9]+(?:_[a-z0-9]+)+\b")
_URL = re.compile(r"\bhttps?://\S+", re.I)


def plain(text: str) -> str:
    """An alert's own text without diagnostics: no entity ids, addresses or sensor remarks, and one way of
    saying an amount ("About 2/3 full (66%)" -> "About two thirds full")."""
    t = _URL.sub("", text or "")
    t = _NOISE.sub("", t)
    t = _ENTITY.sub("", t)
    t = re.sub(r"\b([12])/3 full\s*\(\d+(?:\.\d+)?\s*%\)", lambda m: ("one third" if m[1] == "1" else "two thirds") + " full", t)
    t = re.sub(r"\b1/3\b", "one third", t)
    t = re.sub(r"\b2/3\b", "two thirds", t)
    t = re.sub(r"\(\s*\)", "", t)
    t = re.sub(r"(-?\d+(?:\.\d+)?)\s*°\s*[FC]?\b", lambda m: degrees_words(float(m[1])), t)
    t = re.sub(r"(\d+(?:\.\d+)?)\s*%", lambda m: percent_words(float(m[1])) if float(m[1]) <= 100 else f"{m[1]} percent", t)
    t = re.sub(r"\s+", " ", t).strip(" ,;:-")
    return t
