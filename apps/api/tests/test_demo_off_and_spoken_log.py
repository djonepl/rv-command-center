"""0.19.0: no simulators outside demo mode, the speaker log, quieter propane sensor alerts, module groups."""

from datetime import timedelta

import pytest

from rvcc.config import get_settings
from rvcc.core.contract import JobContext
from rvcc.db import db
from rvcc.modules import CATEGORIES, builtin_manifests
from rvcc.modules import power, weather
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.providers import polling_job
from rvcc.modules.propane import PropaneSettings

from .test_announcements import argus, dest, drain, manual, play, rows, setup  # noqa: F401
from .test_homeassistant import NOW, argus_states, connect, poll


@pytest.fixture
def demo_off(monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_mode", False)


async def _latest(entity_id):
    async with db.session() as s:
        return (await telemetry.latest(s, [entity_id])).get(entity_id)


async def test_simulators_write_nothing_outside_demo_mode(admin, app, demo_off):
    # A value the simulator wrote while demo mode was on is not shown as data any more...
    async with db.session() as s:
        await telemetry.write(s, "weather", [telemetry.Reading("weather.current", {"temperature_c": 20})], broadcast=False)
    assert (await admin.get("/api/weather/current")).json()["status"] == "unconfigured"
    # ...and the next poll removes it instead of writing a new fake one.
    await polling_job("weather", weather.poll).run(JobContext(module_id="weather", settings={}))
    assert await _latest("weather.current") is None


async def test_real_providers_still_poll_outside_demo_mode(admin, app, demo_off):
    called = []

    async def fake_poll(ctx, session):
        called.append(ctx.settings["provider"])
        return [telemetry.Reading("power.test", 12.5, "V", source="homeassistant")]

    await polling_job("power", fake_poll).run(JobContext(module_id="power", settings={"provider": "homeassistant"}))
    assert called == ["homeassistant"]
    row = await _latest("power.test")
    assert telemetry.status_of(row) == "live"


async def test_simulators_still_run_in_demo_mode(admin, app):
    await polling_job("power", power.poll).run(JobContext(module_id="power", settings={}))  # no equipment: nothing
    await polling_job("weather", weather.poll).run(JobContext(module_id="weather", settings={}))
    assert telemetry.status_of(await _latest("weather.current")) == "demo"


async def test_demo_data_buttons_refuse_outside_demo_mode(admin, demo_off):
    for path in ("/api/reservations/demo", "/api/trips/demo", "/api/control-center/equipment/demo"):
        r = await admin.post(path)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "demo_mode_off", path
    assert (await admin.get("/api/system/info")).json()["demo_mode"] is False


async def test_speaker_log_keeps_what_was_spoken_after_the_alert_clears(admin, app, argus, make_client):  # noqa: F811
    await setup(admin, app)
    a = await manual(admin, "Gray water tank full", "warning")
    await play(app)
    r = await admin.post(f"/api/alerts/{a['id']}/clear")
    assert r.status_code == 200
    await drain()
    log = (await admin.get("/api/announcements/spoken")).json()
    assert [i["message"] for i in log["items"]] == ["Attention. Gray water tank full."]
    item = log["items"][0]
    assert item["destination_name"] == "Kitchen" and item["alert_title"] == "Gray water tank full"
    assert item["alert_cleared_at"] is not None and item["played_at"] and log["can_repeat"] is True
    # Everyone signed in can read it; Say again follows the manual announcement role (adult by default).
    await admin.post("/api/users", json={"username": "kid1", "display_name": "Kid", "role": "member", "password": "member-pass-1"})
    kid = await make_client("kid1", "member-pass-1")
    kl = (await kid.get("/api/announcements/spoken")).json()
    assert len(kl["items"]) == 1 and kl["can_repeat"] is False
    assert (await kid.post(f"/api/announcements/deliveries/{item['id']}/repeat")).status_code == 403

    r = await admin.post(f"/api/announcements/deliveries/{item['id']}/repeat")
    assert r.status_code == 202, r.text
    again = r.json()["deliveries"][0]
    assert again["kind"] == "manual" and again["message"] == "Attention. Gray water tank full."
    await play(app)
    log = (await admin.get("/api/announcements/spoken")).json()["items"]
    assert [i["kind"] for i in log] == ["manual", "alert"]
    assert len(argus.calls) == 2


def test_old_ten_minute_stale_setting_moves_to_the_new_default():
    assert PropaneSettings.model_validate({"stale_minutes": 10}).stale_minutes == 120
    # Once saved with the new options, a chosen value stays.
    assert PropaneSettings.model_validate({"stale_minutes": 10, "sensor_alert_level": "info"}).stale_minutes == 10
    assert PropaneSettings.model_validate({"stale_minutes": 45}).stale_minutes == 45


@pytest.mark.parametrize("level,expected", [("info", "info"), ("warning", "warning"), ("off", None)])
async def test_propane_sensor_not_reporting_level(admin, app, argus, level, expected):  # noqa: F811
    argus.states = argus_states(reported=NOW - timedelta(minutes=150))
    await connect(admin)
    s = (await admin.get("/api/modules/propane/settings")).json()["values"]
    r = await admin.put("/api/modules/propane/settings", json={**s, "sensor_alert_level": level})
    assert r.status_code == 200, r.text
    await poll(app)
    await admin.post("/api/alerts/evaluate")
    sensor = [a for a in (await admin.get("/api/alerts")).json() if a["key"].endswith(":sensor")]
    assert {a["severity"] for a in sensor} == ({expected} if expected else set())


def test_every_builtin_module_has_a_group():
    ms = builtin_manifests()
    assert {m.id for m in ms} <= set(CATEGORIES)
    assert all(m.public()["category"] != "Other" for m in ms)


async def test_modules_api_returns_the_group(admin):
    mods = {m["id"]: m for m in (await admin.get("/api/modules")).json()}
    assert mods["propane"]["category"] == "Power & tanks" and mods["checklist"]["category"] == "Apps"
