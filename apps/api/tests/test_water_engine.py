"""Counting water: the pure engine, one reading at a time."""

from datetime import UTC, datetime, timedelta

import pytest

from rvcc.modules.water import engine as e
from rvcc.modules.water import units

T0 = datetime(2026, 12, 29, 18, 0, tzinfo=UTC)


class Meter:
    """Feeds readings to the engine; time is in seconds from T0. Every step goes through a save and load."""

    def __init__(self, counter=100.0):
        self.st, self.effects = e.State(), []
        self.see(0, counter, 0.0)

    def see(self, t, counter, flow=0.0, once=None, continuous=False):
        self.st = e.State.load(self.st.dump())
        new = e.step(self.st, e.Obs(T0 + timedelta(seconds=t), counter, flow, once, continuous))
        self.effects += new
        return new

    def idle(self, start, stop, counter, every=30):
        for t in range(start, stop + 1, every):
            self.see(t, counter, 0.0)

    def run(self, start, stop, counter, flow=2.0, every=10):
        for t in range(start, stop, every):
            self.see(t, counter, flow)
        self.see(stop, counter, 0.0)

    @property
    def books(self):
        return [x for x in self.effects if isinstance(x, e.Book)]

    @property
    def total(self):
        return round(sum(b.gallons for b in self.books), 3)

    @property
    def sessions(self):
        return {x.session.id: x.session for x in self.effects if isinstance(x, e.SaveSession)}

    def notes(self, kind):
        return [x for x in self.effects if isinstance(x, e.Note) and x.kind == kind]


# ---- units ----
@pytest.mark.parametrize("value,unit,gpm", [(3.785411784, "L/min", 1), (1.5, "gal/min", 1.5), (1.5, "gpm", 1.5),
                                            (227.12470704, "L/h", 1), (0.06309019640, "L/s", 1), (0.22712470704, "m³/h", 1)])
def test_flow_units_are_converted_once(value, unit, gpm):
    assert units.to_gpm(value, unit) == pytest.approx(gpm)


@pytest.mark.parametrize("value,unit,gal", [(12, "gal", 12), (37.85411784, "L", 10), (1, "m³", 264.172052)])
def test_volume_units(value, unit, gal):
    assert units.to_gallons(value, unit) == pytest.approx(gal)


@pytest.mark.parametrize("unit", [None, "", "psi", "gal", "L/fortnight"])
def test_unknown_flow_unit_gives_no_value(unit):
    assert units.to_gpm(5, unit) is None


# ---- ordinary use ----
def test_first_reading_is_the_starting_point_not_consumption():
    m = Meter(5000)
    m.idle(30, 600, 5000)
    assert m.books == [] and len(m.notes("started")) == 1


def test_counter_that_moves_when_the_water_stops_belongs_to_the_session():
    m = Meter()
    m.run(30, 330, 100)  # 5 minutes at 2 gal/min; the counter does not move meanwhile
    assert m.st.session.estimate == pytest.approx(10) and m.books == []
    m.see(333, 110.4)
    m.idle(360, 600, 110.4)
    [b] = m.books
    [s] = m.sessions.values()
    assert (b.kind, b.session_id, round(b.gallons, 3)) == ("session", s.id, 10.4)
    assert (b.start, b.end) == (T0 + timedelta(seconds=30), T0 + timedelta(seconds=330))
    assert s.gallons() == (pytest.approx(10.4), "counter")
    assert s.start_known and s.end_known and s.peak == 2.0 and s.flow_seconds == 300
    assert m.st.session is None


def test_counter_that_moves_during_the_session_is_not_counted_twice():
    m = Meter()
    for i, t in enumerate(range(30, 91, 10)):
        m.see(t, 100 + i * 0.5, 3.0)
    m.see(100, 103.2, 0.0)
    m.idle(130, 400, 103.2)
    assert m.total == 3.2 and len(m.sessions) == 1


def test_duplicate_and_out_of_order_readings_change_nothing():
    m = Meter()
    m.run(30, 90, 100)
    m.see(95, 102)
    assert m.see(95, 102) == [] and m.see(80, 104) == []
    m.idle(120, 300, 102)
    assert m.total == 2


def test_short_pause_is_one_session_and_a_long_one_is_two():
    m = Meter()
    m.run(30, 60, 100)
    m.run(75, 100, 100)  # 15 s later
    m.see(102, 101.5)
    m.idle(130, 400, 101.5)
    assert len(m.sessions) == 1
    m.run(430, 460, 101.5)
    m.see(465, 102.5)
    m.idle(490, 700, 102.5)
    assert len(m.sessions) == 2 and m.total == 2.5


def test_session_over_an_hour_boundary_is_spread_by_its_flow():
    m = Meter()
    m.idle(30, 3270, 100)
    m.run(3300, 3900, 100, flow=2.0)  # 5 minutes on each side of 19:00
    m.see(3905, 120)
    [b] = m.books
    assert {h.hour: round(g, 2) for h, g in b.hours.items()} == {18: 10.0, 19: 10.0}


def test_late_counter_update_still_finds_its_session():
    m = Meter()
    m.run(30, 90, 100)
    m.idle(120, 900, 100)  # settled long ago, with only an estimate
    [s] = m.sessions.values()
    assert s.gallons()[1] == "estimate"
    m.see(930, 102.2)
    [s] = m.sessions.values()
    assert s.gallons() == (pytest.approx(2.2), "counter") and m.books[0].session_id == s.id


def test_one_rise_for_two_sessions_is_given_to_neither():
    m = Meter()
    m.run(30, 90, 100)
    m.idle(120, 300, 100)
    m.run(330, 390, 100)
    m.see(395, 104.1)
    m.idle(420, 700, 104.1)
    assert m.total == 4.1 and m.books[0].session_id is None
    assert [s.gallons() for s in m.sessions.values()] == [(pytest.approx(2), "estimate")] * 2


def test_rise_without_any_flow_reading_is_counted_without_a_session():
    m = Meter()
    m.idle(30, 90, 100)
    m.see(120, 100.3)
    assert (m.total, m.books[0].kind, m.sessions) == (0.3, "flow", {})


# ---- unavailable, outages ----
def test_unavailable_is_never_zero_and_costs_nothing():
    m = Meter()
    for t in range(30, 7200, 30):
        m.see(t, None, None)
    m.see(7230, 100, 0.0)
    assert m.books == [] and m.notes("reset") == [] and m.sessions == {}


def test_water_during_an_outage_is_recovered_without_a_made_up_session_or_time():
    m = Meter()
    m.idle(30, 60, 100)
    for t in range(90, 7200, 30):
        m.see(t, None, None)
    m.see(7230, 123, 0.0)
    [b] = m.books
    assert (b.kind, b.session_id, b.hours, b.gallons) == ("recovered", None, None, 23)
    assert (b.start, b.end) == (T0 + timedelta(seconds=60), T0 + timedelta(seconds=7230))
    assert m.sessions == {}


def test_rvcc_being_off_is_an_outage_too():
    m = Meter()
    m.see(9000, 105, 0.0)
    assert [(b.kind, b.hours) for b in m.books] == [("recovered", None)]
    covered = [x for x in m.effects if isinstance(x, e.Covered)]
    assert covered == []


def test_outage_within_one_hour_still_knows_the_hour():
    m = Meter()
    m.see(600, 105, 0.0)
    assert m.books[0].kind == "recovered" and [h.hour for h in m.books[0].hours] == [18]


def test_short_bluetooth_blip_does_not_split_a_session():
    m = Meter()
    m.see(30, 100, 2.0)
    m.see(60, None, None)
    m.see(90, 100, 2.0)
    m.see(150, 100, 0.0)
    m.see(155, 104)
    m.idle(180, 400, 104)
    [s] = m.sessions.values()
    assert s.gallons() == (pytest.approx(4), "counter") and s.end_known


def test_contact_lost_while_running_ends_the_session_at_the_last_reading():
    m = Meter()
    for t in range(30, 91, 10):
        m.see(t, 100, 2.0)
    for t in range(120, 4000, 30):
        m.see(t, None, None)
    m.see(4020, 130, 0.0)
    m.idle(4050, 4300, 130)
    [s] = m.sessions.values()
    assert not s.end_known and s.ended_at == T0 + timedelta(seconds=90)
    assert s.gallons() == (pytest.approx(2), "estimate")  # not the 30 gallons nobody watched
    assert m.books[0].kind == "recovered" and m.total == 30


def test_water_already_running_when_contact_returns_has_an_unknown_start():
    m = Meter()
    m.see(5000, 100, 3.0)
    m.see(5060, 100, 0.0)
    m.see(5065, 118, 0.0)
    m.idle(5090, 5300, 118)
    [s] = m.sessions.values()
    [b] = m.books
    assert not s.start_known and b.hours is None and b.start == T0  # it ran before we saw it


def test_stuck_flow_reading_does_not_run_forever():
    m = Meter()
    m.see(30, 100, 2.0)
    m.see(60, 100, 2.0)
    for t in range(90, 1500, 30):
        m.see(t, 100, None)  # the caller turns an outdated flow into None
    [s] = m.sessions.values()
    assert m.st.session is None and not s.end_known and s.flow_seconds == 30


# ---- resets and glitches ----
def test_reset_to_zero_is_confirmed_and_costs_nothing():
    m = Meter()
    m.idle(30, 150, 0)
    [n] = m.notes("reset")
    assert n.detail == {"from": 100, "to": 0, "counted": 0} and m.books == []
    m.run(180, 240, 0)
    m.see(245, 2.1)
    assert m.total == 2.1


def test_one_low_reading_on_reconnect_is_ignored():
    m = Meter()
    m.see(30, 0, 0.0)
    m.see(40, 100, 0.0)
    m.see(70, 101, 0.0)
    assert m.notes("reset") == [] and m.total == 1


def test_water_after_a_reset_is_counted_only_when_it_is_possible():
    m = Meter()
    m.idle(30, 6000, 100, every=60)
    m.idle(6030, 6150, 3)  # restarted, 3 gallons since
    assert m.total == 3
    m = Meter()
    m.idle(30, 150, 95)  # an older checkpoint: 95 gallons did not pass
    assert m.total == 0 and len(m.notes("reset")) == 1


def test_old_count_coming_back_after_a_long_glitch_is_not_consumption():
    m = Meter()
    m.idle(30, 300, 0)
    m.see(330, 101, 0.0)
    assert m.total == 1 and len(m.notes("restored")) == 1


def test_impossible_jump_is_noted_and_not_counted():
    m = Meter()
    m.see(30, 99999, 0.0)
    m.see(60, 100000, 0.0)
    assert m.total == 1 and len(m.notes("jump_ignored")) == 1


def test_rounding_from_unit_conversion_is_not_consumption_but_adds_up():
    m = Meter()
    m.see(30, 100.004)
    m.see(60, 99.997)
    assert m.books == []
    m.see(90, 100.008)
    assert m.total == 0.008


# ---- replay ----
def test_replayed_history_keeps_sessions_and_times():
    m = Meter()
    m.see(5400, 100, 2.0, continuous=True)  # nothing changed for 90 minutes: that is known, not an outage
    m.see(5520, 100, 0.0, continuous=True)
    m.see(5523, 104, 0.0, continuous=True)
    m.see(9000, 104, 0.0, continuous=True)
    [s] = m.sessions.values()
    [b] = m.books
    assert s.start_known and (s.ended_at - s.started_at).total_seconds() == 120
    assert b.kind == "session" and [h.hour for h in b.hours] == [19]
    covered = sum((x.end - x.start).total_seconds() for x in m.effects if isinstance(x, e.Covered))
    assert covered == 9000


# ---- what is pending, and the meter's own session reading ----
def waiting(m, t):
    return round(sum(e.pending(m.st, T0 + timedelta(seconds=t)).values()), 3)


def test_pending_water_is_never_also_in_the_totals():
    m = Meter()
    m.run(100, 160, 100.0)  # 2 gallons, the counter stays behind
    assert waiting(m, 160) == 2
    m.idle(190, 400, 100.0)
    m.run(500, 560, 100.0)  # and 2 more
    assert waiting(m, 560) == 4
    m.see(570, 104.0)  # one rise for both
    assert m.total == 4 and waiting(m, 570) == 0
    m.idle(600, 900, 104.0)
    assert waiting(m, 900) == 0 and m.st.awaiting is None
    m.run(1000, 1060, 104.0)
    m.see(1070, 106.0)
    assert m.total == 6 and [s.gallons()[1] for s in m.sessions.values()] == ["estimate", "estimate", "counter"]


def test_counter_moving_while_water_runs_leaves_only_the_rest_pending():
    m = Meter()
    m.run(100, 160, 100.0)
    m.see(165, 100.0, 2.0)
    m.see(170, 102.0, 2.0)
    before = waiting(m, 170)
    m.see(200, 102.0, 2.0)
    assert waiting(m, 200) == pytest.approx(before + 1)
    m.see(210, 103.4, 0.0)
    assert waiting(m, 210) == 0 and m.total == 3.4


def test_waiting_sessions_stay_pending_together():
    m = Meter()
    m.run(100, 160, 100.0)
    m.idle(190, 400, 100.0)
    m.run(500, 560, 100.0)
    m.idle(590, 900, 100.0)
    assert waiting(m, 900) == 4
    assert waiting(m, 900 + 3700) == 0  # the counter never moved: it was not confirmed


@pytest.mark.parametrize("readings", [[0.0, 1.0, 2.1], [0.7, 1.5, 2.1], [4.2, 5.2, 6.1]])
def test_session_reading_that_restarts_or_goes_on(readings):
    """The meter's session reading began at 4: it starts over, or it goes on from there."""
    m = Meter()
    m.see(30, 100.0, 0.0, 4.0)
    for t, once in zip((60, 90, 120), readings, strict=True):
        m.see(t, 100.0, 2.0, once)
    m.see(123, 100.0, 0.0, readings[-1])
    [s] = m.sessions.values()
    assert s.gallons() == (pytest.approx(2.1), "meter")
    m.see(130, 102.2, 0.0, readings[-1])
    [s] = m.sessions.values()
    assert s.gallons() == (pytest.approx(2.2), "counter") and s.meter() == pytest.approx(2.1)


def test_unbelievable_session_reading_is_not_used():
    m = Meter()
    m.see(30, 100.0, 0.0, 4.0)
    m.see(60, 100.0, 2.0, 4.0)
    m.see(90, 100.0, 2.0, 80.0)
    [s] = m.sessions.values()
    assert s.gallons() == (pytest.approx(1.0), "estimate")


def test_pending_over_midnight_is_split_by_hour():
    m = Meter()
    m.see(6 * 3600 - 300, 100.0, 0.0, continuous=True)
    m.run(6 * 3600 - 60, 6 * 3600 + 60, 100.0)
    assert sorted(round(v, 2) for v in e.pending(m.st, T0 + timedelta(hours=6, minutes=2)).values()) == [2, 2]
