"""The events Atlas has words for, and how an alert is recognised as one of them.

An EventSpec says which placeholders a template for that event may use. RVCC fills them in from current
readings (facts.py); a template that needs a value nobody knows right now is simply not used.

An alert that fits none of them still gets an event type of its own (for example "starlink.thermal_throttle").
It borrows its parent's templates until it has some itself.
"""

import re
from dataclasses import dataclass, field

CATEGORIES = {
    "tanks": "Water and waste tanks", "propane": "Propane", "power": "Power", "internet": "Internet and Wi-Fi",
    "doors": "Doors and hatches", "sensors": "Sensors and climate", "weather": "Weather", "maintenance": "Maintenance",
    "system": "RV systems", "awnings": "Awnings and wind", "greetings": "Greetings", "presence": "Leaving and coming home", "family": "Family messages", "answers": "Conversation",
    "general": "Everything else",
}

# Allowed in every template. Only filled in while the reading is current.
COMMON: dict[str, tuple[str, str]] = {
    "time_of_day": ("morning, afternoon, evening or night", "morning"),
    "outdoor_temperature": ("outdoor temperature, for example 'forty-one degrees'", "forty-one degrees"),
    "indoor_temperature": ("indoor temperature, for example 'seventy degrees'", "seventy degrees"),
}
DURATION = {"alert_duration": ("how long the problem lasted, for example 'twenty minutes'", "twenty minutes")}


@dataclass(frozen=True)
class EventSpec:
    id: str
    category: str
    label: str
    severity: str  # info, warning or recovery: what the wording is for
    about: str  # what happened, in neutral words (also what OpenAI is told)
    placeholders: dict[str, tuple[str, str]] = field(default_factory=dict)  # name -> (meaning, example)
    required: tuple[str, ...] = ()  # every template must contain these
    recovery: str = "notice.recovery"  # the event when it is over

    def allowed(self) -> dict[str, tuple[str, str]]:
        return {**self.placeholders, **COMMON}

    def samples(self) -> dict[str, str]:
        return {k: v[1] for k, v in self.allowed().items()}


def _tank(example: str) -> dict:
    return {"tank": ("which tank", example),
            "level": ("how full, a share such as 'two thirds' or 'forty percent' (write: {level} full)", "two thirds"),
            "percent": ("how full, for example 'sixty-six percent' (write: {percent} full)", "sixty-six percent"),
            "remaining": ("the share still free, such as 'one third'", "one third")}


_STATE = {"state": ("the level now, for example 'empty' or 'one third full'", "empty")}
_PROPANE = {"tank": ("which propane tank", "driver side tank"), "percent": ("how full, for example 'eighteen percent'", "eighteen percent")}
_SENSOR = {"sensor": ("which sensor", "hallway sensor")}
_MESSAGE = {"message": ("the alert in plain words, one or two sentences", "Something needs a look")}
_NAMES = {"names": ("who is addressed, for example 'Oliver. Owen.' (write it as its own sentence)", "Oliver. Owen")}

_PERSON = {"person": ("who is addressed. Use it only at the very start: '{person}, ...'", "Lukas")}
_GALLONS = {"gallons": ("how much water, with its unit, for example 'twelve gallons'", "twelve gallons")}
_RUNNING = {**_GALLONS, "duration": ("how long the water has been running, for example 'ten minutes'", "ten minutes"), **_PERSON}

_AWNINGS = {"awnings": ("which ones, for example 'both awnings' or 'the front awning'", "both awnings"),
            "are": ("are or is, matching {awnings}", "are"), "appear": ("appear or appears, matching {awnings}", "appear"),
            "them": ("them or it", "them"), "their": ("their or its", "their"), **_PERSON}
_SPEED = {"speed": ("wind speed with its unit, for example 'thirty miles per hour'", "thirty miles per hour")}
_WHEN = {"when": ("when it is expected, for example 'this afternoon'", "this afternoon")}

_ALL = [
    # ---- tanks
    EventSpec("tank.grey.approaching", "tanks", "Grey tank filling up", "warning",
              "A grey (sink and shower) waste water tank is getting full.", _tank("grey tank one"), ("tank",), "tank.recovered"),
    EventSpec("tank.black.approaching", "tanks", "Black tank filling up", "warning",
              "A black (toilet) waste tank is getting full and must be emptied soon.", _tank("black tank one"), ("tank",), "tank.recovered"),
    EventSpec("tank.fresh.low", "tanks", "Fresh water low", "warning",
              "The fresh water tank is getting low.", _tank("fresh water"), (), "tank.fresh.recovered"),
    EventSpec("tank.recovered", "tanks", "Waste tank fine again", "recovery",
              "The warning about a waste water tank is over.", {**_tank("grey tank one"), **_STATE, **DURATION}, ("tank",)),
    EventSpec("tank.fresh.recovered", "tanks", "Fresh water fine again", "recovery",
              "The warning about low fresh water is over.",
              {**_tank("fresh water"), "state": ("the level now", "full"), **DURATION}),
    # ---- water meter: water coming in. It can miss small flows, so nothing here speaks of leaks.
    EventSpec("water.flow", "tanks", "Water running for long", "warning",
              "Water has been running into the RV without a break for a while. Maybe somebody is using it, maybe a tap was left open.",
              _RUNNING, (), "water.stopped"),
    EventSpec("water.overnight", "tanks", "Water running at night", "warning",
              "Water has been running for a few minutes in the middle of the night, when people normally sleep.", _RUNNING, (), "water.stopped"),
    EventSpec("water.stopped", "tanks", "Water stopped", "recovery",
              "The warning about running water is over.", {**_RUNNING, **DURATION}),
    EventSpec("water.session", "tanks", "Much water in one go", "warning",
              "A lot of water was used in one go, without a pause.", _RUNNING, (), "water.over"),
    EventSpec("water.daily", "tanks", "Much water today", "warning",
              "The household used more water today than the limit it set for a day.", {**_GALLONS, **_PERSON}, (), "water.over"),
    EventSpec("water.unusual", "tanks", "More water than usual today", "warning",
              "Clearly more water was used today than on an average day.", {**_GALLONS, **_PERSON}, (), "water.over"),
    EventSpec("water.over", "tanks", "Water notice over", "recovery", "An earlier notice about water use no longer applies.", dict(DURATION)),
    EventSpec("water.battery", "tanks", "Water meter battery low", "warning", "The batteries of the water flow meter are low.", {}, (),
              "water.meter_back"),
    EventSpec("water.offline", "tanks", "Water meter disconnected", "warning",
              "The water flow meter stopped reporting, so water use is not visible right now.", {}, (), "water.meter_back"),
    EventSpec("water.meter_back", "tanks", "Water meter fine again", "recovery", "The problem with the water flow meter is over.", dict(DURATION)),
    EventSpec("water.fill_full", "tanks", "Freshwater tank full, water running", "warning",
              "The freshwater tank has reached the level it was to be filled to, and water is still running into it. Somebody has to close the water.",
              {"percent": ("the level reached, for example 'one hundred percent'", "one hundred percent"), **_GALLONS, **_PERSON}, (), "water.over"),
    EventSpec("water.high", "tanks", "Very high water flow", "warning",
              "Water runs into the RV much faster than usual, as with a burst hose or an open connection.", dict(_PERSON), (), "water.stopped"),
    EventSpec("water.cycles", "tanks", "Water starts and stops", "warning",
              "Water starts and stops again and again for a moment, as with a toilet valve that does not close.", dict(_PERSON), (), "water.over"),
    EventSpec("water.slow", "tanks", "Water never quite stops", "warning",
              "A little water ran in every hour of the day. Maybe something drips. It is only a possibility, never call it certain.",
              dict(_PERSON), (), "water.over"),
    EventSpec("water.lost", "tanks", "Water meter lost while water ran", "warning",
              "Contact with the water flow meter was lost while water was running, so nobody knows whether it stopped.", dict(_PERSON), (), "water.meter_back"),
    EventSpec("water.fill_lost", "tanks", "Water meter lost during a fill", "warning",
              "Contact with the water flow meter was lost while the freshwater tank is being filled. Somebody has to check the tank and close the water.",
              dict(_PERSON), (), "water.meter_back"),
    EventSpec("water.fill_started", "tanks", "Freshwater fill started", "info",
              "Somebody starts filling the freshwater tank. Atlas counts the water, a person holds the hose.",
              {"gallons": ("how much is needed, for example 'fifty gallons'", "fifty gallons"), **_PERSON}),
    EventSpec("water.fill_flowing", "tanks", "Freshwater fill: water flows", "info", "Water has begun to flow into the freshwater tank.",
              {"minutes": ("the time left, for example 'twenty minutes'", "twenty minutes"), **_PERSON}),
    EventSpec("water.fill_level", "tanks", "Freshwater fill: on the way", "info",
              "Filling the freshwater tank goes well and a certain part of the planned water is in.",
              {"percent": ("the share of the planned water that is in, for example 'seventy-five percent' (it is not the tank's level)", "seventy-five percent"),
               **_GALLONS, "minutes": ("the time left, for example 'five minutes'", "five minutes"), **_PERSON}, ("percent",)),
    EventSpec("water.fill_nearly", "tanks", "Freshwater fill: nearly done", "warning",
              "Filling the freshwater tank is nearly done. Somebody should walk back to the tap now.",
              {"percent": ("the share of the planned water that is in, for example 'ninety percent' (it is not the tank's level)", "ninety percent"),
               "minutes": ("the time left, for example 'two minutes'", "two minutes"), **_PERSON}),
    EventSpec("water.fill_unsure", "tanks", "Freshwater fill: maybe almost full", "warning",
              "The tank sensor is coarse, and the freshwater tank may be almost full already. Somebody should watch it.", dict(_PERSON)),
    EventSpec("water.fill_stopped", "tanks", "Freshwater fill: water stopped", "warning",
              "The water stopped before the freshwater tank had what it was to get.", {**_GALLONS, **_PERSON}),
    EventSpec("water.fill_complete", "tanks", "Freshwater fill complete", "info", "Filling the freshwater tank is finished.",
              {"gallons": ("how much was added, for example 'fifty gallons'", "fifty gallons"),
               "minutes": ("how long the water ran, for example 'eighteen minutes'", "eighteen minutes"), **_PERSON}),
    # ---- awnings. RVCC cannot move them: a person does. Positions are estimates, so they "appear" to be out.
    EventSpec("awning.forecast", "awnings", "Awnings out, wind is forecast", "warning",
              "Strong wind or gusts are forecast for later, and an awning appears to be out. Somebody should bring it in in good time.",
              {**_AWNINGS, **_SPEED, **_WHEN}, ("awnings",), "awning.clear"),
    EventSpec("awning.wind", "awnings", "Awnings out, wind picks up", "warning",
              "The wind is picking up right now, and an awning appears to be out. Somebody should bring it in.",
              {**_AWNINGS, **_SPEED}, ("awnings",), "awning.clear"),
    EventSpec("awning.storm", "awnings", "Awnings out, thunderstorm forecast", "warning",
              "A thunderstorm is forecast for this area, and an awning appears to be out. Nobody knows its distance or when exactly it arrives.",
              {**_AWNINGS, **_WHEN}, ("awnings",), "awning.clear"),
    EventSpec("awning.official", "awnings", "Awnings out, official weather alert", "warning",
              "The weather service has an alert about wind or storms for this area, and an awning appears to be out.",
              {**_AWNINGS, **_WHEN, "warning": ("the official name", "Wind Advisory")}, ("awnings", "warning"), "awning.clear"),
    EventSpec("awning.rain", "awnings", "Awnings out, heavy rain forecast", "warning",
              "Heavy rain is forecast, and an awning appears to be out. Water can collect on the fabric.", {**_AWNINGS, **_WHEN}, ("awnings",), "awning.clear"),
    EventSpec("awning.unknown", "awnings", "Awning position not known, bad weather", "warning",
              "Wind or a storm is coming, and nobody knows for sure where an awning is. Somebody should go and look.",
              {**_AWNINGS, **_SPEED, **_WHEN}, ("awnings",), "awning.clear"),
    EventSpec("awning.mixed", "awnings", "Awnings: one out, one not known", "warning",
              "Weather is coming. One awning appears to be out, and the position of the other one is not certain.",
              {**_AWNINGS, "message": ("the whole situation in plain words", "Wind gusts are forecast. The front awning appears to be out")}, ("message",), "awning.clear"),
    EventSpec("awning.clear", "awnings", "Awnings: weather improved", "recovery",
              "The wind or storm warning for the awnings is over. Somebody should still look outside before extending them again.",
              {**_AWNINGS, **DURATION}),
    EventSpec("awning.contact", "awnings", "Awning monitoring interrupted", "warning",
              "The awnings' motor status has not been readable for a while, so a movement could go unnoticed.", dict(_PERSON), (), "awning.contact_back"),
    EventSpec("awning.contact_back", "awnings", "Awning monitoring back", "recovery",
              "The awnings' motor status can be read again. Whether they moved in between is not known.", {**_PERSON, **DURATION}),
    EventSpec("awning.no_weather", "awnings", "Awnings out, no weather data", "warning",
              "An awning may be out and there is no current weather information, so wind warnings are not possible right now.", dict(_PERSON), (), "awning.weather_back"),
    EventSpec("awning.weather_back", "awnings", "Weather data back", "recovery", "Weather information for the awnings is available again.", {**_PERSON, **DURATION}),
    # ---- propane
    EventSpec("propane.low", "propane", "Propane low", "warning", "A propane tank is getting low.", _PROPANE, ("tank",),
              "propane.recovered"),
    EventSpec("propane.recovered", "propane", "Propane fine again", "recovery", "A propane tank is no longer low.",
              {**_PROPANE, "percent": ("how full now", "ninety-five percent"), **DURATION}, ("tank",)),
    EventSpec("propane.sensor", "propane", "Propane sensor silent", "warning",
              "The sensor of a propane tank stopped reporting, so its level is unknown.", {"tank": _PROPANE["tank"]}, ("tank",),
              "propane.sensor_back"),
    EventSpec("propane.sensor_back", "propane", "Propane sensor back", "recovery",
              "The sensor of a propane tank reports again.", {**_PROPANE, **DURATION}, ("tank",)),
    EventSpec("propane.sensor_battery", "propane", "Propane sensor battery low", "warning",
              "The small battery in a propane tank sensor is low.", {"tank": _PROPANE["tank"]}, ("tank",)),
    # ---- power
    EventSpec("power.shore_lost", "power", "Shore power lost", "warning",
              "External (shore) power to the RV stopped. The RV now runs on its batteries.", {}, (), "power.shore_restored"),
    EventSpec("power.shore_restored", "power", "Shore power restored", "recovery",
              "External (shore) power to the RV is back.", dict(DURATION)),
    # ---- internet
    EventSpec("internet.offline", "internet", "Internet disconnected", "warning",
              "The RV has no internet connection.", {}, (), "internet.restored"),
    EventSpec("internet.restored", "internet", "Internet restored", "recovery", "The internet connection is back.", dict(DURATION)),
    EventSpec("internet.backup", "internet", "Using backup internet", "info",
              "The main internet connection failed and a backup connection took over.",
              {"provider": ("the connection in use now", "Verizon")}, (), "internet.primary_back"),
    EventSpec("internet.primary_back", "internet", "Main internet back", "recovery",
              "The main internet connection works again and the backup is no longer needed.",
              {"provider": ("the connection in use now", "Starlink"), **DURATION}),
    EventSpec("internet.plan", "internet", "Data plan nearly used", "warning",
              "A large part of a monthly internet data plan is used.",
              {"provider": ("which plan", "Verizon"), "percent": ("how much of it is used", "eighty percent")}, ("percent",)),
    EventSpec("internet.heavy_use", "internet", "Heavy internet use today", "warning",
              "Much more internet data than usual was used today.",
              {"amount": ("how much today, for example 'forty gigabytes'", "forty gigabytes")}),
    EventSpec("wifi.ap_offline", "internet", "Wi-Fi access point offline", "warning",
              "One of the RV's Wi-Fi access points stopped responding.",
              {"device": ("which access point", "bunkhouse access point")}, ("device",), "wifi.ap_back"),
    EventSpec("wifi.ap_back", "internet", "Wi-Fi access point back", "recovery", "A Wi-Fi access point works again.",
              {"device": ("which access point", "bunkhouse access point"), **DURATION}, ("device",)),
    EventSpec("starlink.problem", "internet", "Starlink reports a problem", "warning",
              "The Starlink satellite dish reports a problem.", {"problem": ("the problem in a few words", "motors stuck")},
              ("problem",), "starlink.ok"),
    EventSpec("starlink.ok", "internet", "Starlink fine again", "recovery", "The satellite dish no longer reports a problem.",
              dict(DURATION)),
    EventSpec("starlink.update", "internet", "Starlink update ready", "info",
              "The satellite dish has a software update ready. It will install it by itself and restart briefly.", {}, (), "starlink.ok"),
    # ---- doors
    EventSpec("door.open", "doors", "Door or hatch left open", "warning", "A door or storage hatch has been open for a while.",
              {"door": ("which door or hatch", "storage hatch"), "duration": ("how long it has been open", "thirty minutes")},
              ("door",), "door.closed"),
    EventSpec("door.closed", "doors", "Door or hatch closed", "recovery", "A door or hatch that was left open is closed.",
              {"door": ("which door or hatch", "storage hatch"), **DURATION}, ("door",)),
    # ---- sensors and climate
    EventSpec("sensor.offline", "sensors", "Sensor offline", "warning",
              "A sensor stopped reporting, so the place it watches cannot be checked.", _SENSOR, ("sensor",), "sensor.back"),
    EventSpec("sensor.back", "sensors", "Sensor back", "recovery", "A sensor that was silent reports again.",
              {**_SENSOR, **DURATION}, ("sensor",)),
    EventSpec("sensor.battery", "sensors", "Sensor battery low", "warning", "The battery of a small sensor is low.",
              {**_SENSOR, "percent": ("battery level", "twelve percent")}, ("sensor",)),
    EventSpec("climate.hot", "sensors", "Too warm", "warning", "A room or compartment is too warm.",
              {"place": ("where", "living room"), "temperature": ("the temperature now", "eighty-eight degrees")}, ("place",), "climate.ok"),
    EventSpec("climate.cold", "sensors", "Too cold", "warning", "A room or compartment is too cold.",
              {"place": ("where", "basement"), "temperature": ("the temperature now", "thirty-six degrees")}, ("place",), "climate.ok"),
    EventSpec("climate.humid", "sensors", "Too humid", "warning", "The air somewhere in the RV is too humid.",
              {"place": ("where", "bathroom"), "humidity": ("the humidity now", "seventy-five percent")}, ("place",), "climate.ok"),
    EventSpec("climate.dry", "sensors", "Too dry", "warning", "The air somewhere in the RV is too dry.",
              {"place": ("where", "bedroom"), "humidity": ("the humidity now", "twenty percent")}, ("place",), "climate.ok"),
    EventSpec("climate.ok", "sensors", "Climate fine again", "recovery",
              "Temperature or humidity somewhere is back in the normal range.", {"place": ("where", "living room"), **DURATION}, ("place",)),
    EventSpec("leak.over", "sensors", "Leak sensor dry again", "recovery",
              "A water leak sensor reports dry again. Someone should still look at the spot.",
              {"place": ("where, with its preposition, for example 'under the kitchen sink'", "under the kitchen sink"), **DURATION},
              ("place",)),
    # ---- weather
    EventSpec("weather.warning", "weather", "Weather warning", "warning",
              "The weather service issued a warning for this area.", {"warning": ("the official name", "Wind Advisory")}, ("warning",),
              "weather.over"),
    EventSpec("weather.over", "weather", "Weather warning over", "recovery", "A weather warning for this area has ended.",
              {"warning": ("the official name", "Wind Advisory"), **DURATION}, ("warning",)),
    # ---- maintenance
    EventSpec("maintenance.due", "maintenance", "Maintenance due soon", "info", "A maintenance job is due soon.",
              {"job": ("the job", "Check tire pressure")}, ("job",)),
    EventSpec("maintenance.overdue", "maintenance", "Maintenance overdue", "warning", "A maintenance job is overdue.",
              {"job": ("the job", "Check tire pressure")}, ("job",)),
    # ---- systems
    EventSpec("system.hub", "system", "Smart home connection lost", "warning",
              "The connection to the RV's smart home system is lost. Many readings and controls do not work until it is back.",
              {}, (), "system.hub_back"),
    EventSpec("system.hub_back", "system", "Smart home connection back", "recovery",
              "The connection to the RV's smart home system works again.", dict(DURATION)),
    EventSpec("system.controls", "system", "RV control system offline", "warning",
              "The RV's own control system for tanks and lights does not respond.", {}, (), "system.controls_back"),
    EventSpec("system.controls_back", "system", "RV control system back", "recovery",
              "The RV's own control system for tanks and lights responds again.", dict(DURATION)),
    EventSpec("camera.battery", "system", "Camera battery low", "warning", "The batteries of a camera are low.",
              {"camera": ("which camera", "front door camera")}, ("camera",)),
    EventSpec("camera.offline", "system", "Cameras offline", "warning",
              "The base station of the security cameras is offline.", {}),
    # ---- greetings
    EventSpec("greeting.morning", "greetings", "Good morning", "info", "A short good morning for the whole family.", {}),
    # ---- family messages
    EventSpec("family.dinner", "family", "Dinner is ready", "info", "Calls people to the table. Dinner is ready.", _NAMES, ("names",)),
    EventSpec("family.leaving", "family", "Time to leave", "info", "Tells people that it is time to leave.", _NAMES, ("names",)),
    EventSpec("family.bedtime", "family", "Bedtime", "info", "Tells people that it is time for bed.", _NAMES, ("names",)),
    EventSpec("family.wake_up", "family", "Time to get up", "info", "Tells people that it is time to get up.", _NAMES, ("names",)),
    EventSpec("family.come_here", "family", "Come here, please", "info", "Asks people to come to whoever sent the message.", _NAMES, ("names",)),
    # ---- anything else
    # ---- leaving and coming home
    EventSpec("presence.departure", "presence", "Left behind", "warning", "Everybody has left the RV and something needs attention.",
              {"found": ("what needs attention, in complete sentences", "The front awning is still extended. Shore power is off."), **_PERSON}, ("found",)),
    EventSpec("presence.departure_ok", "presence", "Left, and all is well", "info", "Everybody has left the RV and nothing needs attention.", {**_PERSON}),
    EventSpec("presence.welcome", "presence", "Welcome back, with news", "info", "The family is back. Says what happened meanwhile.",
              {"news": ("what happened, in complete sentences", "Shore power dropped for six minutes while you were away. It is back now."), **_PERSON}, ("news",)),
    EventSpec("presence.welcome_quiet", "presence", "Welcome back, nothing happened", "info", "The family is back and nothing happened meanwhile.", {**_PERSON}),
    EventSpec("notice.info", "general", "Other notices", "info", "A notice from the RV.", _MESSAGE, ("message",)),
    EventSpec("notice.warning", "general", "Other warnings", "warning", "A warning from the RV.", _MESSAGE, ("message",)),
    EventSpec("notice.recovery", "general", "Other problems solved", "recovery", "A problem is over.",
              {"message": ("the problem that is over", "Something needs a look"), **DURATION}, ("message",)),
    # ---- talking to Atlas (chat.py). Remarks follow an answer; the last six are answers themselves.
    EventSpec("answer.good", "answers", "Remark: all is well", "info", "Follows an answer that is good news. States no reading.", {}),
    EventSpec("answer.attention", "answers", "Remark: needs attention", "warning", "Follows an answer about something that needs attention.", {}),
    EventSpec("answer.fresh_good", "answers", "Remark: plenty of fresh water", "info", "Follows an answer: plenty of fresh water.", {}),
    EventSpec("answer.fresh_low", "answers", "Remark: fresh water low", "warning", "Follows an answer: fresh water is low.", {}),
    EventSpec("answer.propane_good", "answers", "Remark: plenty of propane", "info", "Follows an answer: plenty of propane.", {}),
    EventSpec("answer.propane_low", "answers", "Remark: propane low", "warning", "Follows an answer: a propane tank is low.", {}),
    EventSpec("answer.room_cooler", "answers", "Remark: this room is cooler", "info", "Follows an answer: this room is cooler than the one before.", {}),
    EventSpec("answer.room_warmer", "answers", "Remark: this room is warmer", "info", "Follows an answer: this room is warmer than the one before.", {}),
    EventSpec("answer.bunk_cooler", "answers", "Remark: the bunk room is cooler", "info", "Follows an answer: the bunk room is cooler than the room before.", {}),
    EventSpec("answer.lights_many", "answers", "Remark: many lights are on", "info", "Follows an answer: many lights are on.", {}),
    EventSpec("answer.stairs", "answers", "Remark: stair lights changed", "info", "Follows Atlas changing the stair lights because somebody asked. States no reading.", {}),
    EventSpec("answer.trip", "answers", "Remark: a trip is coming up", "info", "Follows an answer about the next stay.", {}),
    EventSpec("answer.unknown", "answers", "Question not understood", "info", "Atlas did not understand the question.", {}),
    EventSpec("answer.control", "answers", "Asked to operate something", "info", "Somebody asked Atlas to operate equipment. He can only look, and switch the stair lights.", {}),
    EventSpec("answer.hello", "answers", "Said hello", "info", "Somebody greets Atlas in a conversation.", {}),
    EventSpec("answer.thanks", "answers", "Said thank you", "info", "Somebody thanks Atlas.", {}),
    EventSpec("answer.who", "answers", "Asked who he is", "info", "Somebody asks who Atlas is.", {}),
    EventSpec("answer.help", "answers", "Asked what he can do", "info", "Somebody asks what Atlas knows about.", {}),
    EventSpec("own.message", "general", "Your own words", "info",
              "Adds a word or two around a message that a person wrote, without changing the message.",
              {"message": ("the message, exactly as written", "The laundry is done")}, ("message",)),
]
EVENTS: dict[str, EventSpec] = {e.id: e for e in _ALL}

FAMILY_PLAIN = {"family.dinner": "Dinner is ready.", "family.leaving": "It is time to leave.",
                "family.bedtime": "It is time for bed.", "family.wake_up": "It is time to get up.",
                "family.come_here": "Please come here."}


@dataclass(frozen=True)
class Found:
    """What an alert is. `id` may be an event type of its own; `spec` is the event whose placeholders apply."""

    id: str
    spec: EventSpec
    label: str = ""
    private: bool = False

    @property
    def chain(self) -> list[str]:
        return [self.id] if self.id == self.spec.id else [self.id, self.spec.id]

    @property
    def is_new_type(self) -> bool:
        return self.id != self.spec.id


def _known(event_id: str) -> Found:
    return Found(event_id, EVENTS[event_id])


def spec_for(event_id: str, parent: str | None = None) -> EventSpec | None:
    return EVENTS.get(event_id) or EVENTS.get(parent or "")


_SMART = {"open": "door.open", "offline": "sensor.offline", "battery": "sensor.battery", "temperature_above": "climate.hot",
          "temperature_below": "climate.cold", "humidity_above": "climate.humid", "humidity_below": "climate.dry",
          "leak": "leak.over"}
# Names for event types of their own. Never made from an alert's title, which can hold a device's or person's name.
_LABELS = {"network.device": "One device uses unusually much internet", "network.archive": "Internet usage history not readable",
           "network.sync": "Internet usage import failing", "network.collector": "Internet usage not being collected",
           "email_reports.failed": "An email report could not be sent", "propane.quality": "Propane reading not reliable"}
_AWNING = {"weather": "awning.mixed", "contact": "awning.contact", "no_weather": "awning.no_weather"}
_WATER = {"flow": "water.flow", "overnight": "water.overnight", "session": "water.session", "daily": "water.daily",
          "unusual": "water.unusual", "battery": "water.battery", "offline": "water.offline", "fill_full": "water.fill_full", "fill_long": "water.fill_full",
          "high": "water.high", "cycles": "water.cycles", "slow": "water.slow", "lost": "water.lost", "silent": "water.offline",
          "fill_lost": "water.fill_lost"}
_WORD = re.compile(r"^[a-z][a-z_]{1,40}$")


def identify(key: str, module: str, severity: str, *, title: str = "", recovery: bool = False, tank_type: str | None = None,
             equipment_kind: str | None = None, rule_on_door: bool = False) -> Found:
    """Which event an alert is, from its key (which never holds readings), with the few facts that need a lookup.
    recovery: the event for that alert being over."""
    found = _identify(key, module, severity, title, tank_type, equipment_kind, rule_on_door)
    if not recovery:
        return found
    if found.spec.severity == "recovery":
        return found
    return _known(found.spec.recovery)


def _identify(key, module, severity, title, tank_type, equipment_kind, rule_on_door) -> Found:
    p = (key or "").split(":")
    head, second = p[0], p[1] if len(p) > 1 else ""
    other = EVENTS["notice.info" if severity == "info" else "notice.warning"]
    if head == "compass" and second == "tank" and tank_type in ("fresh", "grey", "black"):
        return _known("tank.fresh.low" if tank_type == "fresh" else f"tank.{tank_type}.approaching")
    if head == "compass" and second == "tank":  # which kind of tank is not known right now
        return Found(other.id, other)
    if key == "compass:gateway":
        return _known("system.controls")
    if head == "propane" and len(p) == 3:
        ev = {"level": "propane.low", "sensor": "propane.sensor", "battery": "propane.sensor_battery"}.get(p[2])
        if ev:
            return _known(ev)
        if _WORD.match(p[2]):
            return Found(f"propane.{p[2]}", other, _LABELS.get(f"propane.{p[2]}") or f"Propane {p[2].replace('_', ' ')}")
    if head == "network":
        ev = {"offline": "internet.offline", "failover": "internet.backup", "plan": "internet.plan",
              "daily": "internet.heavy_use"}.get(second)
        if ev:
            return _known(ev)
    if head == "starlink":
        if second == "install_pending":
            return _known("starlink.update")
        if _WORD.match(second):
            return Found(f"starlink.{second}", EVENTS["starlink.problem"], f"Starlink: {second.replace('_', ' ')}")
    if head == "unifi":
        return _known("wifi.ap_offline")
    if head == "smart" and second in _SMART:
        return _known(_SMART[second])
    if head == "water" and second in _WATER:
        return _known(_WATER[second])
    if head == "awnings" and second in _AWNING:
        return _known(_AWNING[second])
    if head == "homeassistant":
        return _known("system.hub")
    if head == "cameras":
        return _known("camera.battery" if second == "battery" else "camera.offline")
    if head == "weather":
        return _known("weather.warning")
    if head == "maintenance":
        return _known("maintenance.due" if severity == "info" else "maintenance.overdue")
    if head == "equipment":
        if equipment_kind == "door":
            return _known("door.open")
        if equipment_kind == "leak":
            return _known("leak.over")
        return Found(other.id, other)
    if head == "rule":
        if rule_on_door:
            return _known("door.open")
        return Found(f"rule.{second[:8]}", other, title, private=True)
    if head in ("manual", ""):
        return Found(other.id, other)
    # A module's own alert this list doesn't know: its type is the module and the fixed first word of the key.
    if _WORD.match(second) and _WORD.match(module or ""):
        ident = f"{module}.{second}"
        return Found(ident, other, _LABELS.get(ident) or f"{module} {second}".replace("_", " ").capitalize())
    return Found(other.id, other)
