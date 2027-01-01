"""Motor load: what is read from the sensor, kept and shown. The complete runs of 2026-12-31 (A15), and made-up ones around their figures."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rvcc.modules import awnings
from rvcc.modules.awnings import engine, load
from rvcc.modules.awnings.models import AwningLoad, AwningMovement

from .test_awnings import F, R, rig, rows  # noqa: F401

AT = datetime(2026, 12, 31, 19, 0, tzinfo=UTC)
ENDS = [(16.17, 0.279), (15.55, 0.238), (17.19, 0.270), (16.74, 0.240)]


def run(at=AT, seconds=30.0, end=16.17, before=0.279, state="retracting", usual=5.1, **kw):
    samples = [[0.0, 0.0], [0.3, usual], *([float(t), usual] for t in range(4, int(seconds - before), 4)), [round(seconds - before, 3), end], [seconds, 0.0]]
    return {"at": at.isoformat(), "state": state, "seconds": seconds, "ended_by": "stopped", "start_seen": True, "rested_s": 60.0, "longest_gap_s": 4.6,
            "longest_silence_s": 2.366, "amps_unverified": samples, "fault_codes_unverified": [], "volts": [[None, 14.0], [2.0, 14.125], [12.0, 13.75]], **kw}


def analyzed(x):
    return load.analyze(x["seconds"], load.Report.model_validate(x).data())


@pytest.mark.parametrize(("end", "before"), ENDS)
def test_the_load_rose_at_the_end_of_every_retraction(end, before):
    a = analyzed(run(end=end, before=before))
    assert (a.usual, a.end, a.end_before, a.peak, a.rise, a.volts) == (5.1, end, before, end, True, (13.75, 14.125))


@pytest.mark.parametrize(("seconds", "last"), [(13.113, 5.12), (17.0, 5.21)])
def test_an_interrupted_one_shows_no_rise(seconds, last):
    assert analyzed(run(seconds=seconds, end=last)).rise is False


def real(day="2026-12-31-a15"):
    """Every run of that day as the sensor would have carried it."""
    file = Path(__file__).parents[3] / "integrations" / "onecontrol" / "measurements" / f"{day}.json"
    return [{**{k: x[k] for k in ("at", "state", "seconds", "rested_s", "longest_gap_s", "start_seen", "ended_by")}, "device": x["device"], "volts": x["volts"],
             "amps_unverified": [[t, int(raw[4:8], 16) / 256] for t, raw in x["reports"]]} for x in json.loads(file.read_text())]


def test_the_measured_runs():
    runs = [(x["device"][-1], x["state"], analyzed(x)) for x in real()]
    assert [(d, s, a.usual, a.rise) for d, s, a in runs] == [
        ("7", "extending", 1.8, False), ("7", "retracting", 4.55, True), ("7", "extending", 1.57, False), ("7", "retracting", 4.81, True),
        ("6", "extending", 2.02, None), ("6", "retracting", 5.41, False), ("6", "retracting", 4.24, True), ("6", "extending", 1.62, None),
        ("6", "retracting", None, None), ("6", "retracting", 4.41, True)]
    assert [round(a.end, 2) for _, _, a in runs if a.rise] == [16.17, 15.55, 17.19, 16.74]
    # 13.375 V came before the second rear extension, left from the high load right before it.
    assert (min(a.volts[0] for _, _, a in runs), max(a.volts[1] for _, _, a in runs)) == (13.75, 14.125)


def test_a_long_hold_at_the_end_is_a_rise_and_nothing_more():
    last = analyzed(real("2027-01-01")[-1])
    assert (last.rise, last.peak, last.end, last.volts) == (True, 17.1328125, 16.99609375, (13.375, 14.1875))


def test_what_cannot_be_told_stays_open():
    assert analyzed(run(before=3.0)).rise is None  # the last report is too old to say anything about the end
    assert analyzed(run(seconds=0.987, end=5.21, before=0.3)).rise is None  # too short for a usual load
    lost = analyzed(run(ended_by="link lost, real end not known"))
    assert (lost.end, lost.rise) == (None, None)
    empty = analyzed(run(amps_unverified=[[0, None], [30, None]], volts=[]))
    assert (empty.usual, empty.peak, empty.rise, empty.volts) == (None, None, None, None)


@pytest.mark.parametrize("bad", [{"at": "2026-12-31T19:00:00"}, {"state": "stopped"}, {"seconds": -1}, {"seconds": float("nan")}, {"amps_unverified": [[1, 300]]},
                                 {"amps_unverified": "5"}, {"amps_unverified": [[1, 5]] * 201}, {"start_seen": None}])
def test_unexpected_values_are_refused(bad):
    assert load.read({"recent_runs": [{**run(), **bad}, run()]}) == [load.Report.model_validate(run())]


def test_an_older_integration_has_nothing():
    assert load.read(None) == load.read({}) == load.read({"recent_runs": "x"}) == load.read({"recent_runs": [None, 5]}) == []


def series(*usual, gap=600, **kw):
    out = []
    for i, u in enumerate(usual):
        x = run(at=AT + timedelta(seconds=i * gap), usual=u, **kw)
        out.append(load.Run(engine.CLOSING, AT + timedelta(seconds=i * gap), x["seconds"], analyzed(x)))
    return out


def test_a_change_over_time_needs_enough_runs():
    assert load.summarize(series(5, 5, 5, 6, 6), engine.CLOSING).change is None
    s = load.summarize(series(5, 5, 5, 6, 6, 6), engine.CLOSING)
    assert (s.runs, s.usual, s.before, s.change) == (6, 6, 5, 0.2)
    assert load.summarize(series(5), engine.OPENING) == load.Summary()


def test_a_part_of_the_way_is_not_compared_with_a_whole_one():
    runs = [load.Run(load.STATES[x["state"]], datetime.fromisoformat(x["at"]), x["seconds"], analyzed(x)) for x in real() if x["device"] == "04:06"]
    s = load.summarize(runs, engine.CLOSING)
    assert (s.runs, s.interrupted, s.interrupted_rise, s.others, s.others_rise) == (4, 1, 0, 2, 2)  # the one of 0.987 s is too short to say
    assert s.usual is None  # each of the two retractions was in two parts


def test_interrupted_and_other_runs_are_counted_apart():
    a, b = series(5.1, 5.1, gap=30.274)
    a.load.rise = False
    assert load.went_on(a, b) == 0.27 and load.went_on(b, None) is None
    s = load.summarize([a, b], engine.CLOSING)
    assert (s.interrupted, s.interrupted_rise, s.others, s.others_rise) == (1, 0, 1, 1)
    b.direction = engine.OPENING
    assert load.went_on(a, b) is None


async def test_every_run_is_kept_once_and_changes_nothing_else(rig):  # noqa: F811
    awnings._loads_seen.clear()
    await rig.times("rear", 24, 30.5)
    await rig.confirm("rear", "extended")
    first, second = run(seconds=13.113, end=5.12, before=0.2, at=rig.now), run(seconds=17.696, end=17.19, at=rig.now + timedelta(seconds=13.387))
    await rig.go(1, R, "Closing", recent_runs=[])
    await rig.go(13.113, R, "Stopped", recent_runs=[first])
    await rig.go(0.274, R, "Closing", recent_runs=[first])
    await rig.go(17.696, R, "Stopped", recent_runs=[first, second])
    awnings._loads_seen.clear()  # RVCC was restarted: the sensor still carries the same runs
    await rig.poll(60)
    await rig.poll(60)
    assert len(await rows(AwningLoad)) == 2 and len(await rows(AwningMovement)) == 2
    a = await rig.current("rear")
    r = await rig.admin.get("/api/awnings/rear/loads")
    assert r.status_code == 200, r.text
    new, old = r.json()["items"]
    assert (new["direction"], new["rise"], new["end"], new["went_on_after_s"]) == ("retract", True, 17.19, None)
    assert (old["rise"], old["went_on_after_s"], old["volts_range"]) == (False, 0.27, [13.75, 14.125])
    assert r.json()["summary"]["retract"]["interrupted"] == 1 and r.json()["summary"]["extend"]["runs"] == 0
    # The high load at the end proves nothing: still an estimate, and the travel check still wants a look.
    assert a["confidence"] == "estimated" and a["status"] != "confirmed_retracted"
    assert (await rig.admin.get("/api/awnings/front/loads")).json()["items"] == []
    assert not [q for q in rig.fake.requests if q.method != "GET"]


async def test_swapped_directions_and_a_fresh_start(rig):  # noqa: F811
    awnings._loads_seen.clear()
    s = (await rig.admin.get("/api/modules/awnings/settings")).json()
    values = s.get("values", s)
    r = await rig.admin.put("/api/modules/awnings/settings", json={**values, "front": {**values["front"], "swap_directions": True}})
    assert r.status_code == 200, r.text
    await rig.go(1, F, "Stopped", recent_runs=[run(at=rig.now - timedelta(minutes=5))])
    assert [x.direction for x in await rows(AwningLoad)] == ["opening"]
