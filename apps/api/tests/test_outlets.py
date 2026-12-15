"""Smart Outlets (any make through Home Assistant), against a mocked Home Assistant.

Entity ids and attributes are the Wyze Outdoor Plug (WLPPO) values Lukas verified on 2026-12-15.
"""

import json
from datetime import UTC, date, datetime, timedelta
from functools import partial
from zoneinfo import ZoneInfo

import httpx
import pytest

from rvcc.adapters import AdapterError
from rvcc.adapters import homeassistant_ws as hws
from rvcc.adapters.homeassistant import HAClient
from rvcc.db import db
from rvcc.modules import homeassistant as ha
from rvcc.modules import outlets
from rvcc.modules.outlets import logic
from rvcc.modules.outlets.models import OutletRun, OutletTimer

from .test_homeassistant import TOKEN, FakeArgus, argus_states, connect, poll, st

BLOWUPS = "switch.outdoor_plug_7c78b22624c8_blowups"
LIGHTS = "switch.outdoor_plug_7c78b22624c8_holiday_lights"
DAILY = "sensor.wyze_plug_outdoor_daily_energy_usage"
TOTAL = "sensor.wyze_plug_outdoor_total_energy_usage"
RESET = "button.wyze_plug_outdoor_energy_usage_reset"
CT = ZoneInfo("America/Chicago")


def plug_attrs(name):
    return {"IP": "10.100.0.79", "RSSI": "-40", "SSID": "IdeaLAN", "friendly_name": name}


def wyze_states():
    out = [st(BLOWUPS, "off", **plug_attrs("Wyze Plug Outdoor Blowups")),
           st(LIGHTS, "on", **plug_attrs("Wyze Plug Outdoor Holiday Lights"))]
    for s in out:
        s["attributes"]["state_class"] = None
        s["attributes"]["friendly_name"] = s["attributes"]["friendly_name"]
    for eid, name in ((DAILY, "Wyze Plug Outdoor Daily Energy Usage"), (TOTAL, "Wyze Plug Outdoor Total Energy Usage")):
        s = st(eid, "0.0", "kWh", "energy", name)
        s["attributes"]["state_class"] = "total_increasing"
        out.append(s)
    out.append(st(RESET, "unknown", None, None, "Wyze Plug Outdoor Energy Usage Reset"))
    # A Compass Connect switch and an unrelated switch: never imported as outlets.
    out.append(st("switch.gd_compass_water_pump", "off", name="Water Pump"))
    out.append(st("switch.garage_heater", "off", name="Heater"))
    return out


class FakeWyze(FakeArgus):
    def __init__(self):
        super().__init__(argus_states() + wyze_states())
        self.calls: list[tuple[str, str, dict]] = []
        self.apply = True  # the integration reports the new state (False: it never does)
        self.fail = None  # status code to answer service calls with

    def set_state(self, eid, state):
        for s in self.states:
            if s["entity_id"] == eid:
                s["state"] = state
                s["last_changed"] = s["last_updated"] = datetime.now(UTC).isoformat()
                return s
        raise KeyError(eid)

    def handler(self, request):
        p = request.url.path
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401)
        if request.method == "POST" and p.startswith("/api/services/"):
            _, _, _, domain, service = p.split("/")
            data = json.loads(request.content)
            self.calls.append((domain, service, data))
            if self.fail:
                return httpx.Response(self.fail, json={"message": "Wyze cloud error"})
            if domain == "switch" and self.apply:
                return httpx.Response(200, json=[self.set_state(data["entity_id"], service.removeprefix("turn_"))])
            return httpx.Response(200, json=[])
        return super().handler(request)


@pytest.fixture
def wyze(monkeypatch):
    fake = FakeWyze()
    monkeypatch.setattr(ha, "HAClient", partial(HAClient, transport=httpx.MockTransport(fake.handler)))
    ha._backoff["until"] = 0.0
    outlets._reset()
    return fake


async def setup(admin, app, **settings):
    await connect(admin)
    await poll(app)
    if settings:
        r = await admin.put("/api/modules/outlets/settings", json=settings)
        assert r.status_code == 200, r.text


async def current(c):
    r = await c.get("/api/outlets/current")
    assert r.status_code == 200, r.text
    return r.json()


def outlet(snap, key):
    return next(o for d in snap["devices"] for o in d["outlets"] if o["key"] == key)


async def make_user(admin, make_client, name, role):
    r = await admin.post("/api/users", json={"username": name, "display_name": name, "password": "family-pass-1", "role": role})
    assert r.status_code == 201, r.text
    return await make_client(name, "family-pass-1")


# ---- pure helpers ------------------------------------------------------------------------------------------
def test_rssi_string_and_signal_levels():
    assert logic.parse_rssi("-40") == -40.0 and logic.parse_rssi("-61 dBm") == -61.0 and logic.parse_rssi(-70) == -70.0
    assert logic.parse_rssi(None) is None and logic.parse_rssi("n/a") is None and logic.parse_rssi("0") is None
    assert [logic.signal_quality(v) for v in (-40, -50, -51, -67, -68, -75, -76)] == \
        ["excellent", "excellent", "good", "good", "fair", "fair", "weak"]
    d = logic.diagnostics({"ip": "10.0.0.5"}, ip_attr="IP", rssi_attr="RSSI", ssid_attr="SSID")
    assert d == {"ip": "10.0.0.5", "ssid": None, "rssi_dbm": None, "rssi_raw": None, "signal": None}  # missing is optional


def test_counter_resets_are_never_negative():
    t0 = datetime(2026, 12, 14, 18, tzinfo=UTC)
    pts = [(t0 + timedelta(hours=i), v) for i, v in enumerate([0.0, 0.4, 0.9, None, 1.3, 0.1, 0.3, 0.29, 0.5])]
    # 0.4 + 0.5 + 0.4 (unavailable skipped, not a reset) + 0.1 (reset: the new value) + 0.2 + jitter 0 + 0.2
    deltas = [round(d, 3) for _, d in logic.consumption(pts)]
    assert deltas == [0.4, 0.5, 0.4, 0.1, 0.2, 0.2] and all(d >= 0 for d in deltas)
    days = logic.daily_from_points(pts, CT)
    assert round(sum(days.values()), 3) == 1.8


def test_statistics_days_and_aggregates():
    rows = [{"start": int(datetime(2026, 12, d, 6, tzinfo=UTC).timestamp() * 1000), "change": 0.5} for d in range(1, 15)]
    rows.append({"start": "2026-12-15T06:00:00+00:00", "change": -2.0})  # a corrected statistic: never negative
    days = logic.daily_from_statistics(rows, CT)
    assert days[date(2026, 12, 1)] == 0.5 and days[date(2026, 12, 15)] == 0.0 and len(days) == 15
    agg = logic.aggregate(days, date(2026, 12, 15))
    weeks = {w["start"]: w for w in agg["weekly"]}
    assert weeks["2026-12-07"]["kwh"] == 3.5 and weeks["2026-12-07"]["complete"]  # Mon 7 - Sun 13, all days
    assert weeks["2026-12-14"]["current"] and weeks["2026-12-14"]["complete"]  # complete so far (today)
    assert not weeks["2026-11-30"]["complete"] and weeks["2026-11-30"]["days"] == 6  # history starts mid-week
    assert agg["monthly"][0]["kwh"] == 7.0 and agg["monthly"][0]["complete"] and agg["monthly"][0]["current"]


def test_sun_times_and_schedule_due():
    rise, sset = logic.sun_times(30.392, -97.907, date(2026, 12, 15), CT)  # near Austin, TX
    assert (rise.hour, sset.hour) == (7, 17) and 15 <= rise.minute <= 30 and 30 <= sset.minute <= 45
    assert logic.sun_times(78.2, 15.6, date(2026, 12, 15), ZoneInfo("Arctic/Longyearbyen")) == (None, None)
    at, why = logic.fire_time("sunset", None, -15, date(2026, 12, 15), CT, None)
    assert at is None and "GPS" in why
    at, _ = logic.fire_time("time", "18:30", 0, date(2026, 12, 15), CT, None)
    assert logic.is_due(at, at + timedelta(minutes=2), None, date(2026, 12, 15), 10)
    assert not logic.is_due(at, at + timedelta(minutes=11), None, date(2026, 12, 15), 10)  # too late after a restart
    assert not logic.is_due(at, at + timedelta(minutes=2), date(2026, 12, 15), date(2026, 12, 15), 10)  # once a day
    assert not logic.is_due(at, at - timedelta(seconds=1), None, date(2026, 12, 15), 10)


def test_settings_validation():
    s = outlets.OutletsSettings()
    d = s.devices[0]
    assert [o.key for o in d.outlets] == ["blowups", "holiday_lights"]
    assert [o.icon for o in d.outlets] == ["fan", "string_lights"]
    assert d.energy.power_entity is None and s.schedules == [] and s.show_energy_reset is False
    assert all(not o.auto_off and not o.checklist for o in d.outlets)
    base = s.model_dump(mode="json")
    bad = json.loads(json.dumps(base))
    bad["devices"][0]["outlets"][1]["entity_id"] = BLOWUPS
    with pytest.raises(ValueError, match="one outlet only"):
        outlets.OutletsSettings.model_validate(bad)
    bad = json.loads(json.dumps(base))
    bad["devices"][0]["outlets"][0]["entity_id"] = "light.porch"
    with pytest.raises(ValueError, match="switch"):
        outlets.OutletsSettings.model_validate(bad)
    bad = json.loads(json.dumps(base))
    bad["devices"][0]["outlets"][0] |= {"critical": True, "auto_off": True}
    with pytest.raises(ValueError, match="critical"):
        outlets.OutletsSettings.model_validate(bad)
    with pytest.raises(ValueError, match="time"):
        outlets.ScheduleConfig(key="x", name="X", outlets=["blowups"], trigger="time")


# ---- states, diagnostics and energy ---------------------------------------------------------------------------
async def test_snapshot_maps_the_wyze_plug(admin, app, wyze):
    await setup(admin, app)
    snap = await current(admin)
    assert len(snap["devices"]) == 1
    d = snap["devices"][0]
    assert (d["name"], d["manufacturer"], d["model"], d["status"]) == ("Outdoor Plug", "Wyze", "Outdoor Plug (WLPPO)", "online")
    assert [(o["key"], o["state"]) for o in d["outlets"]] == [("blowups", "off"), ("holiday_lights", "on")]
    # Network diagnostics once per physical device, RSSI string converted to dBm.
    assert d["network"].items() >= {"ip": "10.100.0.79", "ssid": "IdeaLAN", "rssi_dbm": -40.0, "signal": "excellent",
                                    "available": True}.items()
    assert all("network" not in o and "rssi_dbm" not in o for o in d["outlets"])
    # Energy once per device; no power sensor -> no wattage, current or voltage at all.
    e = d["energy"]
    assert e["today"]["value"] == 0.0 and e["total"]["value"] == 0.0 and e["today"]["unit"] == "kWh"
    assert e["power"] is None and e["current"] is None and e["voltage"] is None
    assert e["can_reset"] is False  # hidden by default
    # Only mapped switches: Compass and other switches never become outlets.
    assert {o["entity_id"] for o in d["outlets"]} == {BLOWUPS, LIGHTS}
    assert snap["schedules"] == [] and snap["timers"] == []


async def test_outlets_are_controlled_independently_and_confirmed(admin, app, wyze):
    await setup(admin, app)
    r = await admin.post("/api/outlets/outlets/blowups/command", json={"action": "on"})
    assert r.status_code == 202, r.text
    assert wyze.calls == [("switch", "turn_on", {"entity_id": BLOWUPS})]  # explicit turn_on, never toggle
    snap = await current(admin)
    assert outlet(snap, "blowups")["state"] == "on" and outlet(snap, "blowups")["pending"] is None  # HA confirmed
    assert outlet(snap, "holiday_lights")["state"] == "on"  # untouched
    r = await admin.post("/api/outlets/outlets/holiday_lights/command", json={"action": "off"})
    assert r.status_code == 202
    assert wyze.calls[-1] == ("switch", "turn_off", {"entity_id": LIGHTS})
    snap = await current(admin)
    assert (outlet(snap, "blowups")["state"], outlet(snap, "holiday_lights")["state"]) == ("on", "off")


async def test_pending_until_confirmed_then_not_confirmed(admin, app, wyze, monkeypatch):
    await setup(admin, app, command_timeout_seconds=3)
    wyze.apply = False  # Home Assistant accepts but never reports the new state
    assert (await admin.post("/api/outlets/outlets/blowups/command", json={"action": "on"})).status_code == 202
    o = outlet(await current(admin), "blowups")
    assert o["state"] == "off" and o["pending"]["status"] == "sent" and not o["can_control"]
    # A double tap is not a second command.
    outlets._last_command.clear()
    assert (await admin.post("/api/outlets/outlets/blowups/command", json={"action": "on"})).status_code == 202
    assert len(wyze.calls) == 1
    outlets._pending["blowups"]["sent_at"] -= timedelta(seconds=5)
    o = outlet(await current(admin), "blowups")
    assert o["state"] == "off" and o["pending"]["status"] == "unconfirmed" and "did not report" in o["pending"]["error"]
    assert o["can_control"]  # the user can try again; the real state is shown


async def test_command_failure_is_not_shown_as_success(admin, app, wyze):
    await setup(admin, app)
    wyze.fail = 500
    r = await admin.post("/api/outlets/outlets/blowups/command", json={"action": "on"})
    assert r.status_code == 502 and "Wyze cloud error" in r.json()["detail"]["message"]
    o = outlet(await current(admin), "blowups")
    assert o["state"] == "off" and o["pending"]["status"] == "failed"


async def test_changes_from_ha_or_the_wyze_app_show_up(admin, app, wyze):
    await setup(admin, app)
    changed = await ha.apply_live([wyze.set_state(BLOWUPS, "on")], [], app.state.registry)  # WebSocket event
    assert BLOWUPS in changed
    assert outlet(await current(admin), "blowups")["state"] == "on"


async def test_unavailable_outlets_are_identified_and_locked(admin, app, wyze):
    await setup(admin, app)
    await ha.apply_live([wyze.set_state(LIGHTS, "unavailable")], [], app.state.registry)
    snap = await current(admin)
    o = outlet(snap, "holiday_lights")
    assert o["state"] == "unavailable" and not o["available"] and not o["can_control"] and "unavailable" in o["control_blocked"]
    assert snap["devices"][0]["status"] == "partial" and snap["summary"]["unavailable"] == 1
    r = await admin.post("/api/outlets/outlets/holiday_lights/command", json={"action": "on"})
    assert r.status_code == 409 and wyze.calls == []
    await ha.apply_live([wyze.set_state(LIGHTS, "unknown")], [], app.state.registry)
    assert outlet(await current(admin), "holiday_lights")["state"] == "unknown"


async def test_roles(admin, app, wyze, make_client):
    await setup(admin, app)
    guest = await make_user(admin, make_client, "guest", "viewer")
    kid = await make_user(admin, make_client, "kid", "member")
    assert outlet(await current(guest), "blowups")["can_control"] is False
    assert (await guest.post("/api/outlets/outlets/blowups/command", json={"action": "on"})).status_code == 403
    assert (await kid.post("/api/outlets/outlets/blowups/command", json={"action": "on"})).status_code == 202
    assert (await kid.post("/api/outlets/outlets/blowups/timers", json={"action": "off", "minutes": 30})).status_code == 403


async def test_another_plug_of_another_make_needs_only_settings(admin, app, wyze):
    wyze.states += [st("switch.kasa_ep25_coffee", "off", name="Coffee"),
                    st("sensor.kasa_ep25_power", "4.2", "W", "power", "Kasa power"),
                    st("sensor.kasa_ep25_signal", "-71", "dBm", "signal_strength", "Kasa signal")]
    await setup(admin, app)
    s = outlets.OutletsSettings().model_dump(mode="json")
    s["devices"].append({"key": "kasa", "name": "Galley plug", "manufacturer": "TP-Link", "model": "Kasa EP25",
                         "outlets": [{"key": "coffee", "name": "Coffee maker", "entity_id": "switch.kasa_ep25_coffee", "icon": "coffee"}],
                         "energy": {"power_entity": "sensor.kasa_ep25_power"},
                         "diagnostics": {"rssi_entity": "sensor.kasa_ep25_signal", "ip_attribute": None}})
    r = await admin.put("/api/modules/outlets/settings", json={"devices": s["devices"]})
    assert r.status_code == 200, r.text
    await poll(app)
    snap = await current(admin)
    k = next(d for d in snap["devices"] if d["key"] == "kasa")
    assert k["outlets"][0]["state"] == "off" and k["energy"]["power"]["value"] == 4.2 and k["energy"]["today"] is None
    assert k["network"]["rssi_dbm"] == -71 and k["network"]["signal"] == "fair" and k["network"]["ip"] is None
    assert (await admin.post("/api/outlets/outlets/coffee/command", json={"action": "on"})).status_code == 202
    assert wyze.calls[-1] == ("switch", "turn_on", {"entity_id": "switch.kasa_ep25_coffee"})


async def test_discovery_never_adds_switches(admin, app, wyze):
    await setup(admin, app)
    found = (await admin.get("/api/outlets/discovered")).json()["entities"]
    ids = {e["entity_id"]: e for e in found}
    assert ids[BLOWUPS]["used_by"] == "outlets" and "switch.garage_heater" in ids and ids[DAILY]["device_class"] == "energy"
    assert len((await current(admin))["devices"][0]["outlets"]) == 2


# ---- critical outlets, groups, timers, schedules ----------------------------------------------------------------
async def test_critical_outlets_need_confirmation_and_skip_groups(admin, app, wyze):
    s = outlets.OutletsSettings().model_dump(mode="json")
    s["devices"][0]["outlets"][1]["critical"] = True
    await setup(admin, app, devices=s["devices"],
                groups=[{"key": "outside", "name": "Outside", "outlets": ["blowups", "holiday_lights"]}])
    r = await admin.post("/api/outlets/outlets/holiday_lights/command", json={"action": "off"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "confirm_critical"
    r = await admin.post("/api/outlets/groups/outside/command", json={"action": "on"})
    assert r.json()["sent"] == ["blowups"] and r.json()["skipped"][0]["key"] == "holiday_lights"
    outlets._last_command.clear()
    r = await admin.post("/api/outlets/outlets/holiday_lights/command", json={"action": "off", "confirm_critical": True})
    assert r.status_code == 202


async def test_countdown_timer_runs_on_the_server(admin, app, wyze):
    await setup(admin, app)
    r = await admin.post("/api/outlets/outlets/holiday_lights/timers", json={"action": "off", "minutes": 120})
    assert r.status_code == 201, r.text
    assert len((await current(admin))["timers"]) == 1
    reg = app.state.registry
    async with db.session() as session:
        assert await outlets.run_due(session, reg) == []  # not yet
        ran = await outlets.run_due(session, reg, datetime.now(UTC) + timedelta(minutes=121))
    assert len(ran) == 1 and wyze.calls[-1] == ("switch", "turn_off", {"entity_id": LIGHTS})
    async with db.session() as session:
        t = (await session.execute(outlets.select(OutletTimer))).scalars().one()
        assert t.status == "done"
    # A countdown missed by more than the grace period (server down) is skipped, not run late.
    r = await admin.post("/api/outlets/outlets/blowups/timers", json={"action": "on", "minutes": 5})
    async with db.session() as session:
        assert await outlets.run_due(session, reg, datetime.now(UTC) + timedelta(hours=2)) == []
        t = await session.get(OutletTimer, outlets.uuid.UUID(r.json()["id"]))
        assert t.status == "expired"


async def test_schedules_are_off_by_default_and_run_once_a_day(admin, app, wyze):
    sched = {"key": "eve", "name": "Evening lights", "action": "on", "outlets": ["holiday_lights"], "trigger": "time",
             "at": "18:00", "enabled": False}
    await setup(admin, app, schedules=[sched])
    await ha.apply_live([wyze.set_state(LIGHTS, "off")], [], app.state.registry)
    reg = app.state.registry
    six = datetime(2026, 12, 15, 18, 1, tzinfo=CT)
    async with db.session() as session:
        assert await outlets.run_due(session, reg, six) == []  # not enabled
    sched["enabled"] = True
    assert (await admin.put("/api/modules/outlets/settings", json={"schedules": [sched]})).status_code == 200
    async with db.session() as session:
        assert await outlets.run_due(session, reg, six) == ["schedule:eve"]
        assert await outlets.run_due(session, reg, six + timedelta(minutes=1)) == []
        run = await session.get(OutletRun, "schedule:eve")
        assert run.last_run_on == date(2026, 12, 15) and "1 sent" in run.last_result
    assert wyze.calls == [("switch", "turn_on", {"entity_id": LIGHTS})]
    sv = (await current(admin))["schedules"][0]
    assert sv["enabled"] and sv["next_run"] is not None


async def test_sunset_schedule_uses_gps_position(admin, app, wyze):
    from rvcc.modules.control_center import telemetry

    sched = {"key": "dusk", "name": "Dusk", "action": "on", "outlets": ["blowups"], "trigger": "sunset",
             "offset_minutes": 0, "enabled": True}
    await setup(admin, app, schedules=[sched])
    assert (await current(admin))["schedules"][0]["problem"].startswith("No GPS")
    async with db.session() as session:
        await telemetry.write(session, "location", [telemetry.Reading(
            "location.fix", {"latitude": 30.392, "longitude": -97.907, "timezone": "America/Chicago"}, source="gpsd")],
            broadcast=False)
    snap = await current(admin)
    nxt = datetime.fromisoformat(snap["schedules"][0]["next_run"]).astimezone(CT)
    assert nxt.hour == 17 and snap["settings"]["timezone"] == "America/Chicago" and snap["settings"]["has_position"]


# ---- checklist ----------------------------------------------------------------------------------------------------
async def test_checklist_auto_off_only_where_enabled(admin, app, wyze):
    s = outlets.OutletsSettings().model_dump(mode="json")
    s["devices"][0]["outlets"][0] |= {"checklist": True, "auto_off": True}  # blowups
    s["devices"][0]["outlets"][1] |= {"checklist": True, "checklist_note": "Disconnect and store"}  # lights: no auto-off
    await setup(admin, app, devices=s["devices"])
    await ha.apply_live([wyze.set_state(BLOWUPS, "on")], [], app.state.registry)
    body = {"stages": [{"id": "prep", "name": "Prep", "groups": [], "tasks": [{"id": "pack", "title": "Pack", "depends_on": [],
                                                                                "required": True, "safety_critical": False, "group": None}]},
                       {"id": "breakdown", "name": "Breakdown", "groups": [], "tasks": [{"id": "hose", "title": "Hose", "depends_on": [],
                                                                                         "required": True, "safety_critical": False, "group": None}]}]}
    t = (await admin.post("/api/checklist/templates", json={"name": "Trip", "kind": "custom", "content": body})).json()
    assert (await admin.post(f"/api/checklist/templates/{t['id']}/publish", json={"notes": "v1"})).status_code == 200
    cycle = (await admin.post("/api/checklist/cycles", json={"template_id": t["id"]})).json()
    reg = app.state.registry
    async with db.session() as session:
        assert await outlets.checklist_auto_off(session, reg) is None  # still in Prep
    view = (await admin.get("/api/outlets/checklist")).json()
    assert [o["key"] for o in view["outlets"]] == ["blowups", "holiday_lights"] and not view["at_auto_off_stage"]
    assert "does not mean it has been unplugged" in view["off_note"]
    task = cycle["stages"][0]["tasks"][0]
    assert (await admin.post(f"/api/checklist/tasks/{task['id']}/state", json={"state": "complete", "version": task["version"]})).status_code == 200
    assert (await admin.post(f"/api/checklist/cycles/{cycle['id']}/stages/{cycle['stages'][0]['id']}/complete")).status_code == 200
    async with db.session() as session:
        r = await outlets.checklist_auto_off(session, reg)
        assert r == {"sent": ["blowups"], "skipped": []}
        assert await outlets.checklist_auto_off(session, reg) is None  # once per trip
    assert wyze.calls == [("switch", "turn_off", {"entity_id": BLOWUPS})]  # never the lights
    view = (await admin.get("/api/outlets/checklist")).json()
    assert view["at_auto_off_stage"] and "1 sent" in view["auto_off_result"]


# ---- energy history and reset ----------------------------------------------------------------------------------------
async def test_energy_history_from_statistics_then_history(admin, app, wyze, monkeypatch):
    await setup(admin, app)
    sent = []

    async def stats(url, token, payload, timeout=10.0):
        sent.append(payload)
        start = datetime.now(UTC).replace(hour=6, minute=0, second=0, microsecond=0) - timedelta(days=2)
        return {TOTAL: [{"start": int((start + timedelta(days=i)).timestamp() * 1000), "change": 0.25 * i} for i in range(3)]}

    monkeypatch.setattr(hws, "request", stats)
    r = (await admin.get("/api/outlets/devices/outdoor_plug/energy")).json()
    assert r["source"] == "statistics" and r["entity_id"] == TOTAL and len(r["daily"]) == 3
    assert sent[0]["type"] == "recorder/statistics_during_period" and sent[0]["types"] == ["change"] and sent[0]["period"] == "day"

    outlets._reset()

    async def broken(*a, **k):
        raise AdapterError("Home Assistant WebSocket not reachable")

    monkeypatch.setattr(hws, "request", broken)
    t0 = datetime.now(UTC) - timedelta(hours=30)
    wyze.history = [[{"entity_id": TOTAL, "state": v, "last_changed": (t0 + timedelta(hours=i)).isoformat()}
                     for i, v in enumerate(["5.0", "5.5", "unavailable", "6.0", "0.2", "0.4"])]]
    r = (await admin.get("/api/outlets/devices/outdoor_plug/energy")).json()
    assert r["source"] == "history" and round(sum(d["kwh"] for d in r["daily"]), 3) == 1.4  # 0.5 + 0.5 + 0.2 + 0.2


async def test_energy_reset_hidden_then_confirmed(admin, app, wyze, make_client):
    await setup(admin, app)
    r = await admin.post("/api/outlets/devices/outdoor_plug/energy-reset", json={"confirm": "RESET"})
    assert r.status_code == 403 and wyze.calls == []
    assert (await admin.put("/api/modules/outlets/settings", json={"show_energy_reset": True})).status_code == 200
    assert (await current(admin))["devices"][0]["energy"]["can_reset"] is True
    adult = await make_user(admin, make_client, "parent", "adult")
    assert (await current(adult))["devices"][0]["energy"]["can_reset"] is False
    assert (await adult.post("/api/outlets/devices/outdoor_plug/energy-reset", json={"confirm": "RESET"})).status_code == 403
    assert (await admin.post("/api/outlets/devices/outdoor_plug/energy-reset", json={"confirm": "yes"})).status_code == 400
    r = await admin.post("/api/outlets/devices/outdoor_plug/energy-reset", json={"confirm": "RESET"})
    assert r.status_code == 200 and wyze.calls == [("button", "press", {"entity_id": RESET})]


async def test_positions(admin, app, wyze):
    await setup(admin, app)
    r = await admin.put("/api/outlets/positions", json={"positions": {"blowups": {"x": 10, "y": 80}}})
    assert r.status_code == 200, r.text
    assert outlet(await current(admin), "blowups")["floorplan"] == {"x": 10.0, "y": 80.0}
    assert (await admin.put("/api/outlets/positions", json={"positions": {"nope": None}})).status_code == 404


def test_button_press_is_allow_listed_for_buttons_only():
    ha._check_service("button", "press", {"entity_id": RESET})
    with pytest.raises(ha.NotAllowed):
        ha._check_service("button", "press", {"entity_id": BLOWUPS})
    with pytest.raises(ha.NotAllowed):
        ha._check_service("switch", "toggle", {"entity_id": BLOWUPS})
