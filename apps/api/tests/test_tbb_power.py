"""TBB Power module (SF100-50 solar charger, NH2000L inverter; integration v0.2.3) against a mocked Home Assistant."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from functools import partial

import httpx
import pytest
from sqlalchemy import text

from rvcc.adapters import AdapterError
from rvcc.adapters.homeassistant import HAClient
from rvcc.db import db
from rvcc.modules import homeassistant as ha
from rvcc.modules import tbb_power as tbb
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.tbb_power import devices as dev

from .test_homeassistant import NOW, FakeArgus, argus_states, connect, iso, poll, st

SF = "sensor.basement_tbb_solar_charger"
INV = "sensor.basement_tbb_inverter"

SOLAR = {
    "output_power": (412, "W", "power"), "pv_voltage": (38.64, "V", "voltage"),
    "battery_voltage": (13.284, "V", "voltage"), "battery_charging_current": (30.517, "A", "current"),
    "internal_temperature": (96.82, "°F", "temperature"), "maximum_charge_current": (50, "A", "current"),
    "rated_battery_voltage": (12, "V", "voltage"),
}
INVERTER = {
    "ac_input_voltage": (121.4, "V", "voltage"), "ac_input_frequency": (60.02, "Hz", "frequency"),
    "ac_output_voltage": (120.1, "V", "voltage"), "ac_output_frequency": (59.98, "Hz", "frequency"),
    "battery_voltage": (13.27, "V", "voltage"),
}
def ago(seconds):
    """A communication time relative to the real clock (NOW is fixed when the test module loads)."""
    return iso(datetime.now(UTC) - timedelta(seconds=seconds))


DIAG = ("last_successful_communication", "bluetooth_signal_strength_at_connection", "session_uptime",
        "reconnect_cycles", "communication_failures", "consecutive_communication_failures")


def diagnostics(prefix, comm_age=3, consecutive=0):
    """The six communication entities. Their last_reported is old on purpose: only the timestamp's value counts."""
    old = NOW - timedelta(hours=2)
    return [
        st(f"{prefix}_last_successful_communication", ago(comm_age), None, "timestamp",
           reported=old),
        st(f"{prefix}_bluetooth_signal_strength_at_connection", -67, "dBm", "signal_strength", reported=old),
        st(f"{prefix}_session_uptime", 5025, "s", "duration", reported=old),
        st(f"{prefix}_reconnect_cycles", 3, reported=old),
        st(f"{prefix}_communication_failures", 12, reported=old),
        st(f"{prefix}_consecutive_communication_failures", consecutive, reported=old),
    ]


def device_states(prefix, values):
    # Unchanged values: Home Assistant's last_reported is an hour old. That alone must not mean stale.
    reported = NOW - timedelta(hours=1)
    return [st(f"{prefix}_{k}", v, u, dc, f"{prefix} {k}", reported) for k, (v, u, dc) in values.items()]


def tbb_states():
    return device_states(SF, SOLAR) + diagnostics(SF, 3) + device_states(INV, INVERTER) + diagnostics(INV, 4)


@pytest.fixture
def argus(monkeypatch):
    fake = FakeArgus(argus_states() + tbb_states())
    monkeypatch.setattr(ha, "HAClient", partial(HAClient, transport=httpx.MockTransport(fake.handler)))
    ha._backoff["until"] = 0.0
    tbb._last_written.clear()
    tbb._import_tried.clear()
    return fake


def set_state(fake, entity_id, state=None, **changes):
    hit = False
    for s in fake.states:
        if s["entity_id"] == entity_id:
            hit = True
            if state is not None:
                s["state"] = str(state)
            s.update(changes)
    assert hit, entity_id


def bump(fake, entity_id, state, seconds=5):
    set_state(fake, entity_id, state, last_updated=iso(NOW + timedelta(seconds=seconds)),
              last_reported=iso(NOW + timedelta(seconds=seconds)))


async def watch(app):
    async with db.session() as session:
        return await ha.refresh_watched(session, {**app.state.registry.settings_for("homeassistant"),
                                                  **await app.state.registry.full_settings(session, "homeassistant")},
                                        app.state.registry)


async def current(admin):
    r = await admin.get("/api/tbb/current")
    assert r.status_code == 200, r.text
    return r.json()


async def device(admin, key="solar"):
    body = await current(admin)
    d = next(x for x in body["devices"] if x["key"] == key)
    return body, d, {m["key"]: m for m in d["measures"]}


# ---- configuration -------------------------------------------------------------------------------
async def test_defaults_map_the_v023_entities(admin):
    values = (await admin.get("/api/modules/tbb_power/settings")).json()["values"]
    solar, inverter = values["devices"]
    assert solar["kind"] == "solar_charger" and solar["model"] == "SF100-50"
    assert solar["entities"]["charging_current"] == f"{SF}_battery_charging_current"
    assert solar["entities"]["last_successful_communication"] == f"{SF}_last_successful_communication"
    assert inverter["kind"] == "inverter" and inverter["model"] == "NH2000L-LV-BYP" and inverter["rated_power_w"] == 2000
    assert inverter["entities"] == {k: f"{INV}_{k}" for k in (*INVERTER, *DIAG)}
    kinds = {k["key"]: k for k in (await admin.get("/api/tbb/kinds")).json()["kinds"]}
    assert set(kinds) == {"solar_charger", "inverter"}
    inv = {m["key"]: m for m in kinds["inverter"]["measures"]}
    # Nothing the integration does not provide: no AC output power, operating mode, energy or SOC.
    assert set(inv) == {*INVERTER, *DIAG}
    assert inv["ac_input_frequency"]["decimals"] == 2 and inv["ac_output_voltage"]["decimals"] == 1
    sol = {m["key"]: m["decimals"] for m in kinds["solar_charger"]["measures"]}
    assert sol["max_charge_current"] == 0 and sol["rated_battery_voltage"] == 0 and sol["battery_voltage"] == 2


async def test_settings_validation_and_remapping(admin, app, argus):
    put = partial(admin.put, "/api/modules/tbb_power/settings")
    devices = (await admin.get("/api/modules/tbb_power/settings")).json()["values"]["devices"]
    base = devices[0]
    assert (await put(json={"devices": [base | {"kind": "toaster"}]})).status_code == 422
    assert (await put(json={"devices": [base | {"entities": {"daily_energy": "sensor.x"}}]})).status_code == 422
    assert (await put(json={"devices": [base, base]})).status_code == 422
    assert (await put(json={"online_within_seconds": 50, "stale_after_seconds": 45})).status_code == 422
    r = await put(json={"devices": [base | {"entities": base["entities"] | {"pv_voltage": "  ", "output_power": "sensor.other"}},
                                     devices[1]]})
    assert r.status_code == 200, r.text
    await connect(admin)
    assert "sensor.other" in ha_cache.watched(app.state.registry)
    await watch(app)
    _, _, m = await device(admin)
    assert m["pv_voltage"]["status"] == "not_configured" and m["output_power"]["status"] == "not_found"


# ---- reading and status --------------------------------------------------------------------------
async def test_fast_watch_reads_only_watched_entities_read_only(admin, app, argus):
    await connect(admin)
    assert (await admin.post("/api/modules/compass/disable")).status_code == 200  # it watches entities too
    assert (await admin.post("/api/modules/outlets/disable")).status_code == 200  # so do smart outlets
    assert (await admin.post("/api/modules/sonos/disable")).status_code == 200  # and the Sonos card
    assert (await admin.post("/api/modules/water/disable")).status_code == 200  # and the water meter
    assert (await admin.post("/api/modules/awnings/disable")).status_code == 200  # and the awnings
    ids = {s["entity_id"] for s in tbb_states()}
    assert set(ha_cache.watched(app.state.registry)) == ids and len(ids) == 7 + 5 + 12
    argus.requests.clear()
    assert await watch(app) == ids
    assert {r.url.path for r in argus.requests} == {f"/api/states/{e}" for e in ids}
    assert all(r.method == "GET" for r in argus.requests)
    assert await watch(app) == set()


async def test_both_devices_online_with_unchanged_values(admin, app, argus):
    """Values unchanged for an hour (old last_reported) are current while the device communicates."""
    await connect(admin)
    await watch(app)
    body, d, m = await device(admin)
    assert body["connection"]["state"] == "connected"
    assert d["status"] == "online" and d["communication"]["source"] == "integration"
    assert 2 <= d["communication"]["age_seconds"] < 10 and d["communication"]["consecutive_failures"] == 0
    assert m["output_power"]["status"] == "ok" and m["output_power"]["value"] == 412 and m["output_power"]["unit"] == "W"
    assert m["battery_voltage"]["value"] == 13.284 and m["battery_voltage"]["decimals"] == 2
    _, inv, im = await device(admin, "inverter")
    assert inv["status"] == "online" and inv["rated_power_w"] == 2000 and inv["card"] == "tbb_power.inverter"
    assert im["ac_input_frequency"]["value"] == 60.02 and im["ac_input_frequency"]["unit"] == "Hz"
    assert im["ac_output_voltage"]["value"] == 120.1
    assert im["last_successful_communication"]["value_type"] == "timestamp"
    assert im["bluetooth_signal_strength_at_connection"]["value"] == -67
    assert im["bluetooth_signal_strength_at_connection"]["unit"] == "dBm"
    assert im["session_uptime"]["value"] == 5025 and im["communication_failures"]["value"] == 12


@pytest.mark.parametrize("age,consecutive,expected", [
    (3, 0, "online"), (12, 0, "online"), (20, 0, "degraded"), (3, 2, "degraded"), (40, 0, "degraded"),
    (50, 0, "stale"), (600, 0, "stale"),
])
async def test_status_from_last_successful_communication(admin, app, argus, age, consecutive, expected):
    await connect(admin)
    set_state(argus, f"{SF}_last_successful_communication", ago(age))
    set_state(argus, f"{SF}_consecutive_communication_failures", consecutive)
    await watch(app)
    _, d, m = await device(admin)
    assert d["status"] == expected
    if expected == "stale":
        assert m["battery_voltage"]["status"] == "stale" and m["battery_voltage"]["value"] == 13.284  # kept, marked
        assert m["rated_battery_voltage"]["status"] == "ok"
    else:
        assert m["battery_voltage"]["status"] == "ok"


async def test_thresholds_are_settings(admin, app, argus):
    r = await admin.put("/api/modules/tbb_power/settings", json={"online_within_seconds": 30, "stale_after_seconds": 120})
    assert r.status_code == 200, r.text
    await connect(admin)
    set_state(argus, f"{SF}_last_successful_communication", ago(60))
    await watch(app)
    body, d, _ = await device(admin)
    assert d["status"] == "degraded" and body["thresholds"]["stale_after_seconds"] == 120


@pytest.mark.parametrize("bad", ["unavailable", "unknown", "not a time"])
async def test_no_valid_communication_timestamp_is_offline(admin, app, argus, bad):
    await connect(admin)
    set_state(argus, f"{INV}_last_successful_communication", bad)
    await watch(app)
    _, d, m = await device(admin, "inverter")
    assert d["status"] == "offline" and d["communication"]["last_at"] is None
    assert m["last_successful_communication"]["status"] == "unavailable"
    assert m["ac_output_voltage"]["status"] == "stale"  # last value kept but not presented as current
    async with db.session() as session:
        await tbb.record(session, app.state.registry)
    assert "inverter" not in tbb._last_written  # nothing stored for an offline device


@pytest.mark.parametrize("bad", ["unavailable", "unknown", "garbage"])
async def test_unavailable_measurement_is_never_zero(admin, app, argus, bad):
    await connect(admin)
    set_state(argus, f"{INV}_ac_input_voltage", bad)
    set_state(argus, f"{INV}_ac_input_frequency", bad)
    await watch(app)
    _, d, m = await device(admin, "inverter")
    assert d["status"] == "online"  # the device still communicates (e.g. no shore power connected)
    for k in ("ac_input_voltage", "ac_input_frequency"):
        assert m[k]["status"] == "unavailable" and m[k]["value"] is None and m[k]["state"] == bad
    assert m["ac_output_voltage"]["status"] == "ok"
    async with db.session() as session:
        await tbb.record(session, app.state.registry)
    h = (await admin.get("/api/tbb/history", params={"device": "inverter", "range": "6h"})).json()
    assert h["series"]["ac_input_voltage"]["points"] == []  # a gap, not a zero
    assert h["series"]["ac_output_voltage"]["points"][0]["avg"] == 120.1


async def test_failure_history_alone_does_not_mean_offline(admin, app, argus):
    await connect(admin)
    set_state(argus, f"{SF}_communication_failures", 4812)
    set_state(argus, f"{SF}_reconnect_cycles", 97)
    await watch(app)
    _, d, _ = await device(admin)
    assert d["status"] == "online"


async def test_missing_entity_is_not_found(admin, app, argus):
    await connect(admin)
    await watch(app)
    argus.states = [s for s in argus.states if s["entity_id"] != f"{SF}_pv_voltage"]
    assert f"{SF}_pv_voltage" in await watch(app)
    _, _, m = await device(admin)
    assert m["pv_voltage"]["status"] == "not_found" and m["pv_voltage"]["value"] is None


async def test_without_communication_entity_falls_back_to_report_time(admin, app, argus):
    devices = (await admin.get("/api/modules/tbb_power/settings")).json()["values"]["devices"]
    devices[0]["entities"]["last_successful_communication"] = None
    assert (await admin.put("/api/modules/tbb_power/settings", json={"devices": devices})).status_code == 200
    await connect(admin)
    await watch(app)
    _, d, m = await device(admin)
    assert d["communication"]["source"] == "report_time"
    assert d["status"] == "stale" and m["output_power"]["status"] == "stale"  # reports are an hour old
    # A fresh report on the real clock (NOW is fixed at import, so it can be minutes old on a slow run).
    set_state(argus, f"{SF}_output_power", 415, last_updated=ago(0), last_reported=ago(0))
    await watch(app)
    _, d, m = await device(admin)
    assert d["status"] == "online" and m["output_power"]["status"] == "ok" and m["pv_voltage"]["status"] == "stale"


async def test_disconnected_home_assistant(admin, app, argus):
    await connect(admin)
    await watch(app)
    argus.status = 500
    with pytest.raises(AdapterError):
        await watch(app)
    body, d, m = await device(admin)
    assert body["connection"]["state"] == "error" and body["connection"]["last_success_at"]
    assert d["status"] == "disconnected"
    assert m["output_power"]["status"] == "stale" and m["output_power"]["value"] == 412
    async with db.session() as session:
        assert await tbb.record(session, app.state.registry) == 0
    argus.status = 200
    await watch(app)
    body, d, _ = await device(admin)
    assert body["connection"]["state"] == "connected" and d["status"] == "online"


async def test_not_set_up(admin, app, argus):
    body = await current(admin)
    assert body["connection"]["state"] == "not_set_up"
    assert all(d["status"] == "disconnected" for d in body["devices"])
    assert all(m["value"] is None for d in body["devices"] for m in d["measures"])
    assert await watch(app) == set()


# ---- history -------------------------------------------------------------------------------------
async def test_samples_and_history_for_both_devices(admin, app, argus):
    await connect(admin)
    await watch(app)
    async with db.session() as session:
        assert await tbb.record(session, app.state.registry) == 2
        assert await tbb.record(session, app.state.registry) == 0  # throttled to sample_seconds
    h = (await admin.get("/api/tbb/history", params={"device": "solar", "range": "6h"})).json()
    assert set(h["series"]) == {"output_power", "pv_voltage", "battery_voltage", "charging_current"}
    assert h["series"]["output_power"]["points"][0]["avg"] == 412
    h = (await admin.get("/api/tbb/history", params={"device": "inverter", "range": "24h"})).json()
    assert set(h["series"]) == set(INVERTER) and h["series"]["ac_input_frequency"]["unit"] == "Hz"
    assert (await admin.get("/api/tbb/history", params={"device": "nope"})).status_code == 404


async def test_history_import_from_home_assistant(admin, app, argus):
    await connect(admin)
    await poll(app)
    t0 = NOW - timedelta(days=2)
    argus.history = [[
        {"entity_id": f"{INV}_ac_output_voltage", "state": "120.0", "last_changed": iso(t0)},
        {"entity_id": f"{INV}_ac_output_voltage", "state": "unavailable", "last_changed": iso(t0 + timedelta(hours=1))},
        {"entity_id": f"{INV}_ac_output_voltage", "state": "119.5", "last_changed": iso(t0 + timedelta(hours=2))},
    ]]
    r = await admin.post("/api/tbb/import-history?days=3")
    assert r.status_code == 200, r.text
    assert r.json()["imported"]["inverter"] > 0
    h = (await admin.get("/api/tbb/history", params={"device": "inverter", "range": "7d"})).json()
    assert {p["avg"] for p in h["series"]["ac_output_voltage"]["points"]} == {120.0, 119.5}
    assert (await admin.post("/api/tbb/import-history")).json()["imported"]["inverter"] == 0  # only once


# ---- module and Home Assistant plumbing ------------------------------------------------------------
async def test_module_can_be_turned_off(admin, app, argus):
    await connect(admin)
    assert (await admin.post("/api/modules/tbb_power/disable")).status_code == 200
    assert (await admin.get("/api/tbb/current")).status_code == 403
    assert not any("tbb_power" in m for m in ha_cache.watched(app.state.registry).values())
    await admin.post("/api/modules/tbb_power/enable")
    assert (await admin.get("/api/tbb/current")).status_code == 200


async def test_full_poll_and_fast_watch_can_run_together(admin, app, argus):
    """Both write ha_entities and ha_connection; running at the same moment must not deadlock."""
    await connect(admin)
    for i in range(5):
        bump(argus, f"{SF}_output_power", 400 + i, seconds=i)
        await asyncio.gather(poll(app), watch(app), poll(app), watch(app))
    _, _, m = await device(admin)
    assert m["output_power"]["value"] == 404


async def test_upgrade_migration_adds_inverter_and_diagnostics(app):
    """0.9.0 settings (solar charger only, no diagnostics) get the v0.2.3 entities; ids already set are kept."""
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    old = {"devices": [{"key": "solar", "name": "Roof", "model": "SF100-50", "kind": "solar_charger", "enabled": True,
                        "entities": {"output_power": "sensor.my_power", "pv_voltage": None}}],
           "stale_seconds": 60, "sample_seconds": 60, "keep_days": 365}
    path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0008_tbb_power_v023_settings.py"
    spec = importlib.util.spec_from_file_location("m0008", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def run(sync_conn):
        with Operations.context(MigrationContext.configure(sync_conn)):
            mod.upgrade()

    async with db.engine.begin() as conn:
        await conn.execute(text("UPDATE core_modules SET settings = CAST(:s AS JSONB) WHERE id = 'tbb_power'"),
                           {"s": json.dumps(old)})
        await conn.run_sync(run)
        new = (await conn.execute(text("SELECT settings FROM core_modules WHERE id = 'tbb_power'"))).scalar_one()
    solar, inverter = new["devices"]
    assert solar["name"] == "Roof" and solar["entities"]["output_power"] == "sensor.my_power"
    assert solar["entities"]["pv_voltage"] is None  # cleared on purpose by the admin: kept
    assert solar["entities"]["last_successful_communication"] == f"{SF}_last_successful_communication"
    assert inverter["kind"] == "inverter" and inverter["rated_power_w"] == 2000
    assert "stale_seconds" not in new
    tbb.TBBSettings.model_validate(new)


def test_bucket_series_keeps_one_unit_and_gaps():
    start = NOW - timedelta(hours=1)
    rows = [(start + timedelta(minutes=i), {"t": 30.0 + i} if i != 5 else {}, {"t": "°C" if i < 10 else "°F"})
            for i in range(20)]
    pts, unit = dev.bucket_series(rows, "t", start, NOW, buckets=60)
    assert unit == "°F" and len(pts) == 10 and pts[0]["avg"] == 40.0
    pts, _ = dev.bucket_series(rows[:10], "t", start, NOW, buckets=60)
    assert len(pts) == 9  # minute 5 had no value: a gap, not a zero


@pytest.mark.parametrize("age,expected", [(0, "online"), (15, "online"), (15.1, "degraded"), (45, "degraded"),
                                          (45.1, "stale")])
def test_status_thresholds_exactly(age, expected):
    kind = dev.SOLAR_CHARGER
    readings = {dev.LAST_COMM: dev.Reading("sensor.x", True, True, None, iso(NOW - timedelta(seconds=age)), None, NOW)}
    v = dev.device_view("solar", "Solar", "", kind, readings, NOW, dev.Freshness(15, 45), "connected")
    assert v["status"] == expected
