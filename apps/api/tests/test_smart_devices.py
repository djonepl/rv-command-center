"""Smart devices (0.27.0): Lukas's IKEA Matter-over-Thread sensors and desk lamp, against a mocked Home Assistant.

Entity ids and sample readings are the ones from Lukas's message (2026-12-18). Nothing here talks to real
hardware: leaks, open hatches, announcements and firmware are all simulated.
"""

import json
import uuid
from datetime import timedelta
from functools import partial
from urllib.parse import unquote

import httpx
import pytest
from sqlalchemy import select

from rvcc.adapters import AdapterError
from rvcc.adapters import homeassistant_ws as hws
from rvcc.adapters.homeassistant import HAClient
from rvcc.db import db
from rvcc.modules import announcements as ann
from rvcc.modules import compass
from rvcc.modules import homeassistant as ha
from rvcc.modules import smart_devices as sd
from rvcc.modules.alerts import rules as alert_rules
from rvcc.modules.compass import history as hist
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.smart_devices import discovery, kinds
from rvcc.modules.smart_devices import logic as lg
from rvcc.modules.smart_devices.models import SmartDevice, SmartEvent, SmartSample
from rvcc.modules.smart_devices.seed import INITIAL_DEVICES

from .test_compass import FakeCompassArgus, compass_states
from .test_homeassistant import TOKEN, argus_states, connect, iso, poll, st

MB = "bedroom_master_bedroom_temperature"
BR = "bunk_room_bunk_room_temperature"
KITCHEN_LEAK = "binary_sensor.kitchen_kitchen_cabinet_water_leak"
SINK_LEAK = "binary_sensor.master_bathroom_master_bathroom_sink_water_leak"
HATCH = "binary_sensor.outside_outside_kitchen"
LAMP = "light.bedroom_desk_lamp"
LAMP_PO = "number.bedroom_desk_lamp_power_on_color_temperature"
KITCHEN_SPK = "media_player.kitchen_kitchen"


def climate(base, name, temp, hum, volt, fw_installed, fw_latest=None):
    return [
        st(f"sensor.{base}_temperature", temp, "°F", "temperature", f"{name} Temperature"),
        st(f"sensor.{base}_humidity", hum, "%", "humidity", f"{name} Humidity"),
        st(f"sensor.{base}_battery", 100, "%", "battery", f"{name} Battery"),
        st(f"binary_sensor.{base}_battery", "off", None, "battery", f"{name} Battery"),
        st(f"sensor.{base}_battery_voltage", volt, "V", "voltage", f"{name} Battery voltage"),
        st(f"sensor.{base}_battery_type", "AAA", None, None, f"{name} Battery type"),
        st(f"sensor.{base}_battery_quantity", 2, None, None, f"{name} Battery quantity"),
        st(f"update.{base}_firmware", "on" if fw_latest and fw_latest != fw_installed else "off", None, "firmware",
           f"{name} Firmware", installed_version=fw_installed, latest_version=fw_latest or fw_installed),
        st(f"button.{base}_identify_1", "unknown", None, "identify", f"{name} Identify 1"),
        st(f"button.{base}_identify_2", "unknown", None, "identify", f"{name} Identify 2"),
    ]


def matter_states():
    return [
        *climate(MB, "Master Bedroom Temperature", 74.624, 39.46, 3.244, "1.0.21", "1.2.2"),
        *climate(BR, "Bunk Room Temperature", 73.526, 40.65, 3.300, "1.2.2"),
        st(KITCHEN_LEAK, "off", None, "moisture", "Kitchen Cabinet Water leak"),
        st("sensor.kitchen_kitchen_cabinet_battery", 100, "%", "battery", "Kitchen Cabinet Battery"),
        st("binary_sensor.kitchen_kitchen_cabinet_battery", "off", None, "battery", "Kitchen Cabinet Battery"),
        st(SINK_LEAK, "off", None, "moisture", "Master Bathroom Sink Water leak"),
        st("sensor.master_bathroom_master_bathroom_sink_battery", 100, "%", "battery", "Sink Battery"),
        st("binary_sensor.master_bathroom_master_bathroom_sink_battery", "off", None, "battery", "Sink Battery"),
        st(HATCH, "off", None, "door", "Outside Kitchen"),
        st("sensor.outside_outside_kitchen_battery", 100, "%", "battery", "Outside Kitchen Battery"),
        st("binary_sensor.outside_outside_kitchen_battery", "off", None, "battery", "Outside Kitchen Battery"),
        st(LAMP, "on", None, None, "Desk Lamp", min_color_temp_kelvin=1801, max_color_temp_kelvin=6535,
           supported_color_modes=["color_temp", "hs", "xy"], color_mode="color_temp", brightness=255,
           color_temp_kelvin=2702, hs_color=[28.391, 65.659], rgb_color=[255, 167, 88], xy_color=[0.524, 0.388],
           supported_features=32),
        st(LAMP_PO, 0, "K", None, "Desk Lamp Power-on color temperature", min=0, max=6535, step=1),
        # Temperatures that are equipment, never indoor climate:
        st("sensor.basement_tbb_solar_charger_internal_temperature", 88, "°F", "temperature", "TBB internal temperature"),
        st("sensor.blink_front_temperature", 51, "°F", "temperature", "Front camera temperature"),
        st(KITCHEN_SPK, "playing", name="Kitchen"), st("tts.piper", "unknown", name="Piper"),
    ]


class FakeMatterArgus(FakeCompassArgus):
    """Home Assistant with the Matter devices. Lights take color commands; number/button calls are recorded."""

    def handler(self, request):
        if request.method == "POST" and request.url.path.startswith("/api/services/"):
            _, _, _, domain, service = request.url.path.split("/")
            if domain in ("light", "number", "button", "media_player"):
                if request.headers.get("Authorization") != f"Bearer {TOKEN}":
                    return httpx.Response(401)
                data = json.loads(request.content)
                self.calls.append((domain, service, data))
                changed = []
                for s in self.states:
                    if s["entity_id"] != data.get("entity_id"):
                        continue
                    a = s["attributes"]
                    if domain == "number":
                        s["state"] = str(data["value"])
                    elif domain == "light" and service == "turn_off":
                        s["state"] = "off"
                    elif domain == "light":
                        s["state"] = "on"
                        if "brightness_pct" in data:
                            a["brightness"] = round(data["brightness_pct"] * 255 / 100)
                        if "hs_color" in data:
                            a.update(color_mode="hs", hs_color=data["hs_color"], color_temp_kelvin=None)
                        if "color_temp_kelvin" in data:
                            a.update(color_mode="color_temp", color_temp_kelvin=data["color_temp_kelvin"])
                    s["last_updated"] = s["last_reported"] = iso(ha_cache.now())
                    changed.append(s)
                return httpx.Response(200, json=changed)
        return super().handler(request)


@pytest.fixture
def argus(monkeypatch):
    fake = FakeMatterArgus(argus_states() + compass_states() + matter_states())
    monkeypatch.setattr(ha, "HAClient", partial(HAClient, transport=httpx.MockTransport(fake.handler)))
    ha._backoff["until"] = 0.0
    ha.live.update(state="off", since=None, last_event_at=None, last_error=None, events=0, failures=0)
    compass._pending.clear()
    compass._last_command.clear()
    compass._import_tried.add("*")
    hist._last.clear()
    hist._loaded.clear()
    sd._sample_last.clear()
    sd._import_tried.clear()
    sd._threshold_since.clear()
    discovery._cache.update(at=0.0, data=None, error=None)

    async def no_registry(*a, **k):
        raise AdapterError("no registry in this test")

    monkeypatch.setattr(hws, "request", no_registry)
    return fake


def set_state(fake, eid, value, **attrs):
    for s in fake.states:
        if s["entity_id"] == eid:
            s["state"] = str(value)
            s["attributes"].update(attrs)
            s["last_updated"] = s["last_reported"] = iso(ha_cache.now())


async def seed():
    """The migration's starting devices (tests truncate tables, so insert them again)."""
    async with db.session() as s:
        for i, d in enumerate(INITIAL_DEVICES):
            s.add(SmartDevice(id=uuid.uuid4(), key=d["key"], name=d["name"], room=d["room"], device_type=d["device_type"],
                              enabled=True, position=(i + 1) * 10, manufacturer=d.get("manufacturer", ""),
                              model=d.get("model", ""), integration=d.get("integration", ""), entities=d["entities"],
                              config=d.get("config", {}), runtime={}))
        await s.commit()


async def setup(admin, app):
    await connect(admin)
    await seed()
    await poll(app)


async def current(admin):
    r = await admin.get("/api/smart-devices/current")
    assert r.status_code == 200, r.text
    return r.json()


def by_key(snap):
    return {d["key"]: d for d in snap["devices"]}


async def alerts(admin):
    assert (await admin.post("/api/alerts/evaluate")).status_code == 204
    await alert_rules.wait_for_actions()
    return {a["key"]: a for a in (await admin.get("/api/alerts")).json()}


# ---- pure logic -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("eid,dc,unit,role", [
    ("sensor.bedroom_master_bedroom_temperature_temperature", "temperature", "°F", "temperature"),
    ("sensor.x_humidity", "humidity", "%", "humidity"),
    ("sensor.x_battery", "battery", "%", "battery"),
    ("binary_sensor.x_battery", "battery", None, "battery_low"),
    ("sensor.x_battery_voltage", "voltage", "V", "battery_voltage"),
    ("sensor.inverter_voltage", "voltage", "V", None),
    ("sensor.x_battery_type", None, None, "battery_type"),
    ("sensor.x_battery_quantity", None, None, "battery_quantity"),
    ("update.x_firmware", "firmware", None, "firmware"),
    ("button.x_identify_2", "identify", None, "identify"),
    ("binary_sensor.x_water_leak", "moisture", None, "leak"),
    ("binary_sensor.outside_outside_kitchen", "door", None, "contact"),
    ("binary_sensor.y", "window", None, "contact"),
    ("binary_sensor.y", "opening", None, "contact"),
    ("binary_sensor.y", "motion", None, None),
    ("light.desk", None, None, None),
])
def test_roles_from_home_assistant_attributes(eid, dc, unit, role):
    assert kinds.classify(eid, dc, unit) == role


def test_battery_status_binary_warning_wins():
    assert lg.battery_status(100, True, True, 30, 15) == "low"
    assert lg.battery_status(31, False, True, 30, 15) == "normal"
    assert lg.battery_status(30, None, False, 30, 15) == "warning"
    assert lg.battery_status(16, None, False, 30, 15) == "warning"
    assert lg.battery_status(15, None, False, 30, 15) == "critical"
    assert lg.battery_status(None, None, True, 30, 15) == "unknown"
    assert lg.battery_status(None, False, True, 30, 15) == "normal"


def test_leak_latches_through_offline_until_dry():
    t = ha_cache.now()
    rt, ev = lg.leak_transition({}, "dry", t)
    assert ev is None and not rt.get("active")
    rt, ev = lg.leak_transition(rt, "wet", t)
    assert ev == "started" and rt["active"]
    rt, ev = lg.leak_transition(rt, "wet", t + timedelta(seconds=30))
    assert ev is None  # no repeat on refresh
    rt, ev = lg.leak_transition(rt, "offline", t + timedelta(minutes=1))
    assert ev is None and rt["active"] and rt["latched_offline"]
    rt, ev = lg.leak_transition(rt, "unknown", t + timedelta(minutes=2))
    assert rt["active"]
    rt, ev = lg.leak_transition(rt, "dry", t + timedelta(minutes=3))
    assert ev == "ended" and not rt["active"]


def test_contact_offline_never_counts_as_closed():
    t = ha_cache.now()
    rt, ev = lg.contact_transition({}, "open", t)
    assert ev == "opened"
    rt, ev = lg.contact_transition(rt, "offline", t)
    assert ev is None and rt["state_known"] == "open"
    rt, ev = lg.contact_transition(rt, "closed", t)
    assert ev == "closed" and rt["open_since"] is None
    assert lg.readiness("offline") == "unverified" and lg.readiness("unknown") == "unverified"
    assert lg.overall_readiness(["ok", "unverified"]) == "unverified"
    assert lg.overall_readiness(["ok", "warning", "unverified"]) == "not_ready"
    assert lg.overall_readiness(["ok"]) == "ready"


def test_averages_skip_unavailable():
    assert lg.average([20.0, None, 22.0]) == 21.0
    assert lg.average([None]) is None
    assert lg.stats([]) == {"min": None, "max": None, "avg": None, "count": 0}


# ---- acceptance: environmental sensors -----------------------------------------------------------------------
async def test_environment_sensors_show_combined_fahrenheit_readings(admin, app, argus):
    await setup(admin, app)
    snap = await current(admin)
    d = by_key(snap)
    mb, br = d["master_bedroom_climate"], d["bunk_room_climate"]
    # One physical device each, with both readings.
    assert len([v for v in snap["devices"] if v["device_type"] == "climate"]) == 2
    assert mb["climate"]["temperature"] == 74.6 and mb["climate"]["unit"] == "°F" and mb["climate"]["humidity"] == 39.5
    assert br["climate"]["temperature"] == 73.5 and br["climate"]["humidity"] == 40.6
    assert mb["availability"] == "online" and mb["last_reported"]
    b = mb["battery"]
    assert (b["percent"], b["status"], b["voltage"], b["type"], b["quantity"]) == (100, "normal", 3.244, "AAA", 2)
    assert mb["firmware"]["installed_version"] == "1.0.21" and mb["firmware"]["latest_version"] == "1.2.2"
    assert mb["firmware"]["update_available"] is True and br["firmware"]["update_available"] is False
    assert sorted(mb["identify"]) == [f"button.{MB}_identify_1", f"button.{MB}_identify_2"]
    assert snap["average"]["temperature"] == 74.1 and snap["average"]["count"] == 2
    # Firmware is never installed.
    assert not any(c[0] == "update" for c in argus.calls)


async def test_unavailable_sensor_keeps_last_reading_labelled_and_leaves_the_average(admin, app, argus):
    await setup(admin, app)
    async with db.session() as s:
        await sd.process(s, app.state.registry)
    set_state(argus, f"sensor.{MB}_temperature", "unavailable")
    set_state(argus, f"sensor.{MB}_humidity", "unavailable")
    await poll(app)
    snap = await current(admin)
    mb = by_key(snap)["master_bedroom_climate"]
    assert mb["availability"] == "unavailable" and mb["climate"]["temperature"] is None
    assert mb["climate"]["last_known_temperature"] == 74.6 and mb["climate"]["last_known_temperature_at"]
    assert snap["average"]["temperature"] == 73.5  # only the bunk room


async def test_history_comes_from_recorded_samples_only(admin, app, argus):
    await setup(admin, app)
    r = await admin.get("/api/smart-devices/devices/master_bedroom_climate/history?range=1h")
    assert r.status_code == 200
    t = r.json()["series"]["temperature"]
    assert len(t["points"]) == 1 and t["points"][0][1] == 74.6 and t["min"] == t["max"] == 74.6
    # Unchanged values within a minute are not written again.
    await poll(app)
    async with db.session() as s:
        n = len((await s.execute(select(SmartSample))).scalars().all())
    assert n == 4  # two sensors, temperature and humidity, once each
    for rng in ("6h", "24h", "7d", "30d"):
        assert (await admin.get(f"/api/smart-devices/devices/bunk_room_climate/history?range={rng}")).status_code == 200


async def test_identify_presses_buttons_only(admin, app, argus):
    await setup(admin, app)
    r = await admin.post("/api/smart-devices/devices/master_bedroom_climate/identify")
    assert r.status_code == 200, r.text
    assert [c[:2] for c in argus.calls] == [("button", "press")] * 2


# ---- acceptance: water leaks ---------------------------------------------------------------------------------
async def test_leak_sensors_dry_independently_and_a_leak_is_located(admin, app, argus):
    await setup(admin, app)
    d = by_key(await current(admin))
    assert d["kitchen_cabinet_leak"]["leak"]["state"] == "dry" and d["master_bathroom_sink_leak"]["leak"]["label"] == "Dry"
    set_state(argus, SINK_LEAK, "on")
    await poll(app)
    d = by_key(await current(admin))
    assert d["master_bathroom_sink_leak"]["leak"]["active"] and d["master_bathroom_sink_leak"]["status"] == "critical"
    assert d["kitchen_cabinet_leak"]["leak"]["state"] == "dry"
    a = await alerts(admin)
    leak = a["smart:leak:master_bathroom_sink_leak"]
    assert leak["severity"] == "critical" and leak["title"] == "Water leak: Master Bathroom Sink"
    assert "smart:leak:kitchen_cabinet_leak" not in a
    # Acknowledging does not clear it.
    assert (await admin.post(f"/api/alerts/{leak['id']}/ack")).status_code == 200
    a = await alerts(admin)
    assert "smart:leak:master_bathroom_sink_leak" in a and a["smart:leak:master_bathroom_sink_leak"]["acknowledged_at"]
    ev = (await admin.get("/api/smart-devices/devices/master_bathroom_sink_leak/events")).json()["events"]
    assert len(ev) == 1 and ev[0]["kind"] == "leak" and ev[0]["ongoing"]


async def test_wet_sensor_that_goes_offline_keeps_the_leak_until_dry(admin, app, argus):
    await setup(admin, app)
    set_state(argus, KITCHEN_LEAK, "on")
    await poll(app)
    set_state(argus, KITCHEN_LEAK, "unavailable")
    await poll(app)
    v = by_key(await current(admin))["kitchen_cabinet_leak"]
    assert v["leak"]["state"] == "offline" and v["leak"]["active"] and v["leak"]["latched_offline"]
    a = await alerts(admin)
    assert "offline" in a["smart:leak:kitchen_cabinet_leak"]["detail"]
    set_state(argus, KITCHEN_LEAK, "off")
    await poll(app)
    a = await alerts(admin)
    assert "smart:leak:kitchen_cabinet_leak" not in a
    async with db.session() as s:
        ev = (await s.execute(select(SmartEvent))).scalars().one()
    assert ev.ended_at is not None and ev.note == "Confirmed dry"


async def test_offline_leak_sensor_is_never_dry(admin, app, argus):
    set_state(argus, SINK_LEAK, "unavailable")
    await setup(admin, app)
    v = by_key(await current(admin))["master_bathroom_sink_leak"]
    assert v["leak"]["state"] == "offline" and v["leak"]["label"] == "Offline" and v["status"] == "offline"
    a = await alerts(admin)
    assert a["smart:offline:master_bathroom_sink_leak"]["severity"] == "warning"


async def test_leak_is_spoken_once_with_its_location(admin, app, argus):
    await setup(admin, app)
    from .test_announcements import dest, drain, play

    r = await admin.post("/api/modules/announcements/enable")
    assert r.status_code == 200
    r = await admin.put("/api/modules/announcements/settings", json={"destinations": [dest(modules=["smart_devices"])]})
    assert r.status_code == 200, r.text
    ann._reset()
    await drain()
    set_state(argus, SINK_LEAK, "on")
    await poll(app)
    await alerts(admin)
    await drain()
    await play(app)
    said = [unquote(c[2]["media_content_id"].split("message=", 1)[1]) for c in argus.calls if c[:2] == ("media_player", "play_media")]
    assert said == ["Warning. Water leak detected under the master bathroom sink."]
    # Refreshes do not repeat it.
    await poll(app)
    await alerts(admin)
    await drain()
    await play(app)
    assert len([c for c in argus.calls if c[1] == "play_media"]) == 1


async def test_device_announce_off_silences_it(admin, app, argus):
    await setup(admin, app)
    from .test_announcements import dest, drain, play

    await admin.post("/api/modules/announcements/enable")
    await admin.put("/api/modules/announcements/settings", json={"destinations": [dest(modules=["smart_devices"])]})
    ann._reset()
    r = await admin.patch("/api/smart-devices/devices/kitchen_cabinet_leak", json={"config": {"announce": "off"}})
    assert r.status_code == 200, r.text
    await drain()
    set_state(argus, KITCHEN_LEAK, "on")
    await poll(app)
    assert "smart:leak:kitchen_cabinet_leak" in await alerts(admin)
    await drain()
    await play(app)
    assert not [c for c in argus.calls if c[1] == "play_media"]


async def test_open_hatch_and_offline_sensor_are_not_announced_by_default(admin, app, argus):
    await setup(admin, app)
    from .test_announcements import dest, drain, play

    await admin.post("/api/modules/announcements/enable")
    await admin.put("/api/modules/announcements/settings", json={"destinations": [dest(modules=["smart_devices"])]})
    ann._reset()
    await drain()
    # The hatch opens and stays open; no left-open alert is configured by default.
    set_state(argus, HATCH, "on")
    await poll(app)
    async with db.session() as s:
        d = (await s.execute(select(SmartDevice).where(SmartDevice.key == "outside_kitchen_hatch"))).scalar_one()
        d.runtime = {**d.runtime, "contact": {**d.runtime["contact"],
                                              "open_since": (ha_cache.now() - timedelta(hours=2)).isoformat()}}
        await s.commit()
    assert "smart:open:outside_kitchen_hatch" not in await alerts(admin)
    # A leak sensor drops off the network and comes back, twice: its offline alert is not spoken.
    for _ in range(2):
        set_state(argus, SINK_LEAK, "unavailable")
        await poll(app)
        assert "smart:offline:master_bathroom_sink_leak" in await alerts(admin)
        await drain()
        set_state(argus, SINK_LEAK, "off")
        await poll(app)
        await alerts(admin)
        await drain()
    # Even with a left-open time set, the open alert stays silent unless the device is set to "Always".
    await admin.patch("/api/smart-devices/devices/outside_kitchen_hatch", json={"config": {"left_open_minutes": 10}})
    assert "smart:open:outside_kitchen_hatch" in await alerts(admin)
    await drain()
    await play(app)
    assert not [c for c in argus.calls if c[1] == "play_media"]


# ---- acceptance: hatch and travel readiness ------------------------------------------------------------------
async def test_hatch_open_closed_left_open_and_readiness(admin, app, argus):
    await setup(admin, app)
    # No automatic left-open alert since 0.27.2; an admin can still set one per device.
    r = await admin.patch("/api/smart-devices/devices/outside_kitchen_hatch", json={"config": {"left_open_minutes": 10}})
    assert r.status_code == 200, r.text
    snap = await current(admin)
    h = by_key(snap)["outside_kitchen_hatch"]
    assert h["contact"]["state"] == "closed" and snap["readiness"]["status"] == "ready"
    set_state(argus, HATCH, "on")
    await poll(app)
    snap = await current(admin)
    h = by_key(snap)["outside_kitchen_hatch"]
    assert h["contact"]["state"] == "open" and h["contact"]["open_since"] and snap["readiness"]["status"] == "not_ready"
    assert "smart:open:outside_kitchen_hatch" not in await alerts(admin)  # 10 minutes not passed
    async with db.session() as s:
        d = (await s.execute(select(SmartDevice).where(SmartDevice.key == "outside_kitchen_hatch"))).scalar_one()
        d.runtime = {**d.runtime, "contact": {**d.runtime["contact"],
                                              "open_since": (ha_cache.now() - timedelta(minutes=11)).isoformat()}}
        await s.commit()
    a = await alerts(admin)
    assert a["smart:open:outside_kitchen_hatch"]["title"] == "Outside Kitchen Hatch is open"
    set_state(argus, HATCH, "unavailable")
    await poll(app)
    r = (await admin.get("/api/smart-devices/readiness")).json()
    assert r["status"] == "unverified" and r["items"][0]["readiness"] == "unverified"
    set_state(argus, HATCH, "off")
    await poll(app)
    ev = (await admin.get("/api/smart-devices/devices/outside_kitchen_hatch/events")).json()["events"]
    assert ev[0]["kind"] == "open" and not ev[0]["ongoing"]
    # Excluded from travel readiness on request.
    await admin.patch("/api/smart-devices/devices/outside_kitchen_hatch", json={"config": {"travel_readiness": False}})
    assert (await admin.get("/api/smart-devices/readiness")).json()["status"] == "none"


# ---- batteries ---------------------------------------------------------------------------------------------
async def test_battery_view_sorted_lowest_first_and_binary_warning_wins(admin, app, argus):
    set_state(argus, "sensor.kitchen_kitchen_cabinet_battery", 22)
    set_state(argus, "binary_sensor.outside_outside_kitchen_battery", "on")  # HA says low at 100 %
    await setup(admin, app)
    r = await admin.get("/api/smart-devices/batteries")
    items = r.json()["items"]
    assert items[0]["key"] == "outside_kitchen_hatch" and items[0]["battery_status"] == "low"
    assert items[1]["key"] == "kitchen_cabinet_leak" and items[1]["battery_status"] == "warning"
    assert any(i["source"] == "propane" for i in items)  # Mopeka sensors are battery devices too
    a = await alerts(admin)
    assert a["smart:battery:outside_kitchen_hatch"]["severity"] == "warning"
    assert a["smart:battery:kitchen_cabinet_leak"]["severity"] == "info"


# ---- discovery and adding devices through the UI -------------------------------------------------------------
async def test_discovery_groups_by_entity_id_and_skips_equipment_temperatures(admin, app, argus):
    await connect(admin)
    await poll(app)
    r = await admin.get("/api/smart-devices/discover")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "entity_id"
    c = {x["id"]: x for x in body["candidates"]}
    mb = c[f"name:{MB}"]
    assert mb["suggested_type"] == "climate"
    assert mb["entities"]["temperature"] == [f"sensor.{MB}_temperature"] and mb["entities"]["humidity"]
    assert set(mb["entities"]) >= {"battery", "battery_low", "battery_voltage", "battery_type", "battery_quantity",
                                   "firmware", "identify"}
    assert c["name:kitchen_kitchen_cabinet"]["suggested_type"] == "leak"
    assert c["name:outside_outside_kitchen"]["suggested_type"] == "hatch"
    names = " ".join(c)
    assert "tbb" not in names and "blink" not in names and "pro_check" not in names
    allc = (await admin.get("/api/smart-devices/discover?include_all=true")).json()["candidates"]
    tbb = [x for x in allc if "tbb" in x["id"]]
    assert tbb and tbb[0]["excluded"] and tbb[0]["suggested_type"] is None
    q = (await admin.get("/api/smart-devices/discover?q=bunk&capability=humidity")).json()["candidates"]
    assert [x["id"] for x in q] == [f"name:{BR}"]


async def test_discovery_uses_the_device_registry_when_available(admin, app, argus, monkeypatch):
    await connect(admin)
    await poll(app)

    async def registry(url, token, payload, timeout=10):
        if payload["type"] == "config/device_registry/list":
            return [{"id": "dev1", "name": "Pantry sensor", "manufacturer": "Aqara", "model": "W100", "area_id": "kitchen"}]
        if payload["type"] == "config/entity_registry/list":
            return [{"entity_id": f"sensor.{MB}_temperature", "device_id": "dev1", "platform": "matter"},
                    {"entity_id": f"sensor.{MB}_humidity", "device_id": "dev1", "platform": "matter"},
                    {"entity_id": f"sensor.{MB}_battery_voltage", "device_id": "dev1", "platform": "matter",
                     "entity_category": "diagnostic"}]
        return [{"area_id": "kitchen", "name": "Kitchen"}]

    monkeypatch.setattr(hws, "request", registry)
    body = (await admin.get("/api/smart-devices/discover")).json()
    assert body["source"] == "registry"
    dev = next(x for x in body["candidates"] if x["id"] == "ha:dev1")
    assert (dev["name"], dev["manufacturer"], dev["area"], dev["integration"]) == ("Pantry sensor", "Aqara", "Kitchen", "matter")
    assert dev["suggested_type"] == "climate" and dev["entities"]["battery_voltage"]


async def test_add_edit_place_and_remove_a_new_device_without_code(admin, app, argus):
    argus.states += [st("sensor.pantry_temperature", 68.0, "°F", "temperature", "Pantry Temperature"),
                     st("binary_sensor.fridge_door", "off", None, "door", "Fridge door")]
    await setup(admin, app)
    r = await admin.post("/api/smart-devices/devices", json={
        "name": "Pantry", "room": "Kitchen", "device_type": "temperature",
        "entities": {"temperature": "sensor.pantry_temperature"}, "config": {"temperature_high": 85}})
    assert r.status_code == 201, r.text
    key = r.json()["key"]
    v = by_key(await current(admin))[key]
    assert v["climate"]["temperature"] == 68.0 and v["floorplan"] is None
    assert (await admin.get(f"/api/smart-devices/devices/{key}")).json()["config"]["temperature_high"] == 85.0
    # Wrong domain / missing primary / duplicate are refused.
    bad = await admin.post("/api/smart-devices/devices", json={"name": "X", "device_type": "leak",
                                                               "entities": {"leak": "sensor.pantry_temperature"}})
    assert bad.status_code == 422
    dup = await admin.post("/api/smart-devices/devices", json={"name": "Y", "device_type": "temperature",
                                                               "entities": {"temperature": "sensor.pantry_temperature"}})
    assert dup.status_code == 409
    r = await admin.post("/api/smart-devices/devices", json={"name": "Fridge", "device_type": "refrigerator",
                                                             "entities": {"contact": "binary_sensor.fridge_door"}})
    assert r.status_code == 201
    r = await admin.put("/api/smart-devices/positions", json={"positions": {key: {"x": 41.5, "y": 30.25}}})
    assert r.status_code == 200
    assert by_key(await current(admin))[key]["floorplan"] == {"x": 41.5, "y": 30.25}
    r = await admin.patch(f"/api/smart-devices/devices/{key}", json={"name": "Pantry shelf",
                                                                    "config": {"display": {"size": "l", "show_label": True}}})
    assert r.status_code == 200
    v = by_key(await current(admin))[key]
    assert v["name"] == "Pantry shelf" and v["display"]["size"] == "l" and v["floorplan"] == {"x": 41.5, "y": 30.25}
    assert (await admin.delete(f"/api/smart-devices/devices/{key}")).status_code == 200
    assert key not in by_key(await current(admin))
    assert any(s["entity_id"] == "sensor.pantry_temperature" for s in argus.states)  # HA untouched


async def test_positions_survive_restart(admin, app, argus):
    await setup(admin, app)
    await admin.put("/api/smart-devices/positions", json={"positions": {"kitchen_cabinet_leak": {"x": 12.5, "y": 80}}})
    async with db.session() as s:
        d = (await s.execute(select(SmartDevice).where(SmartDevice.key == "kitchen_cabinet_leak"))).scalar_one()
    assert d.floorplan == {"x": 12.5, "y": 80.0}


async def test_viewers_cannot_change_devices(admin, make_client):
    r = await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "family-pass-1",
                                             "role": "member"})
    assert r.status_code == 201
    kid = await make_client("kid", "family-pass-1")
    assert (await kid.get("/api/smart-devices/current")).status_code == 200
    assert (await kid.post("/api/smart-devices/devices", json={"name": "x", "device_type": "leak"})).status_code == 403
    assert (await kid.put("/api/smart-devices/positions", json={"positions": {}})).status_code == 403
    assert (await kid.get("/api/smart-devices/discover")).status_code == 403


# ---- the desk lamp ---------------------------------------------------------------------------------------------
def lamp(snap):
    return {d["key"]: d for d in snap["devices"]}["desk_lamp"]


async def test_desk_lamp_is_a_color_light_in_the_lighting_registry(admin, app, argus):
    await setup(admin, app)
    d = lamp((await admin.get("/api/compass/current")).json())
    assert d["kind"] == "color_light" and d["submodule"] == "lighting" and d["room"] == "Master Bedroom"
    assert d["brightness_pct"] == 100 and d["is_on"]
    c = d["color"]
    assert (c["min_kelvin"], c["max_kelvin"], c["supports_color"], c["supports_color_temp"], c["supports_transition"]) == \
        (1801, 6535, True, True, True)
    assert c["mode"] == "color_temp" and c["color_temp_kelvin"] == 2702 and c["rgb_color"] == [255, 167, 88]
    po = d["device_info"]["power_on"]
    assert po["kind"] == "color_temperature" and po["value"] == 0 and po["zero_means"] == "previous" and po["max"] == 6535
    presets = (await admin.get("/api/compass/current")).json()["light_presets"]
    assert [p["name"] for p in presets][:3] == ["Candlelight", "Relax", "Warm White"] and len(presets) == 12


async def test_lamp_brightness_color_and_white_commands(admin, app, argus):
    await setup(admin, app)
    url = "/api/compass/devices/desk_lamp/command"
    r = await admin.post(url, json={"action": "on", "brightness_pct": 50})
    assert r.status_code == 200, r.text
    assert argus.calls[-1] == ("light", "turn_on", {"entity_id": LAMP, "brightness_pct": 50})
    compass._last_command.clear()
    r = await admin.post(url, json={"action": "on", "hs_color": [240, 100], "brightness_pct": 75})
    assert r.status_code == 200, r.text
    assert argus.calls[-1][2] == {"entity_id": LAMP, "brightness_pct": 75, "hs_color": [240, 100]}
    assert r.json()["color"]["mode"] == "hs" and r.json()["pending"] is None  # confirmed by Home Assistant
    compass._last_command.clear()
    r = await admin.post(url, json={"action": "on", "color_temp_kelvin": 2700, "brightness_pct": 80, "transition": 0.5})
    assert r.status_code == 200, r.text
    assert argus.calls[-1][2] == {"entity_id": LAMP, "brightness_pct": 80, "color_temp_kelvin": 2700, "transition": 0.5}
    compass._last_command.clear()
    # Never two color modes in one request; kelvin within the lamp's own range.
    assert (await admin.post(url, json={"action": "on", "hs_color": [1, 1], "color_temp_kelvin": 3000})).status_code == 422
    assert (await admin.post(url, json={"action": "on", "color_temp_kelvin": 7000})).status_code == 409
    assert (await admin.post(url, json={"action": "off"})).status_code == 200
    assert argus.calls[-1] == ("light", "turn_off", {"entity_id": LAMP})


async def test_lamp_state_follows_home_assistant(admin, app, argus):
    await setup(admin, app)
    set_state(argus, LAMP, "on", color_mode="hs", hs_color=[120, 80], rgb_color=[51, 255, 51], brightness=128)
    await poll(app)
    d = lamp((await admin.get("/api/compass/current")).json())
    assert d["brightness_pct"] == 50 and d["color"]["hs_color"] == [120, 80] and d["color"]["mode"] == "hs"
    set_state(argus, LAMP, "off")
    await poll(app)
    d = lamp((await admin.get("/api/compass/current")).json())
    assert d["is_on"] is False and d["color"]["hs_color"] is None and d["color"]["max_kelvin"] == 6535


async def test_all_lights_off_includes_the_lamp(admin, app, argus):
    await setup(admin, app)
    r = await admin.post("/api/compass/lights/off", json={})
    assert "desk_lamp" in r.json()["sent"]


async def test_power_on_color_temperature_is_separate_and_admin_only(admin, app, argus, make_client):
    await setup(admin, app)
    r = await admin.post("/api/compass/devices/desk_lamp/power-on", json={"value": 2700})
    assert r.status_code == 200, r.text
    assert argus.calls[-1] == ("number", "set_value", {"entity_id": LAMP_PO, "value": 2700})
    assert not any(c[0] == "light" for c in argus.calls)  # the lamp's current color is untouched
    assert (await admin.post("/api/compass/devices/desk_lamp/power-on", json={"value": 9000})).status_code in (409, 422)
    await admin.post("/api/users", json={"username": "member1", "display_name": "M", "password": "family-pass-1", "role": "member"})
    m = await make_client("member1", "family-pass-1")
    assert (await m.post("/api/compass/devices/desk_lamp/power-on", json={"value": 0})).status_code == 403


async def test_presets_can_be_saved_and_removed(admin, app, argus):
    await setup(admin, app)
    r = await admin.post("/api/compass/lighting/presets", json={"name": "Movie night", "hs": [260, 70], "brightness_pct": 30})
    assert r.status_code == 201, r.text
    presets = (await admin.get("/api/compass/current")).json()["light_presets"]
    assert presets[-1]["name"] == "Movie night" and presets[-1]["favorite"]
    assert (await admin.post("/api/compass/lighting/presets", json={"name": "Bad", "hs": [1, 1], "kelvin": 3000})).status_code == 422
    assert (await admin.delete(f"/api/compass/lighting/presets/{r.json()['key']}")).status_code == 200


def test_light_allow_list_refuses_conflicting_modes():
    with pytest.raises(ha.NotAllowed):
        ha._check_service("light", "turn_on", {"entity_id": LAMP, "hs_color": [1, 2], "color_temp_kelvin": 3000})
    with pytest.raises(ha.NotAllowed):
        ha._check_service("light", "turn_on", {"entity_id": LAMP, "hs_color": [400, 2]})
    with pytest.raises(ha.NotAllowed):
        ha._check_service("number", "set_value", {"entity_id": LAMP_PO, "value": "x"})
    ha._check_service("light", "turn_on", {"entity_id": LAMP, "color_temp_kelvin": 2700, "transition": 1})


async def test_add_a_color_light_through_the_registry(admin, app, argus):
    argus.states.append(st("light.bunk_rgb", "off", None, None, "Bunk RGB", supported_color_modes=["hs", "color_temp"],
                           min_color_temp_kelvin=2000, max_color_temp_kelvin=6500))
    await setup(admin, app)
    disc = {e["entity_id"]: e for e in (await admin.get("/api/compass/lighting/discover")).json()["entities"]}
    assert disc["light.bunk_rgb"]["color_possible"]
    assert disc[LAMP]["power_on_entity"] == LAMP_PO
    r = await admin.post("/api/compass/lighting/lights", json={"entity_id": "light.bunk_rgb", "name": "Bunk RGB",
                                                               "room": "Bunk Room", "color": True})
    assert r.status_code == 201, r.text
    d = {x["key"]: x for x in (await admin.get("/api/compass/current")).json()["devices"]}[r.json()["key"]]
    assert d["kind"] == "color_light" and d["color"]["min_kelvin"] == 2000


# ---- custom alert rules with announcements --------------------------------------------------------------------
async def test_door_open_rule_announces_on_the_sonos_once(admin, app, argus):
    await setup(admin, app)
    from .test_announcements import dest, drain, play

    await admin.post("/api/modules/announcements/enable")
    await admin.put("/api/modules/announcements/settings", json={"destinations": [dest(modules=["smart_devices"])]})
    ann._reset()
    await drain()
    r = await admin.post("/api/alerts/rules", json={
        "name": "Outside kitchen hatch open", "severity": "warning", "entity_id": HATCH, "operator": "equals",
        "value": "on", "actions": [{"type": "announce", "destinations": ["kitchen"],
                                    "message": "The outside kitchen hatch is open."}]})
    assert r.status_code == 201, r.text
    set_state(argus, HATCH, "on")
    await poll(app)
    await alerts(admin)
    await drain()
    await play(app)
    said = [unquote(c[2]["media_content_id"].split("message=", 1)[1]) for c in argus.calls if c[1] == "play_media"]
    assert said == ["The outside kitchen hatch is open."]  # the rule's words, and not twice
    rules = (await admin.get("/api/alerts/rules")).json()
    assert rules[0]["last_result"] == "Ran 1 action."


async def test_any_critical_alert_can_be_announced_by_a_rule(admin, app, argus):
    await setup(admin, app)
    from .test_announcements import dest, drain, play

    await admin.post("/api/modules/announcements/enable")
    await admin.put("/api/modules/announcements/settings", json={"destinations": [dest(severities=["critical"])]})
    ann._reset()
    await drain()
    r = await admin.post("/api/alerts/rules", json={
        "name": "Say info alerts", "trigger": "alert", "severity": "info",
        "actions": [{"type": "announce", "message": "Heads up. {title}."}]})
    assert r.status_code == 201, r.text
    r = await admin.post("/api/alerts/manual", json={"title": "Propane delivery at 3", "severity": "info"})
    assert r.status_code == 201
    await alert_rules.wait_for_actions()
    await drain()
    await play(app)
    said = [unquote(c[2]["media_content_id"].split("message=", 1)[1]) for c in argus.calls if c[1] == "play_media"]
    assert said == ["Heads up. Propane delivery at 3."]


def test_announce_action_validation():
    a = alert_rules.Action(type="announce", destinations=[" kitchen ", "kitchen"], message=" hi ")
    assert a.destinations == ["kitchen"] and a.message == "hi" and a.entity_id == ""
    with pytest.raises(ValueError):
        alert_rules.Action(type="flash", entity_id="")
