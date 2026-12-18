"""Home Assistant integration and the propane module, against a mocked Home Assistant.

The sample readings are the real ones Lukas read from Argus while testing the API.
"""

import json
import logging
from datetime import UTC, datetime, timedelta
from functools import partial

import httpx
import pytest

from rvcc.adapters import AdapterError
from rvcc.adapters.homeassistant import HAClient
from rvcc.db import db
from rvcc.modules import homeassistant as ha
from rvcc.modules import propane
from rvcc.modules.propane import calc

TOKEN = "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.secret-test-token"
NOW = datetime.now(UTC)


def iso(dt: datetime) -> str:
    return dt.isoformat()


def st(entity_id, state, unit=None, device_class=None, name=None, reported=None, **attrs):
    reported = reported or NOW
    a = {"friendly_name": name or entity_id, **attrs}
    if unit:
        a["unit_of_measurement"] = unit
    if device_class:
        a["device_class"] = device_class
    a.setdefault("state_class", "measurement")
    return {"entity_id": entity_id, "state": str(state), "attributes": a, "last_changed": iso(reported - timedelta(hours=1)),
            "last_updated": iso(reported - timedelta(hours=1)), "last_reported": iso(reported)}


def mopeka(suffix, level_in, temp_f, battery, quality, name, reported=None):
    b = f"sensor.basement_pro_check_{suffix}"
    return [
        st(f"{b}_tank_level", level_in, "in", "distance", f"{name} Tank level", reported),
        st(f"{b}_temperature", temp_f, "°F", "temperature", f"{name} Temperature", reported),
        st(f"{b}_battery", battery, "%", "battery", f"{name} Battery", reported),
        st(f"{b}_reading_quality", quality, "%", None, f"{name} Reading quality", reported),
    ]


def argus_states(psg_state=None, with_helpers=True, reported=None):
    states = [
        *mopeka("5b05", 15.63, 50.0, 70.2, 100, "DRV Side Tank", reported),
        *mopeka("0d31", 12.13, 53.6, 60.6, 100, "PSG Side Tank", reported),
        st("sun.sun", "above_horizon"),
        {"entity_id": "light.porch", "state": "off", "attributes": {"friendly_name": "Porch light"},
         "last_changed": iso(NOW), "last_updated": iso(NOW)},
    ]
    if with_helpers:
        states += [st("sensor.drv_side_tank_percentage", 100.0, "%", None, "DRV Side Tank Percentage", reported),
                   st("sensor.psg_side_tank_percentage", 80.87, "%", None, "PSG Side Tank Percentage", reported)]
    if psg_state is not None:
        for s in states:
            if "0d31" in s["entity_id"] or s["entity_id"].startswith("sensor.psg"):
                s["state"] = psg_state
    return states


class FakeArgus:
    """A mocked Home Assistant REST API. Records requests so tests can check headers and paths."""

    def __init__(self, states=None):
        self.states = states if states is not None else argus_states()
        self.history: list = []
        self.requests: list[httpx.Request] = []
        self.fail_next = 0
        self.status = 200

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, text="401: Unauthorized")
        if self.fail_next:
            self.fail_next -= 1
            return httpx.Response(502)
        if self.status != 200:
            return httpx.Response(self.status)
        p = request.url.path
        if p == "/api/":
            return httpx.Response(200, json={"message": "API running."})
        if p == "/api/config":
            return httpx.Response(200, json={"location_name": "Argus", "version": "2026.12.1"})
        if p == "/api/states":
            return httpx.Response(200, json=self.states)
        if p.startswith("/api/states/"):
            eid = p.rsplit("/", 1)[1]
            s = next((s for s in self.states if s["entity_id"] == eid), None)
            return httpx.Response(200, json=s) if s else httpx.Response(404)
        if p.startswith("/api/history/period/"):
            return httpx.Response(200, json=self.history)
        return httpx.Response(404)


@pytest.fixture
def argus(monkeypatch):
    fake = FakeArgus()
    monkeypatch.setattr(ha, "HAClient", partial(HAClient, transport=httpx.MockTransport(fake.handler)))
    propane._last_written.clear()
    propane._estimate_cache.clear()
    propane._import_tried.clear()
    ha._backoff["until"] = 0.0
    return fake


async def connect(admin):
    r = await admin.put("/api/modules/homeassistant/settings", json={"url": "http://10.100.0.20/", "token": TOKEN})
    assert r.status_code == 200, r.text
    return r


async def poll(app):
    async with db.session() as session:
        return await ha.refresh(session, {**app.state.registry.settings_for("homeassistant"),
                                          **await app.state.registry.full_settings(session, "homeassistant")},
                                app.state.registry)


# ---- the client --------------------------------------------------------------------------------
async def test_client_sends_bearer_token_and_reads_states():
    fake = FakeArgus()
    async with HAClient("http://10.100.0.20", TOKEN, transport=httpx.MockTransport(fake.handler)) as c:
        assert (await c.ping()) == {"message": "API running."}
        states = await c.states()
    assert len(states) == 12
    assert fake.requests[0].url == "http://10.100.0.20/api/"
    assert all(r.method == "GET" for r in fake.requests)  # monitoring only


async def test_client_errors_never_contain_the_token():
    fake = FakeArgus()
    async with HAClient("http://10.100.0.20", "wrong-token", transport=httpx.MockTransport(fake.handler)) as c:
        with pytest.raises(AdapterError) as exc:
            await c.states()
    assert "401" in str(exc.value) and "wrong-token" not in str(exc.value)


async def test_client_retries_server_errors_and_timeouts():
    fake = FakeArgus()
    fake.fail_next = 1
    async with HAClient("http://x", TOKEN, retries=1, transport=httpx.MockTransport(fake.handler)) as c:
        assert len(await c.states()) == 12  # one retry after HTTP 502

    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    async with HAClient("http://x", TOKEN, retries=0, transport=httpx.MockTransport(slow)) as c:
        with pytest.raises(AdapterError, match="did not answer in time"):
            await c.states()


# ---- the integration module ----------------------------------------------------------------------
async def test_token_is_never_returned_or_logged(admin, app, argus, caplog):
    caplog.set_level(logging.DEBUG)
    r = await connect(admin)
    assert TOKEN not in r.text
    assert r.json()["values"]["token"] == "********" and r.json()["values"]["url"] == "http://10.100.0.20"
    for path in ("/api/modules/homeassistant/settings", "/api/homeassistant/status", "/api/modules"):
        assert TOKEN not in (await admin.get(path)).text
    # Saving other settings with the mask keeps the stored token.
    await admin.put("/api/modules/homeassistant/settings", json={"token": "********", "poll_seconds": 45})
    test = (await admin.post("/api/modules/homeassistant/test")).json()
    assert test["ok"] is True and "Argus" in test["detail"] and "12 entities" in test["detail"]
    await poll(app)
    assert TOKEN not in caplog.text
    assert TOKEN not in json.dumps((await admin.get("/api/homeassistant/entities")).json(), default=str)


async def test_status_before_setup_and_after_discovery(admin, app, argus):
    s = (await admin.get("/api/homeassistant/status")).json()
    assert s["state"] == "not_set_up" and s["token_set"] is False and s["url"] == "http://10.100.0.20"
    r = await admin.post("/api/homeassistant/discover")
    assert r.status_code == 400
    await connect(admin)
    r = await admin.post("/api/homeassistant/discover")
    assert r.status_code == 200 and r.json()["entity_count"] == 12
    s = (await admin.get("/api/homeassistant/status")).json()
    assert s["state"] == "connected" and s["entity_count"] == 12 and s["ha_version"] == "2026.12.1"
    assert s["last_success_at"] is not None and s["consecutive_failures"] == 0


async def test_entity_browser_filters(admin, app, argus):
    await connect(admin)
    await poll(app)
    all_ = (await admin.get("/api/homeassistant/entities")).json()
    assert all_["total"] == 12 and "sensor" in all_["domains"] and "light" in all_["domains"]
    assert "battery" in all_["device_classes"] and "°F" in all_["units"]
    r = (await admin.get("/api/homeassistant/entities", params={"q": "pro_check battery"})).json()
    assert {i["entity_id"] for i in r["items"]} == {"sensor.basement_pro_check_5b05_battery", "sensor.basement_pro_check_0d31_battery"}
    r = (await admin.get("/api/homeassistant/entities", params={"device_class": "temperature", "unit": "°F"})).json()
    assert r["total"] == 2
    r = (await admin.get("/api/homeassistant/entities", params={"q": "psg side tank percentage"})).json()
    assert r["items"][0]["entity_id"] == "sensor.psg_side_tank_percentage" and r["items"][0]["state"] == "80.87"
    one = (await admin.get("/api/homeassistant/entities/sensor.basement_pro_check_5b05_tank_level")).json()
    assert one["unit"] == "in" and one["available"] is True and one["attributes"]["device_class"] == "distance"


async def test_failures_are_recorded_and_alerted(admin, app, argus):
    await connect(admin)
    await poll(app)
    argus.status = 500
    for _ in range(3):
        with pytest.raises(AdapterError):
            await poll(app)
    s = (await admin.get("/api/homeassistant/status")).json()
    assert s["state"] == "error" and s["consecutive_failures"] == 3 and "HTTP 500" in s["last_error"]
    assert s["last_success_at"] is not None  # the last good contact is kept
    await admin.post("/api/alerts/evaluate")
    titles = [a["title"] for a in (await admin.get("/api/alerts")).json()]
    assert "Home Assistant not reachable" in titles
    argus.status = 200
    await poll(app)
    await admin.post("/api/alerts/evaluate")
    assert "Home Assistant not reachable" not in [a["title"] for a in (await admin.get("/api/alerts")).json()]


async def test_entities_that_disappear_are_marked_gone(admin, app, argus):
    await connect(admin)
    await poll(app)
    argus.states = [s for s in argus.states if s["entity_id"] != "light.porch"]
    await poll(app)
    r = (await admin.get("/api/homeassistant/entities", params={"q": "porch"})).json()
    assert r["total"] == 0
    r = (await admin.get("/api/homeassistant/entities", params={"q": "porch", "include_gone": True})).json()
    assert r["items"][0]["present"] is False


# ---- propane -------------------------------------------------------------------------------------
async def test_propane_defaults_use_the_argus_entities(admin):
    s = (await admin.get("/api/modules/propane/settings")).json()["values"]
    drv, psg = s["tanks"]
    assert drv["height_entity"] == "sensor.basement_pro_check_5b05_tank_level"
    assert drv["percent_entity"] == "sensor.drv_side_tank_percentage" and drv["capacity_lb"] == 30
    assert psg["quality_entity"] == "sensor.basement_pro_check_0d31_reading_quality"
    assert s["low_pct"] == 20 and s["critical_pct"] == 10 and s["stale_minutes"] == 120 and s["sensor_alert_level"] == "info"


async def test_propane_current_from_home_assistant(admin, app, argus):
    await connect(admin)
    await poll(app)
    cur = (await admin.get("/api/propane/current")).json()
    drv, psg = cur["tanks"]
    assert drv["location"] == "DRV" and drv["percent"] == 100.0 and drv["remaining_lb"] == 30.0
    assert drv["percent_source"] == "homeassistant" and drv["height_in"] == 15.63
    assert drv["temp_c"] == 10.0 and drv["battery_pct"] == 70.2 and drv["quality_pct"] == 100
    assert psg["percent"] == 80.9 and psg["remaining_lb"] == 24.3 and psg["temp_c"] == 12.0
    assert drv["status"] == "normal" and drv["availability"] == "ok"
    c = cur["combined"]
    assert c["complete"] and c["capacity_lb"] == 60 and c["remaining_lb"] == 54.3 and c["percent"] == 90.4
    assert c["status"] == "normal"
    assert cur["estimate"]["forecast_ok"] is False and cur["estimate"]["days_remaining"] is None


async def test_propane_floorplan_positions(admin, app, argus):
    await connect(admin)
    await poll(app)
    drv, psg = (await admin.get("/api/propane/current")).json()["tanks"]
    assert drv["floorplan"] is None and psg["floorplan"] is None
    r = await admin.put("/api/propane/positions", json={"positions": {"drv": {"x": 74.5, "y": 14}}})
    assert r.status_code == 200, r.text
    drv, psg = (await admin.get("/api/propane/current")).json()["tanks"]
    assert drv["floorplan"] == {"x": 74.5, "y": 14.0} and psg["floorplan"] is None
    # Entities and the rest of the tank stay as they were.
    s = (await admin.get("/api/modules/propane/settings")).json()["values"]
    tank = next(t for t in s["tanks"] if t["key"] == "drv")
    assert tank["percent_entity"] == "sensor.drv_side_tank_percentage"
    assert (await admin.put("/api/propane/positions", json={"positions": {"nope": None}})).status_code == 404
    assert (await admin.put("/api/propane/positions", json={"positions": {"drv": {"x": 120, "y": 0}}})).status_code == 422
    r = await admin.put("/api/propane/positions", json={"positions": {"drv": None}})
    assert r.json() == {"positions": {}}


async def test_percentage_falls_back_to_liquid_height(admin, app, argus):
    argus.states = argus_states(with_helpers=False)
    await connect(admin)
    await poll(app)
    drv, psg = (await admin.get("/api/propane/current")).json()["tanks"]
    assert drv["percent"] == 100.0 and drv["percent_source"] == "calculated"  # 15.63 in clamps to 100%
    assert psg["percent"] == 80.9 and psg["percent_source"] == "calculated"  # 12.13 / 15
    await admin.put("/api/modules/propane/settings", json={"height_fallback": False})
    drv, _ = (await admin.get("/api/propane/current")).json()["tanks"]
    assert drv["availability"] == "not_found" and drv["status"] == "offline"
    assert drv["percent"] == 100.0 and drv["percent_source"] == "last_known"  # the stored reading, marked


async def test_unavailable_tank_is_never_empty_and_total_is_incomplete(admin, app, argus):
    await connect(admin)
    await poll(app)
    async with db.session() as s:
        await propane.record(s, app.state.registry)  # a stored last-known sample
    argus.states = argus_states(psg_state="unavailable")
    await poll(app)
    cur = (await admin.get("/api/propane/current")).json()
    psg = cur["tanks"][1]
    assert psg["availability"] == "unavailable" and psg["status"] == "offline" and psg["is_current"] is False
    assert psg["percent"] == 80.9 and psg["percent_source"] == "last_known"  # last known, marked
    c = cur["combined"]
    assert c["complete"] is True and c["stale"] == ["PSG"]  # last known reading is used, flagged stale
    assert c["status"] == "warning"
    # Without any stored reading the total is incomplete (no zero assumed for the missing tank).
    async with db.session() as s:
        from sqlalchemy import text
        await s.execute(text("delete from propane_samples where tank_key='psg'"))
        await s.commit()
    c = (await admin.get("/api/propane/current")).json()["combined"]
    assert c["complete"] is False and c["missing"] == ["PSG"] and c["percent"] is None and c["remaining_lb"] == 30.0


async def test_stale_sensor_uses_last_reported(admin, app, argus):
    argus.states = argus_states(reported=NOW - timedelta(minutes=150))
    await connect(admin)
    await poll(app)
    drv = (await admin.get("/api/propane/current")).json()["tanks"][0]
    assert drv["availability"] == "stale" and drv["status"] == "offline" and drv["percent"] == 100.0
    assert drv["age_seconds"] >= 150 * 60


async def test_propane_alerts_are_raised_once_and_cleared(admin, app, argus):
    await connect(admin)
    low = argus_states()
    for s in low:
        if s["entity_id"] == "sensor.drv_side_tank_percentage":
            s["state"] = "15"
        if s["entity_id"] == "sensor.basement_pro_check_0d31_battery":
            s["state"] = "8"
        if s["entity_id"] == "sensor.basement_pro_check_0d31_reading_quality":
            s["state"] = "40"
    argus.states = low
    await poll(app)
    for _ in range(3):
        await admin.post("/api/alerts/evaluate")
    alerts = (await admin.get("/api/alerts")).json()
    titles = sorted(a["title"] for a in alerts)
    assert titles == ["Propane low: DRV Side Tank 15%", "Propane reading quality poor: PSG Side Tank 40%",
                      "Propane sensor battery critical: PSG Side Tank 8%"]
    # Noise just above the threshold does not clear and re-raise the alert (hysteresis).
    next(s for s in low if s["entity_id"] == "sensor.drv_side_tank_percentage")["state"] = "21"
    await poll(app)
    await admin.post("/api/alerts/evaluate")
    assert any(a["title"].startswith("Propane low") for a in (await admin.get("/api/alerts")).json())
    # Sensor goes unavailable: the low alert is kept (not cleared and re-raised later), plus a sensor alert.
    for s in low:
        if s["entity_id"].startswith(("sensor.drv", "sensor.basement_pro_check_5b05")):
            s["state"] = "unavailable"
    await poll(app)
    await admin.post("/api/alerts/evaluate")
    titles = [a["title"] for a in (await admin.get("/api/alerts")).json()]
    assert any(t.startswith("Propane low: DRV") for t in titles)
    assert "Propane sensor unavailable: DRV Side Tank" in titles
    # Refilled: everything for DRV clears.
    argus.states = argus_states()
    await poll(app)
    await admin.post("/api/alerts/evaluate")
    titles = [a["title"] for a in (await admin.get("/api/alerts")).json()]
    assert not any("DRV" in t for t in titles)
    raised = (await admin.get("/api/alerts", params={"include_cleared": True})).json()
    assert len([a for a in raised if a["title"].startswith("Propane low")]) == 1  # one alert, never duplicated


async def test_empty_tank_alerts_once_until_refilled(admin, app, argus):
    """An empty Mopeka tank's reading jumps between 0% and ~20%. After the critical alert, stay quiet until refilled."""
    await connect(admin)
    states = argus_states()
    drv = next(s for s in states if s["entity_id"] == "sensor.drv_side_tank_percentage")
    argus.states = states

    async def reading(pct):
        drv["state"] = str(pct)
        await poll(app)
        await admin.post("/api/alerts/evaluate")
        return [a for a in (await admin.get("/api/alerts", params={"include_cleared": True})).json()
                if a["key"] == "propane:drv:level"]

    assert [a["severity"] for a in await reading(15)] == ["warning"]
    assert [a["severity"] for a in await reading(0)] == ["critical"]
    alert_id = (await reading(0))[0]["id"]
    await admin.post(f"/api/alerts/{alert_id}/ack")
    for pct in (20, 24, 0, 35, 19, 3, 60, 0):  # the empty tank's jumpy readings
        rows = await reading(pct)
        assert len(rows) == 1 and rows[0]["id"] == alert_id  # the same alert, never cleared or raised again
        assert rows[0]["severity"] == "critical" and rows[0]["cleared_at"] is None
        assert rows[0]["acknowledged_at"] is not None  # stays acknowledged: not shown or spoken again
    assert "until it reads 80% or more" in rows[0]["detail"]
    # Refilled: the alert clears, and the next drain alerts again from the start.
    rows = await reading(100)
    assert rows[0]["cleared_at"] is not None
    rows = await reading(15)
    assert len(rows) == 2 and [a["severity"] for a in rows if a["cleared_at"] is None] == ["warning"]


async def test_samples_are_throttled_and_history_is_served(admin, app, argus):
    await connect(admin)
    for _ in range(3):
        await poll(app)  # each poll calls the propane consumer
    async with db.session() as s:
        from sqlalchemy import func, select
        n = await s.scalar(select(func.count()).select_from(propane.PropaneSample))
    assert n == 2  # one per tank, not one per poll
    h = (await admin.get("/api/propane/history", params={"range": "24h"})).json()
    assert [t["key"] for t in h["tanks"]] == ["drv", "psg"]
    assert h["series"]["drv"][0]["percent"] == 100.0 and h["series"]["psg"][0]["battery"] == 60.6
    assert h["combined"][0]["lb"] == pytest.approx(54.26, abs=0.05)
    assert h["estimate"]["forecast_ok"] is False


async def test_history_import_from_home_assistant(admin, app, argus):
    await connect(admin)
    await poll(app)
    start = NOW - timedelta(days=2)

    def series(eid, values):
        return [{"entity_id": eid, "state": str(v), "last_changed": iso(start + timedelta(hours=h))} for h, v in values]

    argus.history = [
        series("sensor.drv_side_tank_percentage", [(0, 60), (12, 58), (24, "unavailable"), (25, 55)]),
        series("sensor.basement_pro_check_5b05_temperature", [(0, 41)]),
    ]
    r = await admin.post("/api/propane/import-history", params={"days": 3})
    assert r.status_code == 200, r.text
    imported = r.json()["imported"]
    assert imported["drv"] > 400 and imported["psg"] == 0  # nothing in HA history for PSG
    h = (await admin.get("/api/propane/history", params={"range": "7d"})).json()
    pts = h["series"]["drv"]
    assert pts[0]["percent"] == 60 and pts[0]["temp_c"] == 5.0  # 41 °F
    assert min(p["percent"] for p in pts) == 55
    # A second import adds nothing.
    assert (await admin.post("/api/propane/import-history")).json()["imported"]["drv"] == 0


async def test_propane_settings_validation(admin):
    r = await admin.put("/api/modules/propane/settings", json={"low_pct": 5, "critical_pct": 10})
    assert r.status_code == 422
    tanks = [{"key": "a", "location": "A", "name": "A"}, {"key": "a", "location": "B", "name": "B"}]
    assert (await admin.put("/api/modules/propane/settings", json={"tanks": tanks})).status_code == 422
    tanks = [{"key": "front", "location": "FRT", "name": "Front 40 lb", "capacity_lb": 40, "percent_entity": " "}]
    r = await admin.put("/api/modules/propane/settings", json={"tanks": tanks})
    assert r.status_code == 200 and r.json()["values"]["tanks"][0]["percent_entity"] is None


async def test_equipment_can_read_home_assistant(admin, app, argus):
    from tests.test_integrations import _run

    await connect(admin)
    await poll(app)
    r = await admin.post("/api/control-center/equipment", json={
        "name": "Bay temperature", "kind": "temperature", "source_key": "sensor.basement_pro_check_0d31_temperature"})
    assert r.status_code == 201, r.text
    await admin.put("/api/modules/rv_sensors/settings", json={"provider": "homeassistant"})
    await _run(app, "rv_sensors")
    climate = (await admin.get("/api/sensors/summary")).json()["climate"]
    reading = climate[0]["reading"]
    assert reading["status"] == "live" and reading["source"] == "homeassistant" and reading["value"] == 12.0  # 53.6 °F


# ---- calculations --------------------------------------------------------------------------------
def _hist(days: float, start_pct: float, lb_per_day: float, cap: float = 30, refill_at: float | None = None,
          noise: float = 0.8):
    import random

    rnd = random.Random(4)
    t0 = (NOW - timedelta(days=days)).replace(minute=0, second=0, microsecond=0)  # hour-aligned: not time-of-day flaky
    pts, level = [], start_pct
    for i in range(int(days * 24 * 12)):  # every 5 minutes
        at = t0 + timedelta(minutes=5 * i)
        level -= lb_per_day / cap * 100 / (24 * 12)
        if refill_at is not None and abs((at - t0).total_seconds() / 86400 - refill_at) < 1 / (24 * 12) / 2:
            level = 98
        pts.append((at, max(0, level + rnd.uniform(-noise, noise))))
    return pts


def test_consumption_estimate_with_refill_and_noise():
    pts = _hist(10, 60, 1.5, refill_at=5)
    est = calc.consumption([calc.TankHistory("drv", "DRV", 30, pts)], now=NOW, refill_min_pct=15, min_days=3)
    assert len(est["refills"]) == 1 and est["refills"][0]["to_pct"] > 90
    assert est["forecast_ok"] and est["avg_lb_per_day"] == pytest.approx(1.5, rel=0.12)
    assert calc.days_remaining(30, est, True) == pytest.approx(20, rel=0.15)
    assert calc.days_remaining(30, est, False) is None  # incomplete total: no forecast
    refill_days = [d for d in est["daily"] if d["refill"]]
    assert len(refill_days) == 1
    normal = [d["lb"] for d in est["daily"][1:-1] if not d["refill"]]
    assert all(0.9 < v < 2.1 for v in normal)


def test_no_forecast_without_enough_history():
    est = calc.consumption([calc.TankHistory("drv", "DRV", 30, _hist(1.5, 60, 1.5))], now=NOW, min_days=3)
    assert est["forecast_ok"] is False and "at least 3 days" in est["reason"]
    flat = calc.consumption([calc.TankHistory("drv", "DRV", 30, _hist(6, 60, 0.0))], now=NOW, min_days=3)
    assert flat["forecast_ok"] is False and "too little" in flat["reason"]


def test_unit_conversions():
    assert calc.to_inches(397, "mm") == pytest.approx(15.63, abs=0.01)
    assert calc.to_celsius(50.0, "°F") == pytest.approx(10.0)
    assert calc.pct_from_height(12.13, 15) == pytest.approx(80.87, abs=0.01)
    assert calc.pct_from_height(16, 15) == 100
