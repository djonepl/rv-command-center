"""Control Center: telemetry states, configurable equipment, simulated providers, alerts, layout."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from rvcc.core.contract import JobContext
from rvcc.db import db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.models import LatestReading


# ---- telemetry states ----------------------------------------------------------------
def _row(value=1, quality="good", source="simulated", age=0, fresh=60):
    t = datetime.now(UTC) - timedelta(seconds=age)
    return LatestReading(entity_id="x", module="m", source=source, value=value, unit=None, quality=quality,
                         observed_at=t, received_at=t, freshness_seconds=fresh)


def test_status_of_each_state():
    assert telemetry.status_of(None) == "unconfigured"
    assert telemetry.status_of(_row()) == "demo"
    assert telemetry.status_of(_row(source="victron")) == "live"
    assert telemetry.status_of(_row(age=120)) == "stale"
    assert telemetry.status_of(_row(quality="bad")) == "offline"
    assert telemetry.status_of(_row(value=None)) == "offline"


def test_missing_values_are_never_zero():
    assert telemetry.view("x", None).value is None
    assert telemetry.view("x", _row(value=0, quality="bad")).value is None
    stale = telemetry.view("x", _row(value=42, age=999))
    assert (stale.status, stale.value) == ("stale", 42)  # stale still shows the last value, with its age


# ---- equipment ------------------------------------------------------------------------
TANK = {"name": "Black tank", "kind": "tank", "config": {"tank_type": "black", "capacity": 40, "warn_above": 75}}


async def test_equipment_crud_and_ownership(admin):
    r = await admin.post("/api/control-center/equipment", json=TANK)
    assert r.status_code == 201, r.text
    e = r.json()
    assert (e["id"], e["module"]) == ("black-tank", "rv_sensors")
    r = await admin.post("/api/control-center/equipment",
                         json={"name": "Inverter", "kind": "status", "module": "power"})
    assert r.json()["module"] == "power"

    listed = (await admin.get("/api/control-center/equipment")).json()
    assert {i["id"] for i in listed} == {"black-tank", "inverter"}
    assert all(i["reading"]["status"] == "unconfigured" and i["reading"]["value"] is None for i in listed)

    r = await admin.put("/api/control-center/equipment/black-tank", json={**TANK, "name": "Black"})
    assert r.json()["name"] == "Black"
    assert (await admin.delete("/api/control-center/equipment/black-tank")).status_code == 204
    assert len((await admin.get("/api/control-center/equipment")).json()) == 1


async def test_equipment_validation(admin):
    r = await admin.post("/api/control-center/equipment", json={"name": "X", "kind": "toaster"})
    assert r.status_code == 422


async def test_only_admins_edit_equipment(admin, make_client):
    await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "kid-pass-12", "role": "member"})
    kid = await make_client("kid", "kid-pass-12")
    assert (await kid.post("/api/control-center/equipment", json=TANK)).status_code == 403
    assert (await kid.get("/api/control-center/equipment")).status_code == 200


async def _poll(module_id: str, settings: dict | None = None):
    from rvcc.modules import power, rv_sensors
    from rvcc.modules.control_center.providers import polling_job

    mod = {"power": power, "rv_sensors": rv_sensors}[module_id]
    job = polling_job(module_id, mod.poll)
    await job.run(JobContext(module_id=module_id, settings=settings or {}))


async def test_demo_equipment_and_simulated_readings(admin):
    r = await admin.post("/api/control-center/equipment/demo")
    assert r.status_code == 201
    await _poll("power")
    await _poll("rv_sensors")

    power = (await admin.get("/api/power/summary")).json()
    battery = next(i for i in power["equipment"] if i["kind"] == "battery")
    assert battery["reading"]["status"] == "demo"
    assert 0 <= battery["reading"]["value"] <= 100 and battery["reading"]["unit"] == "%"

    sensors = (await admin.get("/api/sensors/summary")).json()
    assert sensors["tanks"] and all(t["reading"]["status"] == "demo" for t in sensors["tanks"])
    assert {c["kind"] for c in sensors["climate"]} == {"temperature", "humidity"}

    # Adding demo equipment twice does not duplicate it.
    await admin.post("/api/control-center/equipment/demo")
    assert len((await admin.get("/api/control-center/equipment")).json()) == len(power["equipment"]) + \
        len(sensors["tanks"]) + len(sensors["climate"]) + len(sensors["safety"])


async def test_readings_go_stale(admin):
    await admin.post("/api/control-center/equipment", json=TANK)
    await _poll("rv_sensors")
    async with db.session() as s:
        await s.execute(update(LatestReading).values(observed_at=datetime.now(UTC) - timedelta(hours=1)))
        await s.commit()
    item = (await admin.get("/api/control-center/equipment")).json()[0]
    assert item["reading"]["status"] == "stale" and item["reading"]["value"] is not None


async def test_disabling_a_provider_keeps_its_data(admin):
    await admin.post("/api/control-center/equipment", json=TANK)
    await _poll("rv_sensors")
    assert (await admin.post("/api/modules/rv_sensors/disable")).status_code == 200
    assert (await admin.get("/api/sensors/summary")).status_code == 403
    item = (await admin.get("/api/control-center/equipment")).json()[0]
    assert item["reading"]["status"] == "unconfigured" and item["reading"]["value"] is None

    await admin.post("/api/modules/rv_sensors/enable")
    item = (await admin.get("/api/control-center/equipment")).json()[0]
    assert item["id"] == "black-tank" and item["reading"]["status"] == "demo"


async def test_history_records_numbers(admin):
    await admin.post("/api/control-center/equipment", json=TANK)
    await _poll("rv_sensors")
    await _poll("rv_sensors")
    hist = (await admin.get("/api/control-center/history/black-tank?hours=1")).json()
    assert len(hist["points"]) == 2


# ---- alerts ---------------------------------------------------------------------------
async def _set(entity: str, value, module="rv_sensors", unit="%"):
    async with db.session() as s:
        await telemetry.write(s, module, [telemetry.Reading(entity, value, unit)], broadcast=False)


async def test_threshold_alert_raises_escalates_and_clears(admin):
    await admin.post("/api/control-center/equipment",
                     json={**TANK, "config": {**TANK["config"], "critical_above": 90}})
    await _set("black-tank", 50)
    await admin.post("/api/alerts/evaluate")
    assert (await admin.get("/api/alerts")).json() == []

    await _set("black-tank", 80)
    await admin.post("/api/alerts/evaluate")
    [a] = (await admin.get("/api/alerts")).json()
    assert a["severity"] == "warning" and "80%" in a["title"]

    r = await admin.post(f"/api/alerts/{a['id']}/ack")
    assert r.json()["acknowledged_at"] is not None

    await _set("black-tank", 95)  # worse: escalates and needs acknowledging again
    await admin.post("/api/alerts/evaluate")
    [a2] = (await admin.get("/api/alerts")).json()
    assert a2["id"] == a["id"] and a2["severity"] == "critical" and a2["acknowledged_at"] is None

    await _set("black-tank", 10)
    await admin.post("/api/alerts/evaluate")
    assert (await admin.get("/api/alerts")).json() == []
    history = (await admin.get("/api/alerts?include_cleared=true")).json()
    assert history[0]["cleared_at"] is not None


async def test_binary_sensor_and_no_alert_on_stale(admin):
    await admin.post("/api/control-center/equipment",
                     json={"name": "Leak", "kind": "leak", "config": {"alert_when": True}})
    await _set("leak", True, unit=None)
    await admin.post("/api/alerts/evaluate")
    [a] = (await admin.get("/api/alerts")).json()
    assert a["severity"] == "critical" and "Leak detected" in a["title"]

    async with db.session() as s:  # the sensor stopped reporting: the alert clears, the card shows stale
        await s.execute(update(LatestReading).values(observed_at=datetime.now(UTC) - timedelta(hours=1)))
        await s.commit()
    await admin.post("/api/alerts/evaluate")
    assert (await admin.get("/api/alerts")).json() == []


async def test_weather_alerts(admin):
    await _set("weather.current", {"alerts": [{"id": "w1", "event": "Wind Advisory", "severity": "warning",
                                               "headline": "Gusts to 45 mph"}]}, module="weather", unit=None)
    await admin.post("/api/alerts/evaluate")
    [a] = (await admin.get("/api/alerts")).json()
    assert a["title"] == "Wind Advisory" and a["module"] == "weather"


# ---- other providers ------------------------------------------------------------------
async def test_location_weather_network_simulators(admin):
    from rvcc.modules import location, network, weather
    from rvcc.modules.control_center.providers import polling_job

    for mod, mid in ((location, "location"), (weather, "weather"), (network, "network")):
        await polling_job(mid, mod.poll).run(JobContext(module_id=mid, settings={}))
    loc = (await admin.get("/api/location/current")).json()
    assert loc["status"] == "demo" and loc["latitude"] is not None
    wx = (await admin.get("/api/weather/current")).json()
    assert wx["status"] == "demo" and len(wx["forecast"]) == 5 and wx["today"]
    net = (await admin.get("/api/network/current")).json()
    assert net["status"] == "demo" and net["active_wan"] == "Satellite"

    await polling_job("network", network.poll).run(
        JobContext(module_id="network", settings={"simulate_failover": True}))
    net = (await admin.get("/api/network/current")).json()
    assert net["active_wan"] == "Cellular" and net["failover_active"] is True


async def test_unpolled_cards_are_unconfigured(admin):
    wx = (await admin.get("/api/weather/current")).json()
    assert wx["status"] == "unconfigured"


# ---- layout ---------------------------------------------------------------------------
async def test_layout_is_per_user(admin, make_client):
    r = await admin.put("/api/control-center/layout", json={"order": ["power.card", "alerts.card"], "hidden": ["network.card"]})
    assert r.status_code == 200
    assert (await admin.get("/api/control-center/layout")).json()["hidden"] == ["network.card"]
    await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "kid-pass-12", "role": "member"})
    kid = await make_client("kid", "kid-pass-12")
    assert (await kid.get("/api/control-center/layout")).json()["hidden"] == []


async def test_temperature_alerts_use_display_units(admin):
    await admin.post("/api/control-center/equipment",
                     json={"name": "Fridge", "kind": "temperature", "config": {"place": "Fridge", "warn_above": 5}})
    await _set("fridge", 7.2, unit="°C")
    await admin.post("/api/alerts/evaluate")
    [a] = (await admin.get("/api/alerts")).json()
    assert a["title"] == "Fridge: 45°F" and a["detail"] == "45°F is at or above 41°F"


async def test_layout_half_width_cards(admin):
    r = await admin.put("/api/control-center/layout", json={"order": ["a", "b", "c"], "hidden": [],
                                                            "wide": ["a"], "half": ["a", "b", "c"]})
    assert r.status_code == 200 and r.json()["half"] == ["b", "c"]  # full width wins
    got = (await admin.get("/api/control-center/layout")).json()
    assert got["wide"] == ["a"] and got["half"] == ["b", "c"]


async def test_tv_backgrounds_address(admin, make_client):
    url = "/api/modules/control_center/settings"

    async def put(value: str):
        return await admin.put(url, json={"tv_backgrounds_url": value})

    assert (await admin.get("/api/control-center/settings")).json()["tv_backgrounds_url"] == ""
    for good, stored in [("http://apps.home/backgrounds", "http://apps.home/backgrounds/"), (" /backgrounds/ ", "/backgrounds/"), ("", "")]:
        assert (await put(good)).status_code == 200
        assert (await admin.get("/api/control-center/settings")).json()["tv_backgrounds_url"] == stored
    # Every signed-in screen can read it, so nothing secret or unusable gets in.
    for bad in ["http://me:secret@apps.home/", "http://apps.home/?key=1", "ftp://apps.home/", "//apps.home/", "javascript:alert(1)", "apps.home"]:
        assert (await put(bad)).status_code == 422, bad
    assert (await admin.get("/api/control-center/settings")).json()["tv_backgrounds_url"] == ""


async def test_mobile_prefs_are_per_user_and_apart_from_the_layout(admin, make_client):
    url = "/api/control-center/mobile"
    assert (await admin.get(url)).json() == {"favorite_lights": [], "hidden_layers": []}
    r = await admin.patch(url, json={"favorite_lights": ["kitchen_ceiling", "porch_light", "kitchen_ceiling"]})
    assert r.status_code == 200 and r.json()["favorite_lights"] == ["kitchen_ceiling", "porch_light"]
    # Each part is saved by itself, and saving the dashboard layout leaves both alone.
    await admin.patch(url, json={"hidden_layers": ["cameras"]})
    await admin.put("/api/control-center/layout", json={"order": ["power.card"], "hidden": []})
    assert (await admin.get(url)).json() == {"favorite_lights": ["kitchen_ceiling", "porch_light"], "hidden_layers": ["cameras"]}
    assert (await admin.get("/api/control-center/layout")).json()["order"] == ["power.card"]
    assert (await admin.patch(url, json={"favorite_lights": list("abcdef")})).status_code == 422
    await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "kid-pass-12", "role": "viewer"})
    kid = await make_client("kid", "kid-pass-12")
    assert (await kid.get(url)).json()["favorite_lights"] == []
    assert (await kid.patch(url, json={"hidden_layers": ["leaks"]})).status_code == 200
