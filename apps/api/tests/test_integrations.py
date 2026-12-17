"""Phase 4 modules: real providers selected in settings, location sources, secrets reaching jobs."""

from rvcc.core.contract import JobContext
from rvcc.db import db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.providers import polling_job
from tests.test_adapters import MODEM, RAW_DISH, SYSTEM_STATUS


async def _run(app, module_id: str):
    from importlib import import_module

    mod = import_module(f"rvcc.modules.{module_id}")
    reg = app.state.registry
    await polling_job(module_id, mod.poll).run(JobContext(module_id, reg.settings_for(module_id), registry=reg))


async def _health(admin, module_id):
    return next(m for m in (await admin.get("/api/modules")).json() if m["id"] == module_id)


async def test_glinet_provider_uses_secret_password(admin, app, monkeypatch):
    from rvcc.modules import network

    seen = {}

    async def fake_read(s):
        seen["password"] = s.glinet_password.get_secret_value()
        return {"status": SYSTEM_STATUS, "kmwan": None, "modem": MODEM}

    monkeypatch.setattr(network, "read_router", fake_read)
    r = await admin.put("/api/modules/network/settings", json={"provider": "glinet", "glinet_password": "s3cret"})
    assert r.status_code == 200 and "glinet_password" not in r.json()
    await _run(app, "network")
    assert seen["password"] == "s3cret"  # the job received the secret, the API never returned it
    net = (await admin.get("/api/network/current")).json()
    assert net["status"] == "live" and net["source"] == "glinet" and net["active_wan"] == "Starlink"
    assert net["cellular"]["carrier"] == "T-Mobile"


async def test_real_provider_without_credentials_reports_not_set_up(admin, app):
    await admin.put("/api/modules/network/settings", json={"provider": "glinet"})
    await _run(app, "network")
    m = await _health(admin, "network")
    assert m["health"] == "unknown" and "password" in m["health_detail"]
    r = (await admin.post("/api/modules/network/test")).json()
    assert r["ok"] is False


async def test_starlink_feeds_location_and_network(admin, app, monkeypatch):
    from rvcc.adapters import starlink as dish
    from rvcc.modules import network

    async def fake_dish(target, want_location=True, timeout=15):
        return RAW_DISH

    async def fake_router(s):
        return {"status": SYSTEM_STATUS, "kmwan": None, "modem": MODEM}

    monkeypatch.setattr(dish, "read", fake_dish)
    monkeypatch.setattr(network, "read_router", fake_router)
    await admin.put("/api/modules/starlink/settings", json={"provider": "dish"})
    await admin.put("/api/modules/location/settings", json={"provider": "starlink", "timezone": "America/Denver"})
    await admin.put("/api/modules/network/settings", json={"provider": "glinet", "glinet_password": "x"})
    await _run(app, "starlink")
    await _run(app, "location")
    await _run(app, "network")

    sl = (await admin.get("/api/starlink/current")).json()
    assert sl["status"] == "live" and sl["latency_ms"] == 31.2
    loc = (await admin.get("/api/location/current")).json()
    assert (loc["source"], loc["latitude"], loc["timezone"]) == ("starlink", 38.57, "America/Denver")
    net = (await admin.get("/api/network/current")).json()
    starlink_wan = net["wans"][0]
    assert starlink_wan["latency_ms"] == 31.2 and starlink_wan["down_mbps"] == 152.4  # merged from the dish


async def test_phone_location_fallback(admin, app):
    await admin.put("/api/modules/location/settings", json={"provider": "starlink"})
    await _run(app, "location")
    assert (await admin.get("/api/location/current")).json()["status"] == "unconfigured"

    r = await admin.post("/api/location/phone", json={"latitude": 44.43, "longitude": -110.59, "accuracy_m": 12})
    assert r.status_code == 204
    loc = (await admin.get("/api/location/current")).json()
    assert loc["source"] == "phone" and loc["latitude"] == 44.43 and loc["status"] == "live"


async def test_members_cannot_set_location(admin, make_client):
    await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "kid-pass-12", "role": "member"})
    kid = await make_client("kid", "kid-pass-12")
    assert (await kid.post("/api/location/phone", json={"latitude": 1, "longitude": 1})).status_code == 403


async def test_moving_detection_from_starlink(admin, app):
    from datetime import timedelta

    from rvcc.modules import location

    s = location.LocationSettings(provider="starlink")
    t0 = telemetry.now()
    async with db.session() as session:
        await telemetry.write(session, "starlink", [telemetry.Reading(
            "starlink.location", {"latitude": 40.0, "longitude": -105.0}, source="starlink", observed_at=t0 - timedelta(minutes=10), freshness_seconds=3600)], broadcast=False)
        await telemetry.write(session, "location", await location.compute(s, session), broadcast=False)
        # 10 minutes later, ~16 km further north: about 100 km/h.
        await telemetry.write(session, "starlink", [telemetry.Reading(
            "starlink.location", {"latitude": 40.1449, "longitude": -105.0}, source="starlink", observed_at=t0)], broadcast=False)
        [fix] = await location.compute(s, session)
    assert fix.value["moving"] is True and 90 < fix.value["speed_kph"] < 110


async def test_unifi_provider(admin, app, monkeypatch):
    from rvcc.modules import unifi

    connected = [{"mac": "a4:83:e7:00:00:01", "name": "iPad", "ap": "Front AP", "ip": "10.0.0.5", "signal_dbm": -50,
                  "wired": False}]

    async def fake(s):
        assert s.api_key.get_secret_value() == "key-1"
        return ({"devices": [], "clients_total": 4, "clients_wireless": 4, "aps_online": 2, "aps_total": 2,
                 "site": "Default"}, list(connected))

    monkeypatch.setattr(unifi, "read_controller", fake)
    r = await admin.put("/api/modules/unifi/settings", json={
        "provider": "controller", "url": "https://ctl", "api_key": "key-1",
        "presence": [{"name": "Kids iPad", "mac": "A4-83-E7-00-00-01", "kind": "tablet"},
                     {"name": "Phone", "mac": "a483.e700.0002"}]})
    assert r.status_code == 200, r.text
    await _run(app, "unifi")
    v = (await admin.get("/api/unifi/current")).json()
    assert v["status"] == "live" and v["clients_total"] == 4
    assert [(p["name"], p["nearby"], p["ap"]) for p in v["presence"]] == [("Kids iPad", True, "Front AP"), ("Phone", False, None)]
    assert "mac" not in v["presence"][0]  # MACs are for admins only
    assert (await admin.get("/api/unifi/clients")).json()["clients"][0]["mac"] == "a4:83:e7:00:00:01"
    assert "1 of 2 Nearby devices connected" in (await admin.post("/api/modules/unifi/test")).json()["detail"]
    bad = await admin.put("/api/modules/unifi/settings", json={"presence": [{"name": "x", "mac": "nope"}]})
    assert bad.status_code == 422


def test_presence_grace():
    from datetime import UTC, datetime, timedelta

    from rvcc.modules.unifi import PresenceDevice, presence

    dev = [PresenceDevice(name="iPad", mac="a4:83:e7:00:00:01")]
    t0 = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    on = presence(dev, [{"mac": "a4:83:e7:00:00:01", "ap": "Front"}], None, t0, 10)
    assert on[0]["nearby"] and on[0]["connected"] and on[0]["since"] == t0.isoformat()
    asleep = presence(dev, [], on, t0 + timedelta(minutes=5), 10)
    assert asleep[0]["nearby"] and not asleep[0]["connected"] and asleep[0]["since"] == t0.isoformat()
    gone = presence(dev, [], asleep, t0 + timedelta(minutes=11), 10)
    assert not gone[0]["nearby"] and gone[0]["last_seen"] == t0.isoformat()


async def test_simulated_starlink_and_unifi(admin, app):
    await _run(app, "starlink")
    await _run(app, "unifi")
    assert (await admin.get("/api/starlink/current")).json()["status"] == "demo"
    assert (await admin.get("/api/unifi/current")).json()["aps_total"] == 2


def test_diagnostics_redaction():
    from rvcc.modules.network import _redact

    out = _redact({"modem": {"iccid": "8901", "imei": "35", "carrier": "T-Mobile", "sims": [{"phone_number": "555"}]}})
    assert out == {"modem": {"iccid": "•••", "imei": "•••", "carrier": "T-Mobile", "sims": [{"phone_number": "•••"}]}}


async def test_connectivity_alerts(admin):
    async def put(entity, value, module):
        async with db.session() as s:
            await telemetry.write(s, module, [telemetry.Reading(entity, value, source="real")], broadcast=False)

    await put("network.status", {"active_wan": "Cellular", "failover_active": True, "wans": [{}]}, "network")
    await put("starlink.status", {"alerts": ["thermal_throttle", "install_pending"]}, "starlink")
    await put("unifi.status", {"devices": [{"id": "d2", "name": "Rear AP", "is_ap": True, "state": "offline"}]}, "unifi")
    await admin.post("/api/alerts/evaluate")
    titles = sorted(a["title"] for a in (await admin.get("/api/alerts")).json())
    assert titles == ["Starlink: firmware ready for update", "Starlink: thermal throttle", "Using backup internet: Cellular",
                      "Wi-Fi access point offline: Rear AP"]
    fw = next(a for a in (await admin.get("/api/alerts")).json() if a["title"] == "Starlink: firmware ready for update")
    assert fw["severity"] == "info"  # a routine dish notice, not a problem


async def test_stuck_starlink_ethernet_flag(admin):
    async def put(entity, value, module):
        async with db.session() as s:
            await telemetry.write(s, module, [telemetry.Reading(entity, value, source="real")], broadcast=False)

    def link_alert(alerts):
        return next(a for a in alerts if a["title"].startswith("Starlink:") and "ethernet" in a["title"].lower())

    # Dish connected and the router's Starlink WAN is up: the flag is stuck, so it is only an info notice.
    await put("network.status", {"active_wan": "Starlink", "failover_active": False,
                                 "wans": [{"name": "Starlink", "state": "up"}, {"name": "AT&T", "state": "up"}]}, "network")
    await put("starlink.status", {"state": "CONNECTED", "connected": True, "alerts": ["no_ethernet_link"]}, "starlink")
    await admin.post("/api/alerts/evaluate")
    a = link_alert((await admin.get("/api/alerts")).json())
    assert a["severity"] == "info" and "internet is working" in a["title"]

    # Router says the Starlink WAN is down: a real problem, raised as a warning.
    await put("network.status", {"active_wan": "AT&T", "failover_active": True,
                                 "wans": [{"name": "Starlink", "state": "down"}, {"name": "AT&T", "state": "up"}]}, "network")
    await admin.post("/api/alerts/evaluate")
    a = link_alert((await admin.get("/api/alerts")).json())
    assert a["severity"] == "warning" and a["title"] == "Starlink: no ethernet link"

    # The dish stops reporting it (e.g. after a reboot): the alert clears on the next check.
    await put("starlink.status", {"state": "CONNECTED", "connected": True, "alerts": []}, "starlink")
    await admin.post("/api/alerts/evaluate")
    assert not [a for a in (await admin.get("/api/alerts")).json() if "ethernet" in a["title"].lower()]


async def test_gpsd_location_with_phone_fallback(admin, app, monkeypatch):
    from rvcc.adapters import AdapterError, gpsd

    fix = {"latitude": 44.43, "longitude": -110.59, "speed_kph": 0.4, "heading": None, "accuracy_m": 5.0, "mode": 3}
    state = {"fail": True}

    async def fake_read(target, timeout=10):
        if state["fail"]:
            raise AdapterError("gpsd is running but has no position fix yet")
        return fix

    monkeypatch.setattr(gpsd, "read_fix", fake_read)
    await admin.put("/api/modules/location/settings", json={"provider": "gpsd", "gpsd_address": "10.100.0.254:2947"})
    await admin.post("/api/location/phone", json={"latitude": 40.0, "longitude": -105.0})
    await _run(app, "location")  # no fix yet: the phone position is used, health shows the problem
    loc = (await admin.get("/api/location/current")).json()
    assert loc["source"] == "phone"
    assert (await _health(admin, "location"))["health"] == "error"

    state["fail"] = False
    await _run(app, "location")
    loc = (await admin.get("/api/location/current")).json()
    assert (loc["source"], loc["latitude"], loc["moving"]) == ("gpsd", 44.43, False)
    assert (await admin.post("/api/modules/location/test")).json()["ok"] is True

    state["fail"] = True  # fix lost: the GPS position stays (and goes stale), the phone does not replace it
    await _run(app, "location")
    assert (await admin.get("/api/location/current")).json()["source"] == "gpsd"


async def test_unifi_password_mode_needs_credentials(admin, app):
    await admin.put("/api/modules/unifi/settings", json={"provider": "controller", "url": "https://ctl:8443", "auth": "password"})
    r = (await admin.post("/api/modules/unifi/test")).json()
    assert r["ok"] is False and "username and password" in r["detail"]


async def test_starlink_history_and_usage(admin, app):
    for _ in range(3):
        await _run(app, "starlink")
    h = (await admin.get("/api/starlink/history?hours=24")).json()
    assert h["points"] and "down_mbps" in h["points"][0] and "latency_ms" in h["points"][0]
    assert h["summary"]["down"]["avg"] > 0 and h["summary"]["peak_down"] >= h["summary"]["down"]["max"]
    assert h["usage"]["download"]["day_gb"] > 0
    v = (await admin.get("/api/starlink/current")).json()
    assert v["power_w"] and v["azimuth_deg"] is not None
