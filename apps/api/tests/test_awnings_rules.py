"""Awnings: the pure rules for position, calibration and weather. No database."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from rvcc.modules.awnings import AwningSettings, accuracy, engine, hardware_position, motor_of, protect, risk, speed
from rvcc.modules.awnings.engine import CLOSING, ESTIMATED, OPENING, STOPPED, UNAVAILABLE, UNCERTAIN, UNKNOWN, VISUAL, Config, Moved, Obs, State
from rvcc.modules.homeassistant import motion_guard

T0 = datetime(2026, 12, 30, 18, 0, tzinfo=UTC)
TZ = ZoneInfo("America/Chicago")  # T0 is noon
CFG = Config(extend_seconds=20, retract_seconds=16)


def at(seconds):
    return T0 + timedelta(seconds=seconds)


class Rig:
    def __init__(self, cfg=CFG, confirmed="retracted"):
        self.cfg, self.st, self.out = cfg, State(), []
        self.see(0, STOPPED)
        if confirmed:
            engine.confirm(self.st, at(0), confirmed, None, "Luke")

    def see(self, seconds, motor, now=None, **kw):
        self.out += engine.step(self.st, Obs(at(now if now is not None else seconds), motor, at(seconds), **kw), self.cfg)

    def run(self, start, seconds, motor):
        self.see(start, motor)
        self.see(start + seconds, STOPPED)

    def view(self, seconds, contact=True):
        return engine.view(self.st, at(seconds), self.cfg, contact=contact)


# ---- position -----------------------------------------------------------------------------------------------------------
def test_the_example_from_the_specification():
    r = Rig()
    assert r.view(1).status == "confirmed_retracted" and r.view(1).position == 0
    r.run(10, 10, OPENING)  # half the extension time
    assert r.st.position == pytest.approx(50) and r.st.confidence == ESTIMATED
    r.run(60, 5, OPENING)  # another quarter
    assert r.st.position == pytest.approx(75)
    r.run(90, 4, CLOSING)  # a quarter of the retraction time, which is shorter
    assert r.st.position == pytest.approx(50)
    v = r.view(100)
    assert (v.status, v.exposure, v.confidence) == ("partial", "out", ESTIMATED)


def test_the_position_moves_while_the_motor_runs():
    r = Rig()
    r.see(10, OPENING)
    assert r.view(14).position == pytest.approx(20) and r.view(14).status == "moving"
    assert r.view(14).exposure == "out"
    assert r.view(100).position == 100  # never past the end


def test_a_change_of_direction_without_a_stop():
    r = Rig()
    r.see(0, OPENING, now=1)
    r.see(10, CLOSING)
    r.see(14, STOPPED)
    moves = [m for m in r.out if isinstance(m, Moved)]
    assert [(m.direction, m.seconds, m.from_position, m.to_position) for m in moves] == [(OPENING, 10, 0, 50), (CLOSING, 4, 50, 25)]


def test_many_short_pushes_add_up():
    r = Rig()
    for n in range(8):
        r.run(10 + n * 5, 0.5, OPENING)
    assert r.st.position == pytest.approx(20)


def test_stopped_is_never_retracted_and_time_is_never_proof():
    r = Rig(confirmed=None)
    assert r.view(1).status == "unknown" and r.view(1).exposure == "unsure"  # stopped, and nobody knows where
    r = Rig(confirmed="extended")
    r.run(10, 17, CLOSING)  # longer than a full retraction
    v = r.view(30)
    assert v.position == 0 and v.confidence == ESTIMATED
    assert v.status == "estimated_retracted" and v.exposure == "probably_in"  # not "confirmed", not "safe"


def test_a_person_can_say_where_it_is():
    r = Rig()
    engine.confirm(r.st, at(5), "custom", 40, "Luke")
    assert r.view(6).status == "partial" and r.view(6).confidence == VISUAL
    engine.confirm(r.st, at(7), "custom", 0, "Luke")  # a guess of 0% is not "fully retracted"
    assert r.view(8).status == "estimated_retracted"
    engine.confirm(r.st, at(9), "unknown", None, "Luke")
    assert r.view(10).status == "unknown" and r.view(10).position is None
    assert r.st.confirmed_at is None


def test_without_a_calibration_a_movement_leaves_it_unknown():
    r = Rig(Config())
    r.see(10, OPENING)
    assert r.view(12).status == "moving" and r.view(12).position is None
    r.see(15, STOPPED)
    v = r.view(16)
    assert (v.confidence, v.reason, v.position) == (UNKNOWN, "not_calibrated", None)


def test_running_far_past_the_end_means_the_estimate_was_wrong():
    r = Rig()
    engine.confirm(r.st, at(1), "custom", 80, "Luke")
    r.run(10, 15, OPENING)  # room for 20%, ran 75%
    assert r.st.confidence == UNCERTAIN and r.st.reason == "ran_past_end"
    r = Rig()
    r.run(10, 22, OPENING)  # holding the switch a little longer is normal
    assert r.st.position == 100 and r.st.confidence == ESTIMATED


def test_estimates_wear_out():
    r = Rig(Config(20, 16, max_moves=3))
    for n in range(3):
        r.run(10 + n * 10, 1, OPENING)
    assert r.st.confidence == UNCERTAIN and r.st.reason == "many_moves"
    engine.confirm(r.st, at(60), "retracted", None, "Luke")
    assert r.st.confidence == VISUAL and r.st.moves == 0


# ---- silence --------------------------------------------------------------------------------------------------------------
def test_contact_lost_while_moving():
    r = Rig()
    r.see(10, OPENING)
    r.see(14, UNAVAILABLE)
    m = [m for m in r.out if isinstance(m, Moved)][0]
    assert m.seconds is None and m.to_position is None and not m.end_known
    assert r.st.confidence == UNKNOWN and r.st.reason == "lost_while_moving"
    r.see(60, STOPPED)
    assert r.view(61).status == "unknown"


def test_contact_lost_while_it_stood_still():
    r = Rig()
    r.see(10, UNAVAILABLE)
    r.see(12, STOPPED)  # two seconds hide nothing that matters
    assert r.st.confidence == VISUAL and r.st.intact
    r.see(20, UNAVAILABLE)
    r.see(20, UNAVAILABLE, now=40)
    assert r.st.confidence == UNCERTAIN  # at once, not only when it comes back
    r.see(60, STOPPED)
    v = r.view(61)
    assert (v.confidence, v.reason, v.exposure) == (UNCERTAIN, "contact_lost", "unsure") and r.st.position == 0
    assert not r.st.intact


def test_a_silence_nobody_wrote_down_still_counts_for_the_screen():
    r = Rig()
    assert r.view(3, contact=False).confidence == VISUAL
    v = r.view(60, contact=False)
    assert v.confidence == UNCERTAIN and v.motor == UNAVAILABLE


def test_a_missed_movement():
    r = Rig()
    r.see(100, STOPPED, missed=True)  # it changed in between, but nobody can say how
    assert r.st.confidence == UNCERTAIN and r.st.reason == "missed" and not r.st.intact


def test_found_already_moving():
    r = Rig(confirmed=None)
    r.st = State()
    r.see(5, OPENING, now=9)
    r.see(12, STOPPED)
    assert r.st.confidence == UNKNOWN and r.st.reason == "start_not_seen"


def test_the_state_survives_a_restart():
    r = Rig()
    r.see(10, OPENING)
    again = State.load(r.st.dump())
    assert again == r.st
    r.st = again
    r.see(20, STOPPED)
    assert r.st.position == pytest.approx(50)
    assert State.load({"position": 3.0, "something_newer": 1}).position == 3.0


# ---- what the integration reports ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("state, raw, swap, motor", [
    ("Opening", "0xC2", False, OPENING), ("Closing", "0xC3", False, CLOSING), ("Stopped", "0xC0", False, STOPPED), ("Stopped", "0x00", False, STOPPED),
    ("Opening", "0xC2", True, CLOSING), ("Opening", "0x99", False, OPENING), ("Stopped", None, False, STOPPED),
    ("Stopped", "0x81", False, "unverified"),  # the integration calls every code it doesn't know "stopped"
    ("unavailable", "0xC0", False, UNAVAILABLE), ("unknown", None, False, UNAVAILABLE), ("closed", None, False, STOPPED), ("open", None, False, STOPPED),
])
def test_motor_states(state, raw, swap, motor):
    assert motor_of(state, {"raw_status": raw} if raw else {}, swap) == motor


def test_a_real_position_is_kept_apart():
    assert hardware_position({"position": 42}) == 42 and hardware_position({"position": 255}) is None and hardware_position({}) is None


# ---- calibration ------------------------------------------------------------------------------------------------------------
def test_travel_times_from_several_cycles():
    m = engine.summarize([20.0, 20.4, 19.9])
    assert (m.seconds, m.samples, m.quality) == (20.0, 3, "high")
    assert engine.summarize([20.0]).quality == "low" and engine.summarize([20.0, 20.5]).quality == "medium"
    assert engine.summarize([20.0, 26.0, 21.0]).quality == "inconsistent"
    assert engine.summarize([]) is None
    r = Rig(Config(20, 16, reliable=False))
    r.run(10, 5, OPENING)
    assert r.st.confidence == UNCERTAIN and r.st.reason == "calibration_varies"


def combine(*runs):
    """seconds, or (seconds, parts), or (seconds, parts, choice). Ids are "0", "1"..."""
    return engine.combine([engine.Sample(str(i), *(r if isinstance(r, tuple) else (r,))) for i, r in enumerate(runs)])


def test_continuous_runs_come_before_interrupted_ones():
    c = combine((29.04, 2), 23.91)  # Luke's rear awning, 2026-12-30
    assert (c.seconds, c.samples, c.quality, c.consistency, c.method, c.used) == (23.91, 1, "low", "unknown", "single", ["1"])
    assert c.flags == {"0": ["interrupted", "outlier"], "1": []}
    c = combine((24.2, 3), 23.9)  # close to the others: not suspicious, still not used
    assert c.flags["0"] == ["interrupted"] and c.used == ["1"]
    c = combine((24.2, 2), (24.0, 2), (24.1, 2))  # nothing better there
    assert (c.seconds, c.samples, c.quality) == (24.1, 3, "low")


def test_the_middle_of_enough_runs_and_what_is_far_from_it():
    c = combine(23.98, 24.1)
    assert (c.seconds, c.method, c.quality, c.consistency) == (24.04, "average", "medium", "good")
    c = combine(23.9, 24.0, 24.3)
    assert (c.seconds, c.method, c.quality) == (24.0, "median", "high")
    c = combine(23.9, 24.0, 24.3, 29.0)
    assert c.flags["3"] == ["outlier"] and (c.seconds, c.samples, c.quality) == (24.0, 3, "medium")  # one in four was off
    c = combine(20.0, 26.0)  # which one is wrong cannot be told
    assert c.flags == {"0": ["disagree"], "1": ["disagree"]} and (c.samples, c.quality, c.consistency) == (2, "inconsistent", "poor")
    assert combine(20.0, 20.0, 20.0, 20.1).flags["3"] == []  # equal runs do not make a small difference an outlier


def test_a_person_has_the_last_word():
    c = combine((23.9, 1, "exclude"), (24.4, 1))
    assert (c.seconds, c.used, c.flags["0"]) == (24.4, ["1"], ["excluded"])
    c = combine((29.04, 2, "use"), 23.91)
    assert c.used == ["0", "1"] and c.quality == "inconsistent" and "outlier" in c.flags["0"]
    c = combine((24.0, 2, "use"), 23.9, 24.1)
    assert (c.samples, c.quality) == (3, "medium")
    c = combine((23.9, 1, "exclude"))
    assert (c.seconds, c.samples, c.quality) == (None, 0, "none")
    assert combine().seconds is None


def test_the_calibrated_time_never_ends_a_movement():
    """Past the calibrated time the motor still counts as moving, and the end is never called confirmed."""
    r = Rig()
    r.see(5, OPENING)
    v = r.view(5 + 22)
    assert (v.motor, v.status, v.position) == (OPENING, "moving", 100)
    r.see(5 + 22, STOPPED)
    r.run(60, 16, CLOSING)
    assert r.view(80).status == "estimated_retracted" and r.view(80).confidence != VISUAL


def test_the_wizard_adds_up_pushes_and_rejects_what_went_wrong():
    r = Rig()
    w = engine.Wizard("1", "Luke", T0, T0, step="extend")
    r.run(10, 8, OPENING)
    r.run(30, 12, OPENING)
    w.follow(r.st, r.out, at(43))
    assert (w.seconds, w.parts, w.problem) == (20, 2, None)
    r.out.clear()
    r.run(50, 2, CLOSING)
    w.follow(r.st, r.out, at(53))
    assert w.problem == "wrong_direction"
    w.reset("extend", at(60))
    r.out.clear()
    r.see(70, OPENING)
    w.follow(r.st, r.out, at(71))
    assert w.running_since == at(70)
    r.see(75, UNAVAILABLE)
    w.follow(r.st, r.out, at(76))
    assert w.problem == "interrupted"
    assert engine.Wizard.load(w.dump()) == w
    assert w.expired(at(3 * 3600)) and not w.expired(at(600))


# ---- the weather ------------------------------------------------------------------------------------------------------------
S = AwningSettings(address_name="Lukasz")


def weather(gust=5, wind=3, hours=(), **over):
    """gust and wind in mph. hours: (hours from now, gust mph[, more])"""
    return {"wind_kph": wind / risk.KPH, "gust_kph": gust / risk.KPH, "alerts": [], "alerts_ok": True, "hourly": [
        {"at": (T0 + timedelta(hours=h)).isoformat(), "until": (T0 + timedelta(hours=h + 1)).isoformat(), "wind_kph": 5, "gust_kph": g / risk.KPH,
         "rain_mm": 0, "thunder": False, **(more[0] if more else {})} for h, g, *more in (hours or [(n, 5) for n in range(8)])], **over}


def look(w, samples=(), now=T0, observed=T0, **kw):
    return risk.assess(w, observed, protect.limits(S), list(samples), now, **kw)


@pytest.mark.parametrize("gust, wind, level", [(19, 14, 0), (20, 5, 1), (5, 15, 1), (25, 10, 2), (10, 25, 2), (35, 10, 3), (60, 50, 3)])
def test_limits_for_now(gust, wind, level):
    r = look(weather(gust, wind))
    assert r.known and r.level == level
    assert all(x.at is None for x in r.reasons)


def test_the_limits_are_the_owners():
    s = AwningSettings(gust_advisory_mph=30, wind_advisory_mph=25, high_wind_mph=40, severe_wind_mph=50)
    assert risk.assess(weather(28), T0, protect.limits(s), [], T0).level == 0
    with pytest.raises(ValueError):
        AwningSettings(high_wind_mph=10)


def test_a_forecast_is_told_apart_from_now():
    r = look(weather(5, hours=[(0, 5), (1, 10), (3, 32), (4, 38), (9, 90)]))
    assert r.level == 1 and r.main.at == T0 + timedelta(hours=3) and r.main.mph == pytest.approx(38)
    assert r.now is None and r.next_gust_mph == pytest.approx(38)  # nine hours is beyond the look-ahead
    assert look(weather(5, hours=[(1, 32)])).level == 2  # soon


def test_thunderstorms_rain_and_a_quick_change():
    r = look(weather(hours=[(3, 5, {"thunder": True}), (4, 5, {"rain_mm": 12})]))
    assert [(x.kind, x.level) for x in r.reasons] == [("storm", 1), ("rain", 1)]
    assert look(weather(thunder=True)).main.kind == "storm"
    r = look(weather(17), samples=[(T0 - timedelta(minutes=60), 4)])
    assert r.main.kind == "rising"
    assert look(weather(17), samples=[(T0 - timedelta(hours=3), 4)]).level == 0


def test_official_alerts():
    def alert(event, severity="critical", **kw):
        return {"event": event, "severity": severity, **kw}

    assert look(weather(alerts=[alert("Severe Thunderstorm Warning")])).level == 3
    assert look(weather(alerts=[alert("Wind Advisory", "warning")])).level == 1
    assert look(weather(alerts=[alert("High Wind Warning", "warning")])).level == 2
    assert look(weather(alerts=[alert("Extreme Heat Warning")])).level == 0
    assert look(weather(alerts=[alert("Tornado Warning", expires=(T0 - timedelta(minutes=1)).isoformat())])).level == 0
    r = look(weather(alerts=[alert("High Wind Warning", starts=(T0 + timedelta(hours=3)).isoformat())]))
    assert r.level == 2 and r.main.at == T0 + timedelta(hours=3)


def test_old_or_missing_weather_is_not_calm_weather():
    assert not look(weather(), observed=T0 - timedelta(hours=2)).known
    assert look(None).problem == "none" and look({"condition": "Clear"}).known is False
    assert look(weather(hourly=[])).problem == "no_forecast"
    assert look(weather(alerts_ok=False)).problem == "no_alerts"


def item(key="front", exposure="out", status="extended", confidence="estimated", position=100.0):
    return protect.Exposed(key, f"{key} awning", exposure, status, confidence, position)


IN = item("rear", "safe", "confirmed_retracted", "visual", 0.0)
BOTH = [item(), item("rear")]


def decide(st, w, items, now=T0, s=S):
    return protect.decide(st, look(w, now=now, observed=now, holding=bool(st.get("level"))), items, s, now, TZ)


def test_messages_say_what_is_known():
    m = decide({}, weather(hours=[(3, 32)]), BOTH).message
    assert (m.event_id, m.severity) == ("awning.forecast", "warning")
    assert m.text == "Wind gusts up to 32 mph are forecast around 3 PM. Both awnings appear to be extended. Please bring them in before the weather picks up."
    assert m.values["when"] == "this afternoon" and m.values["speed"] == "thirty-two miles per hour"
    m = decide({}, weather(21), [item(), IN]).message
    assert m.event_id == "awning.wind" and "The front awning appears to be extended" in m.text and "are 21 mph now" in m.text
    m = decide({}, weather(26), [item(), IN]).message
    assert m.severity == "urgent" and m.text.startswith("Lukasz, wind gusts are 26 mph now.")
    m = decide({}, weather(40), BOTH).message
    assert m.severity == "critical" and "retract them immediately if it is safe to do so" in m.text
    m = decide({}, weather(hours=[(2, 5, {"thunder": True})]), BOTH).message
    assert m.event_id == "awning.storm" and "A thunderstorm is forecast around 2 PM." in m.text
    seen = item(status="extended", confidence="visual")
    assert "The front awning is extended." in decide({}, weather(21), [seen, IN]).message.text
    for text in (m.text,):
        assert "miles away" not in text and "minutes" not in text


def test_an_unknown_position_is_worth_a_look():
    lost = item("rear", "unsure", "unknown", "unknown", None)
    m = decide({}, weather(hours=[(3, 32)]), [IN, lost]).message
    assert m.event_id == "awning.unknown" and "I don't know for sure where the rear awning is. Could you check it?" in m.text
    m = decide({}, weather(hours=[(3, 32)]), [item(), lost]).message
    assert m.event_id == "awning.mixed" and "The front awning appears to be extended." in m.text and "the rear awning is" in m.text


def test_silence_when_both_are_confirmed_retracted():
    front = item("front", "safe", "confirmed_retracted", "visual", 0.0)
    assert decide({}, weather(60, 45), [front, IN]).message is None
    # Only an estimate: a small wind says nothing, a strong one asks for a look.
    guess = item("front", "probably_in", "estimated_retracted", "estimated", 0.0)
    assert decide({}, weather(21), [guess, IN]).message is None
    assert "nobody has confirmed it" in decide({}, weather(27), [guess, IN]).message.text


def test_no_duplicates_but_reminders_and_worse_news():
    st = {}
    assert decide(st, weather(21), BOTH).message
    assert decide(st, weather(22), BOTH, at(60)).message is None
    assert decide(st, weather(22), BOTH, at(119 * 60)).message is None
    assert decide(st, weather(22), BOTH, at(121 * 60)).message  # the reminder
    m = decide(st, weather(40), BOTH, at(122 * 60)).message
    assert m.severity == "critical"  # worse: at once
    assert decide(st, weather(40), BOTH, at(127 * 60)).message is None
    assert decide(st, weather(40), BOTH, at(133 * 60)).message


def test_a_forecast_that_comes_true_and_a_second_awning():
    st = {}
    assert decide(st, weather(hours=[(3, 22)]), [item(), IN]).message.event_id == "awning.forecast"
    assert decide(st, weather(21), [item(), IN], at(600)).message.event_id == "awning.wind"
    assert decide(st, weather(21), BOTH, at(700)).message  # now the other one is out as well


def test_the_end_of_it():
    st = {}
    decide(st, weather(21), BOTH)
    assert decide(st, weather(19), BOTH, at(60)).over is None and st["level"]  # a little below the limit is not over
    assert decide(st, weather(8), BOTH, at(120)).message is None
    d = decide(st, weather(8), BOTH, at(120 + 31 * 60))
    assert d.over == "cleared" and "check outside before you extend them again" in d.message.text and st == {}
    decide(st, weather(21), BOTH)
    d = decide(st, weather(21), [item("front", "safe", "confirmed_retracted", "visual", 0.0), IN], at(300))
    assert d.over == "secured" and d.message is None  # they are in: nothing more to say


def test_missing_weather_keeps_the_warning():
    st = {}
    decide(st, weather(40), BOTH)
    d = decide(st, None, BOTH, at(3600))
    assert d.message is None and d.over is None and st["level"] == 3
    [no_weather] = [c for c in protect.conditions(S, risk.Risk(False, "old"), BOTH, st, at(3600), TZ) if c.key == "awnings:no_weather"]
    assert "degraded" in no_weather.title
    assert any(c.key == "awnings:weather" for c in protect.conditions(S, risk.Risk(False, "old"), BOTH, st, at(3600), TZ))


def test_times_are_no_more_exact_than_the_forecast():
    assert protect.hour_text(T0 + timedelta(minutes=20), T0, TZ) == "within the hour"
    assert protect.hour_text(T0 + timedelta(hours=9), T0, TZ) == "around 9 PM"
    assert protect.hour_text(T0 + timedelta(hours=20), T0, TZ) == "around 8 AM tomorrow"
    assert [protect.part_of_day(T0 + timedelta(hours=h), T0, TZ) for h in (3, 7, 10, 14, 20)] == [
        "this afternoon", "this evening", "tonight", "tonight", "tomorrow morning"]


# ---- equipment RVCC never moves -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("entity, name", [
    ("switch.gd_compass_slide_1", None), ("switch.living_room_slideout", None), ("switch.slide_out_kitchen", None), ("switch.auto_level", None),
    ("button.gd_compass_auto_level_start", None), ("switch.fifth_wheel_leveler", None), ("switch.landing_gear", None), ("switch.rear_stabilizer", None),
    ("switch.hydraulic_pump", None), ("switch.front_jack", None), ("cover.gd_compass_front_awning", None), ("cover.anything", None),
    ("switch.gd_compass_front_awning", None), ("number.gd_compass_rear_awning_duration", None), ("script.extend_awning", None),
    ("script.all_slides_in", None), ("switch.relay_7", "Bedroom Slide-Out"), ("switch.relay_8", "Leveling System"), ("switch.relay_9", "Landing Gear"),
])
def test_heavy_equipment_is_recognised(entity, name):
    assert motion_guard.is_heavy(entity, name)


@pytest.mark.parametrize("entity, name", [
    ("switch.gd_compass_awning_light", "Awning Light"), ("switch.gd_compass_slide_ceiling_light", "Slide Ceiling Light"), ("light.awning_led_strip", None),
    ("switch.gd_compass_water_pump", "Water Pump"), ("light.kitchen", "Kitchen"), ("number.tank_level_offset", None), ("switch.fan_level_2", None),
    ("media_player.awning_speaker", None), ("todo.awning_parts", None), ("script.good_night", "Good night"),
])
def test_other_equipment_is_left_alone(entity, name):
    assert not motion_guard.is_heavy(entity, name)


# ---- how far off an estimate may be, and how far off it was ----------------------------------------------------------------
REAL = Config(extend_seconds=24.0, retract_seconds=30.1)  # the front awning on December 31, 2026


def test_the_movements_of_the_bluetooth_capture():
    """Measured on December 31, 2026 with the factory app: 0.651 s and 4.715 s out, 5.757 s in."""
    r = Rig(REAL)
    r.run(10, 0.651, OPENING)
    first = r.view(20)
    assert (first.position, first.status) == (2.7, "partial") and 0.8 < first.error < 1.2
    r.run(30, 4.715, OPENING)
    v = r.view(40)
    assert v.position == 22.4 and first.error < v.error
    r.run(50, 5.757, CLOSING)
    end = r.view(60)
    assert round(r.st.position, 1) == 3.2 and end.error > v.error
    # Fully retracted is within the possible error, and still nobody has said so.
    assert end.position <= end.error and end.status == "partial" and end.exposure == "out" and end.confidence == ESTIMATED


def test_the_possible_error_grows_with_every_push_and_a_look_ends_it():
    few, many = Rig(), Rig()
    few.run(10, 10, OPENING)
    for n in range(10):
        many.run(10 + 5 * n, 1, OPENING)
    assert few.view(90).position == many.view(90).position == 50 and many.view(90).error > few.view(90).error * 2
    engine.confirm(many.st, at(100), "custom", 45, "Luke")
    assert many.view(100).error == 5  # judged by eye
    engine.confirm(many.st, at(101), "retracted", None, "Luke")
    assert many.view(101).error == 0
    many.st.error_scale = 2.0
    many.run(110, 10, OPENING)
    assert many.view(130).error == round(few.view(90).error * 2, 1)


def test_an_estimate_that_may_be_far_off_becomes_uncertain():
    r = Rig(Config(extend_seconds=20, retract_seconds=16, max_moves=200))
    for n in range(4):
        r.run(10 + 100 * n, 18, OPENING)
        r.run(60 + 100 * n, 14.4, CLOSING)
    assert r.st.confidence == UNCERTAIN and r.st.reason == "error_grown" and r.view(900).status == "unknown"


def test_better_calibrations_mean_a_smaller_error():
    good = Config(extend_seconds=20, retract_seconds=16, extend_share=0.03, retract_share=0.03)
    assert engine.growth(OPENING, 50, good) < engine.growth(OPENING, 50, CFG)


def test_a_state_from_before_the_error_was_tracked():
    r = Rig()
    r.run(10, 10, OPENING)
    r.st = State.load({k: v for k, v in r.st.dump().items() if k not in ("error", "error_scale")})
    assert r.view(30).error == 2.5
    r.run(40, 2, CLOSING)
    assert r.view(50).error > 2.5


def compared_look(seen, *legs, start=0.0, exact=False, **kw):
    return accuracy.Look(T0, start, seen, [accuracy.Leg(d, s) for d, s in legs], exact, **kw)


def test_the_earlier_mixed_test_shows_in_the_report():
    """It ended at an estimated 5.2% with the awning physically in."""
    r = accuracy.report([compared_look(0, (OPENING, 6.0), (CLOSING, 5.96), exact=True)], REAL)
    c = r.compared[0]
    assert round(c.error, 1) == 5.2 and c.direction == "both" and r.both.count == 1 and r.extend.count == r.retract.count == 0
    assert r.scale == 1  # one look is not enough to widen anything


def test_runs_that_say_nothing_about_the_estimate_do_not_count():
    r = accuracy.report([compared_look(100, (OPENING, 30), exact=True), compared_look(100, (OPENING, 19), exact=True, calibration=True), compared_look(50, (OPENING, 11))], CFG)
    assert [(c.at_end, c.counts) for c in r.compared] == [(True, False), (False, False), (False, True)]
    assert r.all.count == 1 and round(r.all.bias, 1) == 5.0 and r.extend.count == 1
    assert accuracy.report([compared_look(0)], CFG).compared == [] and accuracy.report([compared_look(9, (OPENING, 2))], Config()).compared == []


def test_larger_errors_than_stated_widen_the_range_but_never_narrow_it():
    off = [compared_look(0, (OPENING, 10), (CLOSING, 6), exact=True)] * 3  # says 12.5%
    r = accuracy.report(off, CFG)
    assert 1 < r.scale <= 3 and r.all.within == 0
    assert accuracy.report([compared_look(0, (OPENING, 10), (CLOSING, 7.99), exact=True)] * 5, CFG).scale == 1
    assert accuracy.report([compared_look(0, (OPENING, 18), (CLOSING, 1), exact=True)] * 5, CFG).scale == 3


def test_uneven_travel_is_found_but_only_from_enough_looks():
    def seen(u, c):
        return 100 * (u + c * u * (1 - u))

    def runs(c, shares):
        return accuracy.report([compared_look(seen(u, c), (OPENING, 20 * u)) for u in shares], CFG).curves
    assert runs(0.3, (0.25, 0.5, 0.75))[OPENING].result == "too_few"
    assert runs(0.3, (0.5, 0.5, 0.52, 0.55))[OPENING].result == "too_few"  # all at the same place
    found = runs(0.3, (0.2, 0.4, 0.6, 0.8))
    assert found[OPENING].result == "uneven" and round(found[OPENING].bulge, 1) == 7.5 and found[CLOSING].points == 0
    assert runs(0.02, (0.2, 0.4, 0.6, 0.8))[OPENING].result == "even"
    back = accuracy.report([compared_look(100 - seen(u, -0.3), (CLOSING, 16 * u), start=100.0) for u in (0.2, 0.4, 0.6, 0.8)], CFG).curves
    assert back[CLOSING].result == "uneven" and round(back[CLOSING].bulge, 1) == -7.5


# ---- a motor that is slower than its calibration. Times: Luke's awnings, 2026-12-30 (calibrated) and 2026-12-31 (measured) -----
FRONT, REAR = Config(24.0, 30.1), Config(23.9, 30.49)


def full_run(cfg, *runs, looks=()):
    """runs: (start, seconds, direction, from)."""
    moves = [speed.Move(d, at(t), at(t + x), x, p) for t, x, d, p in runs]
    return speed.full_runs(moves, [(at(t), p) for t, p in looks], cfg, {})


@pytest.mark.parametrize(("cfg", "out", "back", "change"), [(FRONT, 26.519, 33.629, 0.111), (REAR, 26.412, 33.738, 0.106)])
def test_a_slower_motor_is_noticed_after_one_round(cfg, out, back, change):
    s = speed.judge(full_run(cfg, (10, out, OPENING, 0.0), (100, back, CLOSING, 100.0)))
    assert s.change == pytest.approx(change, abs=0.001) and s.count == 2 and s.slower
    assert s.shares[OPENING] == pytest.approx(out / cfg.extend_seconds - 1) and s.shares[CLOSING] == pytest.approx(back / cfg.retract_seconds - 1)
    # One run alone widens the error, but it is not called a change of speed.
    one = speed.judge(full_run(cfg, (10, out, OPENING, 0.0)))
    assert one.change is None and not one.slower and one.shares[OPENING] > 0.1


def test_what_counts_as_a_run_over_the_whole_travel():
    assert not full_run(FRONT, (10, 20, OPENING, 0.0))  # too short, and nobody saw the end
    assert not full_run(FRONT, (10, 26, OPENING, 30.0)) and not full_run(FRONT, (10, 26, OPENING, None))
    assert not full_run(FRONT, (10, 40, OPENING, 0.0))  # far too long: something else happened
    assert not full_run(FRONT, (10, 26, OPENING, 0.0), looks=[(50, 90.0)])  # somebody saw that it was not out yet
    assert not full_run(FRONT, (10, 26, OPENING, 0.0), looks=[(50, None)])
    fast, = full_run(FRONT, (10, 20, OPENING, 0.0), looks=[(5, 0.0), (50, 100.0)])  # both ends seen: a shorter one counts too
    assert fast.confirmed and fast.change < -0.16
    # A look counts only for the movements right before and after it.
    assert not full_run(FRONT, (10, 20, OPENING, 0.0), (40, 2, CLOSING, 80.0), looks=[(5, 0.0), (50, 100.0)])


def test_a_change_of_speed_needs_runs_that_agree():
    def judged(*changes):  # newest first
        return speed.judge([speed.Run(CLOSING if i % 2 else OPENING, 1, at(-i), False, c) for i, c in enumerate(changes)])

    assert judged(0.11, 0.10).change == pytest.approx(0.105) and judged(-0.08, -0.07).change < 0 and not judged(-0.08, -0.07).slower
    assert judged(0.11, -0.10).change is None and judged(0.02, 0.11, 0.11).change is None and judged().shares == {OPENING: 0, CLOSING: 0}
    assert judged(0.02, 0.11).shares[CLOSING] == 0.11  # still careful for a while
    assert judged(*[0.01] * 6, 0.11).shares == {OPENING: 0, CLOSING: 0}


def test_still_retracting_at_an_estimated_zero():
    """What Luke saw: 0% on the screen while the awning was still coming in."""
    r = Rig(REAR, confirmed="extended")
    r.see(100, CLOSING)
    assert not r.view(128).past_end
    v = r.view(131)
    assert v.position == 0 and v.past_end and v.status == "moving" and v.exposure == "out"
    assert r.view(133.7).error > r.view(131).error  # the longer it runs, the less the estimate is worth
    r.see(133.738, STOPPED)
    v = r.view(140)
    assert not v.past_end and v.status == "estimated_retracted" and v.confidence == ESTIMATED and v.error > 10
    assert r.st.confirmed_kind != "retracted"
    r = Rig(REAR)
    r.see(10, OPENING)
    assert not r.view(30).past_end and r.view(35).past_end


def test_a_slow_awning_is_not_called_probably_in():
    slow = Config(23.9, 30.49, extend_share=0.105, retract_share=0.107, slower=True)
    r = Rig(slow, confirmed="extended")
    r.run(10, 30.5, CLOSING)  # stopped at the calibrated time, about a tenth too early
    v = r.view(60)
    assert v.status == "estimated_retracted" and v.doubtful and v.exposure == "unsure" and v.error > 10
    engine.confirm(r.st, at(70), "retracted", None, "Luke")
    v = r.view(80)
    assert v.status == "confirmed_retracted" and not v.doubtful and v.exposure == "safe" and v.error == 0


def test_older_measurements_can_be_replaced_but_never_disappear():
    def of(*runs):
        return engine.combine([engine.Sample(str(i), x, 1, choice, old) for i, (x, old, choice) in enumerate(runs)])

    # Without replacing, the first new run after two old ones is the odd one out.
    mixed = of((23.98, False, "auto"), (24.02, False, "auto"), (26.519, False, "auto"))
    assert mixed.seconds == 24.0 and mixed.flags["2"] == ["outlier"]
    c = of((23.98, True, "auto"), (24.02, True, "auto"), (26.519, False, "auto"), (26.4, False, "auto"))
    assert c.used == ["2", "3"] and c.seconds == 26.46 and c.flags["0"] == ["superseded"]
    assert of((23.98, True, "use"), (24.1, False, "auto")).used == ["0", "1"]


# Luke, 2026-12-31, in this order. The first of each was made after a rest, the others about a minute after the one before.
SERIES = {"front extension": (26.100, 23.161, 23.522, 23.039), "front retraction": (30.780, 29.909, 30.351, 29.589),
          "rear extension": (24.375, 23.488), "rear retraction": (30.785, 29.907)}


@pytest.mark.parametrize(("name", "seconds", "used", "quality", "first"), [
    ("front extension", 23.16, 3, "high", 0.127), ("front retraction", 30.13, 4, "high", 0.029),
    ("rear extension", 23.93, 2, "medium", None), ("rear retraction", 30.35, 2, "medium", None)])
def test_a_first_run_after_a_rest_is_told_apart(name, seconds, used, quality, first):
    def of(told):
        return engine.combine([engine.Sample(str(i), x, first=told and i == 0) for i, x in enumerate(SERIES[name])])

    c = of(True)
    assert (c.seconds, c.samples, c.quality, c.first) == (seconds, used, quality, first)
    assert c.flags["0"] == (["after_rest"] if name == "front extension" else []) and len(c.flags) == len(SERIES[name])
    if name == "front extension":
        assert of(False).quality == "medium" and of(False).flags["0"] == ["outlier"]  # what it looked like before


def test_a_person_can_count_a_first_run_anyway():
    c = engine.combine([engine.Sample("0", 26.1, 1, "use", first=True), *(engine.Sample(str(i), x) for i, x in enumerate((23.161, 23.522), 1))])
    assert c.used == ["0", "1", "2"] and "after_rest" not in c.flags["0"] and c.first == 0.118


def test_the_rest_before_a_run_is_that_of_its_direction():
    def move(minute, seconds, direction):
        return speed.Move(direction, at(minute * 60), at(minute * 60 + (seconds or 30)), seconds)

    moves = [move(0, 26.5, OPENING), move(1, 33.6, CLOSING), move(40, 26.1, OPENING), move(41, 30.8, CLOSING), move(42, 23.2, OPENING),
             move(60, 5, OPENING), move(70, 23.1, OPENING), move(80, None, OPENING), move(101, 26, OPENING)]
    rested = speed.rests(moves)
    assert rested[:2] == [None, None]  # nothing earlier is known, so nothing is claimed
    assert [speed.is_first(x) for x in rested] == [False, False, True, True, False, False, True, False, True]
    assert round(rested[6].total_seconds() / 60) == 28  # the push of 5 s in between does not end the rest


def test_first_runs_are_compared_with_first_runs():
    runs = ((0, 23.2, OPENING, 0.0), (3600, 26.1, OPENING, 0.0), (7200, 26.2, OPENING, 0.0))
    moves = [speed.Move(d, at(t), at(t + x), x, p) for t, x, d, p in runs]
    cfg = Config(23.2, 30.1)
    assert speed.judge(speed.full_runs(moves, [], cfg, {})).slower  # every day would look like a slower motor
    s = speed.judge(speed.full_runs(moves, [], cfg, {}, {OPENING: 0.127}))
    assert s.change is None and s.shares[OPENING] == 0 and len(s.runs) == 3


def test_which_session_may_replace_the_earlier_ones():
    assert not speed.session([26.1, 23.161, 23.522], [1] * 3).valid
    assert speed.session([26.1, 23.161, 23.522], [1] * 3, [True, False, False]) == speed.Session(23.34, 2, True)
    assert not speed.session([26.1, 23.161], [1] * 2, [True, False]).valid
    assert speed.session([26.519, 26.4], [1, 1]) == speed.Session(26.46, 2, True)
    assert not speed.session([26.5], [1]).valid and not speed.session([26.5, 28.5], [1, 1]).valid
    assert not speed.session([26.5, 26.4], [1, 2]).valid and speed.session([26.5], [2]).samples == 0
