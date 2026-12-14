"""TBB Power module (SF100-50 solar charger) against a mocked Home Assistant."""

from datetime import timedelta
from functools import partial

import httpx
import pytest

from rvcc.adapters import AdapterError
from rvcc.adapters.homeassistant import HAClient
from rvcc.db import db
from rvcc.modules import homeassistant as ha
from rvcc.modules import tbb_power as tbb
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.tbb_power import devices as dev

from .test_homeassistant import NOW, FakeArgus, argus_states, connect, iso, poll, st

SF = "sensor.basement_tbb_solar_charger"


def solar_states(reported=None, **override):
    vals = {
        "output_power": ("output_power", 412, "W", "power"),
        "pv_voltage": ("pv_voltage", 38.64, "V", "voltage"),
        "battery_voltage": ("battery_voltage", 13.284, "V", "voltage"),
        "charging_current": ("battery_charging_current", 30.517, "A", "current"),
        "internal_temperature": ("internal_temperature", 96.82, "°F", "temperature"),
        "max_charge_current": ("maximum_charge_current", 50, "A", "current"),
        "rated_battery_voltage": ("rated_battery_voltage", 12, "V", "voltage"),
    }
    out = []
    for key, (suffix, value, unit, dc) in vals.items():
        out.append(st(f"{SF}_{suffix}", override.get(key, value), unit, dc, f"Basement TBB Solar Charger {suffix}", reported))
    return out


@pytest.fixture
def argus(monkeypatch):
    fake = FakeArgus(argus_states() + solar_states())
    monkeypatch.setattr(ha, "HAClient", partial(HAClient, transport=httpx.MockTransport(fake.handler)))
    ha._backoff["until"] = 0.0
    tbb._last_written.clear()
    tbb._import_tried.clear()
    return fake


def set_state(fake, entity_id, state=None, **changes):
    for s in fake.states:
        if s["entity_id"] == entity_id:
            if state is not None:
                s["state"] = str(state)
            s.update(changes)


async def watch(app):
    async with db.session() as session:
        return await ha.refresh_watched(session, {**app.state.registry.settings_for("homeassistant"),
                                                  **await app.state.registry.full_settings(session, "homeassistant")},
                                        app.state.registry)


async def solar(admin):
    r = await admin.get("/api/tbb/current")
    assert r.status_code == 200, r.text
    return r.json(), {m["key"]: m for m in r.json()["devices"][0]["measures"]}


async def test_defaults_map_the_tbb_power_entities(admin):
    values = (await admin.get("/api/modules/tbb_power/settings")).json()["values"]
    d = values["devices"][0]
    assert d["kind"] == "solar_charger" and d["model"] == "SF100-50"
    assert d["entities"] == {
        "output_power": f"{SF}_output_power", "pv_voltage": f"{SF}_pv_voltage",
        "battery_voltage": f"{SF}_battery_voltage", "charging_current": f"{SF}_battery_charging_current",
        "internal_temperature": f"{SF}_internal_temperature", "max_charge_current": f"{SF}_maximum_charge_current",
        "rated_battery_voltage": f"{SF}_rated_battery_voltage",
    }
    kinds = (await admin.get("/api/tbb/kinds")).json()["kinds"]
    assert [k["key"] for k in kinds] == ["solar_charger"]  # no invented inverter yet
    dec = {m["key"]: m["decimals"] for m in kinds[0]["measures"]}
    assert dec["battery_voltage"] == 2 and dec["charging_current"] == 2
    assert dec["pv_voltage"] == 1 and dec["internal_temperature"] == 1


async def test_fast_watch_reads_only_watched_entities_read_only(admin, app, argus):
    await connect(admin)
    assert set(ha_cache.watched(app.state.registry)) == {s["entity_id"] for s in solar_states()}
    argus.requests.clear()
    changed = await watch(app)
    assert changed == {s["entity_id"] for s in solar_states()}
    paths = {r.url.path for r in argus.requests}
    assert paths == {f"/api/states/{s['entity_id']}" for s in solar_states()}  # not /api/states (everything)
    assert all(r.method == "GET" for r in argus.requests)
    assert await watch(app) == set()  # nothing changed


async def test_current_values_units_and_status(admin, app, argus):
    await connect(admin)
    await watch(app)
    body, m = await solar(admin)
    assert body["connection"]["state"] == "connected" and body["connection"]["last_success_at"]
    d = body["devices"][0]
    assert d["status"] == "online" and d["last_update"] is not None and d["name"] == "Solar charger"
    assert m["output_power"]["value"] == 412 and m["output_power"]["unit"] == "W"
    assert m["battery_voltage"]["value"] == 13.284 and m["battery_voltage"]["decimals"] == 2
    assert m["internal_temperature"]["unit"] == "°F" and m["internal_temperature"]["status"] == "ok"
    assert m["rated_battery_voltage"]["role"] == "rating" and m["rated_battery_voltage"]["value"] == 12
    # Units come from the entity: if Home Assistant reports °C, that is what is shown.
    set_state(argus, f"{SF}_internal_temperature", 36.0, attributes={"unit_of_measurement": "°C"},
              last_reported=iso(NOW + timedelta(seconds=5)))
    await watch(app)
    _, m = await solar(admin)
    assert m["internal_temperature"]["unit"] == "°C" and m["internal_temperature"]["value"] == 36.0


@pytest.mark.parametrize("bad", ["unavailable", "unknown", "garbage"])
async def test_unavailable_is_never_zero(admin, app, argus, bad):
    await connect(admin)
    set_state(argus, f"{SF}_output_power", bad)
    await watch(app)
    body, m = await solar(admin)
    assert m["output_power"]["status"] == "unavailable" and m["output_power"]["value"] is None
    assert m["output_power"]["state"] == bad
    assert body["devices"][0]["status"] == "partial"
    for key in ("pv_voltage", "battery_voltage", "charging_current", "internal_temperature"):
        set_state(argus, f"{SF}_{'battery_charging_current' if key == 'charging_current' else key}", "unavailable")
    await watch(app)
    body, m = await solar(admin)
    assert body["devices"][0]["status"] == "offline"
    assert all(v["value"] is None for k, v in m.items() if v["role"] == "live")
    async with db.session() as session:
        assert await tbb.record(session, app.state.registry) == 0  # nothing stored, not zeros


async def test_missing_entity_is_not_found(admin, app, argus):
    await connect(admin)
    await watch(app)
    argus.states = [s for s in argus.states if s["entity_id"] != f"{SF}_pv_voltage"]
    assert f"{SF}_pv_voltage" in await watch(app)
    _, m = await solar(admin)
    assert m["pv_voltage"]["status"] == "not_found" and m["pv_voltage"]["value"] is None


async def test_stale_keeps_last_value_marked_stale(admin, app, argus):
    await connect(admin)
    argus.states = argus_states() + solar_states(reported=NOW - timedelta(minutes=5))
    await watch(app)
    body, m = await solar(admin)
    assert m["battery_voltage"]["status"] == "stale" and m["battery_voltage"]["value"] == 13.284
    assert m["rated_battery_voltage"]["status"] == "ok"  # ratings do not go stale
    assert body["devices"][0]["status"] == "stale"


async def test_disconnected_home_assistant(admin, app, argus):
    await connect(admin)
    await watch(app)
    argus.status = 500
    with pytest.raises(AdapterError):
        await watch(app)
    body, m = await solar(admin)
    assert body["connection"]["state"] == "error" and body["connection"]["last_success_at"]
    assert body["devices"][0]["status"] == "disconnected"
    assert m["output_power"]["status"] == "stale" and m["output_power"]["value"] == 412
    async with db.session() as session:
        assert await tbb.record(session, app.state.registry) == 0
    argus.status = 200
    await watch(app)
    body, _ = await solar(admin)
    assert body["connection"]["state"] == "connected" and body["devices"][0]["status"] == "online"


async def test_not_set_up(admin, app, argus):
    body, m = await solar(admin)
    assert body["connection"]["state"] == "not_set_up" and body["devices"][0]["status"] == "disconnected"
    assert all(v["value"] is None for v in m.values())
    assert await watch(app) == set()


async def test_samples_and_history(admin, app, argus):
    await connect(admin)
    await watch(app)
    async with db.session() as session:
        assert await tbb.record(session, app.state.registry) == 1
        assert await tbb.record(session, app.state.registry) == 0  # throttled to sample_seconds
    h = (await admin.get("/api/tbb/history", params={"device": "solar", "range": "6h"})).json()
    assert h["samples"] == 1
    assert set(h["series"]) == {"output_power", "pv_voltage", "battery_voltage", "charging_current"}
    assert h["series"]["output_power"]["unit"] == "W" and h["series"]["output_power"]["points"][0]["avg"] == 412
    assert (await admin.get("/api/tbb/history", params={"device": "nope"})).status_code == 404


async def test_history_import_from_home_assistant(admin, app, argus):
    await connect(admin)
    await poll(app)
    t0 = NOW - timedelta(days=2)
    argus.history = [[
        {"entity_id": f"{SF}_output_power", "state": "100", "last_changed": iso(t0)},
        {"entity_id": f"{SF}_output_power", "state": "unavailable", "last_changed": iso(t0 + timedelta(hours=1))},
        {"entity_id": f"{SF}_output_power", "state": "250", "last_changed": iso(t0 + timedelta(hours=2))},
    ]]
    r = await admin.post("/api/tbb/import-history?days=3")
    assert r.status_code == 200, r.text
    assert r.json()["imported"]["solar"] > 0
    h = (await admin.get("/api/tbb/history", params={"device": "solar", "range": "7d"})).json()
    vals = [p["avg"] for p in h["series"]["output_power"]["points"]]
    assert 0 not in vals and set(vals) == {100, 250}  # the unavailable hour is a gap
    assert (await admin.post("/api/tbb/import-history")).json()["imported"]["solar"] == 0  # only once


async def test_settings_validation_and_remapping(admin, app, argus):
    put = partial(admin.put, "/api/modules/tbb_power/settings")
    base = (await admin.get("/api/modules/tbb_power/settings")).json()["values"]["devices"][0]
    assert (await put(json={"devices": [base | {"kind": "toaster"}]})).status_code == 422
    assert (await put(json={"devices": [base | {"entities": {"daily_energy": "sensor.x"}}]})).status_code == 422
    assert (await put(json={"devices": [base, base]})).status_code == 422
    r = await put(json={"devices": [base | {"entities": base["entities"] | {"pv_voltage": "  ", "output_power": "sensor.other"}}]})
    assert r.status_code == 200, r.text
    await connect(admin)
    assert "sensor.other" in ha_cache.watched(app.state.registry)
    await watch(app)
    _, m = await solar(admin)
    assert m["pv_voltage"]["status"] == "not_configured" and m["output_power"]["status"] == "not_found"


async def test_module_can_be_turned_off(admin, app, argus):
    await connect(admin)
    r = await admin.post("/api/modules/tbb_power/disable")
    assert r.status_code == 200, r.text
    assert (await admin.get("/api/tbb/current")).status_code == 403
    assert ha_cache.watched(app.state.registry) == {}
    await admin.post("/api/modules/tbb_power/enable")
    assert (await admin.get("/api/tbb/current")).status_code == 200


def test_bucket_series_keeps_one_unit_and_gaps():
    start = NOW - timedelta(hours=1)
    rows = [(start + timedelta(minutes=i), {"t": 30.0 + i} if i != 5 else {}, {"t": "°C" if i < 10 else "°F"})
            for i in range(20)]
    pts, unit = dev.bucket_series(rows, "t", start, NOW, buckets=60)
    assert unit == "°F" and len(pts) == 10 and pts[0]["avg"] == 40.0
    pts, _ = dev.bucket_series(rows[:10], "t", start, NOW, buckets=60)
    assert len(pts) == 9  # minute 5 had no value: a gap, not a zero


async def test_full_poll_and_fast_watch_can_run_together(admin, app, argus):
    """Both write ha_entities and ha_connection; running at the same moment must not deadlock."""
    import asyncio

    await connect(admin)
    for i in range(5):
        set_state(argus, f"{SF}_output_power", 400 + i, last_reported=iso(NOW + timedelta(seconds=i)))
        await asyncio.gather(poll(app), watch(app), poll(app), watch(app))
    _, m = await solar(admin)
    assert m["output_power"]["value"] == 404
