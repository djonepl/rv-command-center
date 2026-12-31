"""What a question is about. Pure rules, no AI and no internet: the same words always mean the same thing.

Questions come from speech recognition or typing, in English or Polish. understand() returns the topics it recognises,
in the order they were mentioned, or nothing. It never guesses: an unclear question is answered with "I don't know".

A short follow-up ("and the bunkroom?") borrows its topic from the previous question.
"""

import re
import unicodedata
from dataclasses import dataclass

MAX_TOPICS = 4
FOLLOW_UP_WORDS = 9  # a longer sentence stands on its own


@dataclass(frozen=True)
class Intent:
    kind: str  # one of KINDS
    area: tuple[str, ...] = ()  # words for a room, side or tank ("master", "bedroom")
    number: int | None = None  # "gray tank two"
    when: str | None = None  # today, tomorrow or a weekday, for the weather
    detail: str | None = None  # what exactly was asked, when the answer depends on it ("percent", "rain")

    def as_dict(self) -> dict:
        return {"kind": self.kind, "area": list(self.area), "number": self.number, "when": self.when, "detail": self.detail}


KINDS = {
    "status": "RV status report", "fresh_water": "Fresh water", "gray_tanks": "Gray tanks", "black_tanks": "Black tanks",
    "tanks": "All tanks", "propane": "Propane", "battery": "Battery voltage", "shore": "Shore power",
    "temperature": "Temperatures", "humidity": "Humidity", "weather": "Weather", "doors": "Doors and hatches",
    "leaks": "Leak sensors", "alerts": "Active alerts", "lights": "Lights that are on", "internet": "Internet",
    "location": "Where the RV is", "trips": "Upcoming trips", "maintenance": "Maintenance",
    "awnings": "Awnings", "departure": "Ready to travel", "rig": "Size and weight of truck and RV",
    "stairs": "Stair lights", "help": "What Atlas can do", "who": "Who Atlas is", "hello": "Greeting", "thanks": "Thanks", "control": "Operating equipment",
}

# Polish words for places, as the English word that equipment names use. Compared by their beginning, so endings don't matter.
_PL_AREAS = {"sypialni": "bedroom", "glown": "master", "kuchni": "kitchen", "salon": "living", "lazien": "bathroom", "toalet": "bathroom",
             "piwnic": "basement", "pietrow": "bunkroom", "dzieci": "bunkroom", "korytarz": "hall", "zewnatrz": "outside", "zewnetrzn": "outside",
             "dworze": "outside", "polu": "outside", "kierowc": "driver", "pasazer": "passenger", "wewnatrz": "inside", "srodku": "inside",
             "lodowc": "fridge", "zamrazar": "freezer", "zapasow": "spare"}
_AREAS = set("""master bedroom bunkroom kitchen living bathroom basement hall hallway garage loft office bay outside inside driver
passenger fridge freezer galley shower den closet porch awning spare exterior""".split())
_SAME = {"outdoors": "outside", "outdoor": "outside", "indoors": "inside", "indoor": "inside", "bunkhouse": "bunkroom", "bunks": "bunkroom",
         "bunk": "bunkroom", "exterior": "outside", "refrigerator": "fridge", "bath": "bathroom", "restroom": "bathroom",
         "drv": "driver", "drivers": "driver", "psg": "passenger", "passengers": "passenger", "lounge": "living"}
# Words in equipment names that say nothing about where something is.
_GENERIC = set("""sensor sensors temperature temp humidity climate light lights lamp tank tanks room side door hatch leak water fresh gray
grey black propane the and of in at on window lb monitor level compass battery power switch""".split())
_NUMBERS = {"one": 1, "won": 1, "two": 2, "too": 2, "three": 3, "four": 4, "jeden": 1, "pierwszy": 1, "dwa": 2, "drugi": 2,
            "trzy": 3, "trzeci": 3, "first": 1, "second": 2, "third": 3}
_DAYS = {"monday": "monday", "tuesday": "tuesday", "wednesday": "wednesday", "thursday": "thursday", "friday": "friday",
         "saturday": "saturday", "sunday": "sunday", "tomorrow": "tomorrow", "today": "today", "tonight": "today",
         "jutro": "tomorrow", "dzis": "today", "dzisiaj": "today", "poniedzialek": "monday", "wtorek": "tuesday", "srode": "wednesday",
         "sroda": "wednesday", "czwartek": "thursday", "piatek": "friday", "sobote": "saturday", "sobota": "saturday",
         "niedziele": "sunday", "niedziela": "sunday"}

# Questions about the truck and the RV as vehicles. The first that fits is what was asked.
_WEIGH = r"(weigh\w*|heav\w+|pounds|kilos?|wazy\w*|waz[ae]\w*|wag[aiey]|ciezk\w*)"
_RV = r"(rv|trailer|camper|fifth wheel|5th wheel|przyczep\w*|kamper\w*)"
_TRUCK = r"(truck|ram|pickup|ciezarowk\w*)"
_RIG: list[tuple[str, re.Pattern]] = [(k, re.compile(p)) for k, p in (
    ("water_weight", rf"\b(fresh|water|wod\w{{1,3}})\b.*\b{_WEIGH}\b|\b{_WEIGH}\b.*\b(fresh|water|wod\w{{1,3}})\b"),
    ("over", r"\b(overweight|over ?loaded|too heavy|over (our|the|any|its) (weight|limits?|ratings?|gvwr|gcwr)|within (our|the) (limits?|ratings?)|za ciezc\w*|przeladowan\w*)\b"),
    ("last_weighing", r"\b(cat scales?|scales?|weigh ?ins?|weighing|weighed|did (we|it|the \w+) weigh|wazeni\w*)\b"),
    ("payload", r"\b(pay ?load|ladownosc\w*)\b"),
    ("pin", r"\b((king ?)?pin weight|hitch weight|tongue weight)\b"),
    ("axle", r"\b(axles?|gawr|osi|os)\b"),
    ("gcwr", r"\b(gcwr|combined (weight )?rating)\b"),
    ("gvwr", r"\b(gvwr|dmc|(gross|vehicle) weight rating)\b"),
    ("towing", r"\b(tow(ing)? (capacity|rating|limit)|how much can (we|the truck|it|you|i) (tow|pull)|uciag\w*)\b"),
    ("hitch", r"\bhitch\b.*\b(rat\w+|capacity|limit|hold|carry)\b|\brating\b.*\bhitch\b"),
    ("tires", r"\b(tires?|tyres?)\b.*\b(pressures?|psi|inflat\w+)\b|\bpressure\b.*\b(tires?|tyres?)\b|\bcisnieni\w* .*opon\w*"),
    ("height", rf"\b(how (tall|high) (is|are) (we|our|the|my)\b(?!.*\b(temperature|humidity|water|level|wind)\b)|(height|clearance)\b|jak wysok\w*|wysokosc\w*)"),
    ("length", rf"\bhow long (is|are) (we|our|the|my)\b(?!.*\b(stay\w*|here|until|left|trip|drive|there)\b).*\b({_RV}|{_TRUCK}|rig|hooked|hitched|combined)\b|\bhow long are we$|"
               r"\blength\b|\bdlugosc\w*"),
    ("truck_weight", rf"\b{_TRUCK}\b.*\b{_WEIGH}\b|\b{_WEIGH}\b.*\b{_TRUCK}\b"),
    ("trailer_weight", rf"\b{_RV}\b.*\b{_WEIGH}\b|\b{_WEIGH}\b.*\b{_RV}\b"),
    ("gross", r"\b((combined|gross|total) weight|how heavy (is|are) (we|our rig|the rig)|(we|rig) weigh|(rig|zestaw)\w* (wazy|weight)|ile wazymy)\b"),
)]
# Jobs that can be asked about by name. The word is looked up in the names of the maintenance items.
_JOBS = {"oil": r"oil|olej\w*", "tire": r"tires?|tyres?|opon\w*", "filter": r"filters?|filtr\w*", "brake": r"brakes?|hamul\w*", "coolant": r"coolant",
         "transmission": r"transmission", "bearing": r"bearings?", "grease": r"greas\w+", "fluid": r"fluids?", "inspection": r"inspections?|przeglad\w*",
         "registration": r"registration", "roof": r"roof"}

_RULES: list[tuple[str, re.Pattern]] = [(k, re.compile(p)) for k, p in (
    ("gray_tanks", r"\b(gray|szar\w*)\b"),
    ("black_tanks", r"\b(black|sewage|czarn\w*)\b"),
    ("fresh_water", r"\b(fresh|water|drinking|swiez\w*|czyst\w*|wod\w{1,3})\b"),
    ("tanks", r"\b(tanks?|waste|dump\w*|zbiornik\w*|sciek\w*)\b"),
    ("propane", r"\b(propane|lp|gas|propan\w*|gazu?|butl\w*)\b"),
    ("battery", r"\b(batter\w+|voltage|volts?|akumulator\w*|bateri\w*|napieci\w*)\b"),
    ("shore", r"\b(shore|plugged in|pedestal|external power|electric hookup|on battery power|podlaczen\w*|zasilani\w*|przylacz\w*|pradu?)\b"),
    ("temperature", r"\b(temperature\w*|temp|temps|degrees|warm\w*|hot|cold\w*|cool\w*|temperatur\w*|cieplo|cieplej|zimno|zimniej|stopni\w*|goraco)\b"),
    ("humidity", r"\b(humid\w*|moisture|wilgo\w*)\b"),
    ("weather", r"\b(weather|forecast|rain\w*|snow\w*|wind|windy|winds|gusts?|sunny|storms?|umbrella|pogod\w*|prognoz\w*|deszcz\w*|pada\w*|"
                r"wiatr\w*|snieg\w*|burz\w*)\b"),
    ("awnings", r"\b(awnings?|markiz\w*)\b"),
    ("departure", r"\b((ready|safe|good|clear) (to|for) (leave|go|travel\w*|depart\w*|roll|drive|move|the road)|departure|gotow\w* do (drogi|wyjazdu|jazdy))\b"),
    ("doors", r"\b(doors?|hatch\w*|windows?|drzwi\w*|klap\w*|okn\w*|luk\w?|otwart\w*)\b"),
    ("leaks", r"\b(leak\w*|wyciek\w*|przeciek\w*)\b"),
    ("alerts", r"\b(alerts?|warnings?|alarms?|anything wrong|something wrong|problems?|ostrzezen\w*|alarm\w*|alert\w*|problem\w*)\b"),
    ("lights", r"\b(lights?|lamps?|swiatl\w*|swiecic?\w*|lamp\w*)\b"),
    ("internet", r"\b(internet\w*|online|wifi|starlink|network|connection|connected|polaczeni\w*|siec\w?)\b"),
    ("trips", r"\b(trips?|next stop|next stay|where (are|do) we go\w*|where to next|going next|reservations?|campgrounds?|upcoming|"
              r"stays?|staying|check ?out|(when|what time) (do|are) we (leav\w+|arriv\w+)|podroz\w*|wyjazd\w*|wyjezdza\w*|rezerwacj\w*|"
              r"nastepn\w*|dokad|kemping\w*)\b"),
    ("location", r"\b(where are we|where am i|where is (the )?(rv|camper|trailer)|locat\w+|(what|which) (town|city|state|county|campground)|"
                 r"gdzie (my )?jest\w*|lokalizacj\w*|(jakie|jakim) miast\w*)\b"),
    ("maintenance", r"\b(maintenance|service|servicing|overdue|oil change|to do|chores|(when|next|last)\b.*\b(oil|tires?|filters?|brakes?|coolant|bearings?|inspection|registration|roof)\b.*|wymian\w* (oleju|filtr\w*|opon)|serwis\w*|przeglad\w*|konserwacj\w*)\b"),
    ("rig", "|".join(f"(?:{rx.pattern})" for _, rx in _RIG)),
    ("status", r"\b(status|report|how (is )?everything|everything (ok|okay|alright|fine|good)|"
               r"how (is|are) (the )?(rv|camper|trailer|systems?|things)|how are we doing|raport\w*|stan kampera|co slychac|wszystko (w porzadku|ok|dobrze))\b"),
    ("help", r"\b(what can you do|what can i ask|help|co potrafisz|co umiesz|pomoc|pomoz)\b"),
    ("who", r"\b(who are you|what are you|your name|kim jestes|jak sie nazywasz)\b"),
    ("thanks", r"\b(thanks|thank you|good job|dzieki|dziekuje)\b"),
    ("hello", r"\b(hello|hi|hey|good (morning|afternoon|evening)|czesc|hej|dzien dobry|dobry wieczor|witaj)\b"),
)]

# Asking for something to be done, not known. "Are the lights turned on?" is a question.
_CONTROL = re.compile(
    r"\b(turn|switch|shut)\b(?=.*\b(on|off|down|up)\b)|\b(dim|unlock|brighten)\b"
    r"|^(please |can you |could you |would you |will you |atlas |hey |now )*(open|close|start|stop|set|lock|run|extend|retract|activate|play|"
    r"raise|lower|empty|dump)\b"
    r"|^(please |can you |could you |would you |will you |atlas |hey |now )*(bring|roll|pull|take|put|move|stow)\b.*\b(awnings?|slides?)\b"
    r"|\b(wlacz|wylacz|zgas|zapal|otworz|zamknij|ustaw|uruchom|zatrzymaj|odpal|wysun|wsun)\b")
_ROUTE = re.compile(r"\b(route|drive|on the road|along the (way|road)|on the way|(for|during) (the|our|todays|tomorrows) trip|tras\w*|drodze|drog[aei])\b")  # with the weather
_FOLLOW_UP = re.compile(r"^(and|what about|how about|also|then|or|ok and|okay and|a|i|co z|jak z|jak)\b")
_SMALL_TALK = ("help", "who", "thanks", "hello")


def normalize(text: str) -> str:
    """Lower case, no accents or punctuation, one spelling for the words that have several."""
    t = unicodedata.normalize("NFKD", text.lower().replace("ł", "l"))
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"['’]s\b", " ", t)
    t = re.sub(r"['’]", "", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    t = re.sub(r"\bgrey\b", "gray", t)
    t = re.sub(r"\b(great|grade|grey|gray) (?=(water )?(tanks?|holding)\b)", "gray ", t)  # how speech recognition may hear it
    t = re.sub(r"\bfreshwater\b", "fresh water", t)
    t = re.sub(r"\bwi fi\b", "wifi", t)
    t = re.sub(r"\bbunk (room|house)\b", "bunkroom", t)
    t = re.sub(r"\bbath room\b", "bathroom", t)
    t = re.sub(r"\bbed room\b", "bedroom", t)
    return " ".join(t.split())


def area_words(text: str, known: set[str] = frozenset()) -> tuple[str, ...]:
    """The words in a question or an equipment name that say where or which one, in their common spelling."""
    out = []
    for w in normalize(text).split():
        w = _SAME.get(w, w)
        if w not in _AREAS and w not in known:
            w = next((en for pl, en in _PL_AREAS.items() if w.startswith((pl, "w" + pl))), "")  # "wsypialni": heard as one word
        if w and w not in out:
            out.append(w)
    return tuple(out)


def vocabulary(names: list[str]) -> set[str]:
    """Words from this RV's own equipment names, so a room nobody thought of here is recognised too."""
    out = set()
    for n in names:
        for w in normalize(n).split():
            w = _SAME.get(w, w)
            if len(w) > 2 and not w.isdigit() and w not in _GENERIC and w not in _NUMBERS and w not in _DAYS:
                out.add(w)
    return out - _COMMON_QUESTION_WORDS


_COMMON_QUESTION_WORDS = set("""what whats how much many are the is any all our left right much have there does current currently
right now tell show give about which and main new old big small""".split())


def understand(text: str, last: list[Intent] | None = None, names: list[str] | None = None) -> list[Intent]:
    """The topics of a question, or an empty list. last: the topics of the question before, names: equipment names."""
    t = normalize(text)
    if not t:
        return []
    from . import stairs  # the one thing Atlas may operate

    if s := stairs.request(t, text):
        return [s]
    if _CONTROL.search(t) and not re.match(r"open (doors|hatches|windows)\b", t):
        return [Intent("control")]
    words = t.split()
    area = area_words(t, vocabulary(names or []))
    when = next((_DAYS[w] for w in words if w in _DAYS), None)
    number = next((int(w) if w.isdigit() else _NUMBERS[w] for w in words if (w.isdigit() and 0 < int(w) < 10) or w in _NUMBERS), None)
    found: dict[str, int] = {}
    for kind, rx in _RULES:
        if m := rx.search(t):
            found[kind] = m.start()
    _settle(found, t, area)
    follow = bool(last) and len(words) <= FOLLOW_UP_WORDS
    if follow and number and list(found) == ["tanks"] and last[0].kind in ("gray_tanks", "black_tanks"):
        found = {}  # "and tank two?"
    if not found and follow:
        return _continue(last, t, area, number, when)
    kinds = sorted(found, key=lambda k: found[k])
    if len(kinds) > 1:  # "Hi Atlas, how much propane do we have?"
        kinds = [k for k in kinds if k not in _SMALL_TALK] or kinds[:1]
    if follow and not area and _FOLLOW_UP.match(t) and kinds and kinds[0] in ("temperature", "humidity") and last[0].kind in ("temperature", "humidity"):
        area = last[0].area  # "And the humidity?" is about the same room
    numbered = ("gray_tanks", "black_tanks")
    side = tuple(x for x, rx in (("front", r"\bfront\b|\bprzedni\w*"), ("rear", r"\b(rear|back)\b(?! in\b)|\btyln\w*")) if re.search(rx, t))
    if "rig" in kinds:
        side += tuple(x for x, rx in (("truck", _TRUCK), ("trailer", _RV)) if re.search(rf"\b{rx}\b", t))
        side += tuple(x for x, w in (("front", "steer"), ("rear", "drive")) if x not in side and re.search(rf"\b{w}\b", t))
    truck = ("truck",) if "maintenance" in kinds and re.search(rf"\b{_TRUCK}\b", t) else ()
    return [Intent(k, side if k in ("awnings", "rig") else truck if k == "maintenance" and truck else area if k not in ("status", "alerts", "internet", "location", *_SMALL_TALK) else (),
                   number if k in numbered else None, when if k in ("weather", "temperature") else None, _detail(k, t)) for k in kinds[:MAX_TOPICS]]


def _settle(found: dict[str, int], t: str, area: tuple[str, ...]) -> None:
    """When one word belongs to several topics, keep the one that was meant."""
    waste = {"gray_tanks", "black_tanks"} & found.keys()
    if waste or "leaks" in found:
        if not re.search(r"\b(fresh|swiez\w*|czyst\w*|drinking)\b", t):
            found.pop("fresh_water", None)  # "gray water", "water leak"
    if waste or {"fresh_water", "propane"} & found.keys():
        if not re.search(r"\b(all|other|every|wszystk\w*)\b.*\b(tanks|zbiornik\w*)\b", t):
            found.pop("tanks", None)  # "propane tank"
    if waste and "lights" in found:
        for k in waste:
            found.pop(k)
    if "fresh_water" in found and "temperature" in found and re.search(r"\b(hot|warm|cold|ciepl\w*|zimn\w*) (water|wod\w*)\b", t):
        found.pop("temperature")
    if "weather" in found:
        found.pop("temperature", None)  # "is it cold and rainy": the weather answers both
        if re.search(r"\blight (rain|snow)\b", t):
            found.pop("lights", None)
        if _ROUTE.search(t):
            found.pop("trips", None)
    if "temperature" in found and "weather" not in found and re.search(r"\b(tomorrow|jutro|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", t):
        found["weather"] = found.pop("temperature")  # only a forecast knows
    if "trips" in found:
        found.pop("location", None)
    if "leaks" in found or "lights" in found:
        found.pop("doors", None) if not re.search(r"\b(doors?|hatch\w*|windows?|drzwi|okn\w*|klap\w*)\b", t) else None
    if "shore" in found and re.search(r"\b(shore|plugged|pedestal|on battery power)\b", t):
        found.pop("battery", None)
        if "internet" in found and re.search(r"\bconnect\w+", t) and not re.search(r"\b(internet\w*|online|wifi|starlink|network)\b", t):
            found.pop("internet")  # "is shore power connected"
    if "awnings" in found:
        if "lights" in found:
            found.pop("awnings")  # the awning light
        else:
            for k in ("weather", "doors", "trips", "status", "maintenance"):
                found.pop(k, None)  # the answer about the awnings looks at the weather too
    if "departure" in found:
        for k in ("trips", "status", "awnings"):
            found.pop(k, None)
    if "rig" in found:
        if "awnings" in found or "maintenance" in found and not re.search(r"\b(pressures?|psi)\b", t):
            found.pop("rig")  # "how long is the awning", "when did we last service the axles"
        else:
            for k in ("fresh_water", "tanks", "trips", "location", "status", "shore", "maintenance", "departure"):
                found.pop(k, None)
    if "maintenance" in found and (job := _detail("maintenance", t)) and job != "job:tire":
        found.pop("fresh_water", None)  # "the water filter"
    others = found.keys() - {"alerts", "status", *_SMALL_TALK}
    if others:
        found.pop("status", None)  # "internet status"
        if "alerts" in found and re.search(r"\b(problems?|problem\w*|wrong)\b", t):
            found.pop("alerts")  # "any problems with the internet"
    elif "alerts" in found:
        found.pop("status", None)


def _detail(kind: str, t: str) -> str | None:
    if kind == "rig":
        return next(k for k, rx in _RIG if rx.search(t))
    if kind == "maintenance":
        return next((f"job:{k}" for k, rx in _JOBS.items() if re.search(rf"\b({rx})\b", t)), None)
    if kind == "battery" and re.search(r"\b(percent\w*|full|charged?|level|left|procent\w*|naladowan\w*)\b", t):
        return "percent"
    if kind == "weather" and _ROUTE.search(t):
        return "route"
    if kind == "weather" and re.search(r"\b(rain\w*|umbrella|deszcz\w*|pada\w*)\b", t):
        return "rain"
    if kind == "weather" and re.search(r"\b(wind\w*|gusts?|wiatr\w*)\b", t):
        return "wind"
    if kind == "weather" and re.search(r"\b(worr\w+|martwic)\b", t):
        return "worry"
    if kind == "awnings":
        if re.search(r"\b(overnight|night|tonight|noc)\b", t):
            return "night"
        if re.search(r"\b(should|recommend|good idea|better|safe|ok|okay|need to|leave|bring|weather|wind\w*|storm\w*)\b", t):
            return "advice"
        if re.search(r"\b(when|last|kiedy)\b", t):
            return "last"
    if kind == "trips" and re.search(r"\b(leav\w+|check ?out|staying|how long|wyjezdza\w*)\b", t):
        return "leave"
    return None


def _continue(last: list[Intent], t: str, area: tuple[str, ...], number: int | None, when: str | None) -> list[Intent]:
    """A follow-up without a topic of its own: same question, other room, tank or day."""
    prev = last[0]
    if prev.kind == "awnings" and (m := re.search(r"\b(front|rear|back)\b", t)):
        return [Intent("awnings", ("front" if m[1] == "front" else "rear",), detail=prev.detail)]
    if prev.kind == "rig":
        subject = tuple(x for x, rx in (("front", "front|steer"), ("rear", "rear|back|drive"), ("truck", _TRUCK), ("trailer", _RV)) if re.search(rf"\b({rx})\b", t))
        swap = {("truck_weight", "trailer"): "trailer_weight", ("trailer_weight", "truck"): "truck_weight"}
        return [Intent("rig", subject, detail=swap.get((prev.detail, subject[-1]), prev.detail))] if subject else []
    if when and prev.kind in ("weather", "temperature"):
        return [Intent("weather", when=when, detail=prev.detail if prev.kind == "weather" else None)]
    if number and prev.kind in ("gray_tanks", "black_tanks"):
        return [Intent(prev.kind, number=number)]
    if area:
        if "outside" in area and prev.kind == "weather":
            return [Intent("weather")]
        if prev.kind in ("temperature", "humidity", "lights", "doors", "leaks", "propane"):
            return [Intent(prev.kind, area)]
        return []
    if prev.kind == "propane" and re.search(r"\bother\b|\bdrug\w*", t):
        other = {"driver": "passenger", "passenger": "driver"}
        return [Intent("propane", tuple(other[a] for a in prev.area if a in other))]
    return []
