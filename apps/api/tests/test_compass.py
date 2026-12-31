"""Compass Connect module and the Home Assistant WebSocket, against a mocked Home Assistant.

The entity ids and readings are the ones from Lukas's 3904BH (ha-onecontrol 1.0.62).
"""

import asyncio
import json
from datetime import timedelta
from functools import partial

import httpx
import pytest
from sqlalchemy import select, text

from rvcc.adapters import AdapterError
from rvcc.adapters import homeassistant_ws as hws
from rvcc.adapters.homeassistant import HAClient
from rvcc.core.models import AuditEvent
from rvcc.db import db
from rvcc.modules import compass
from rvcc.modules import homeassistant as ha
from rvcc.modules.compass import floorplan as fp
from rvcc.modules.compass import history as hist
from rvcc.modules.compass import state as cstate
from rvcc.modules.homeassistant import cache as ha_cache

from .test_homeassistant import NOW, TOKEN, FakeArgus, argus_states, connect, iso, poll, st

GD = "gd_compass"


def light(name, on=True, brightness=None):
    attrs = {"supported_color_modes": ["brightness"], "effect_list": ["Blink Slow", "Blink Medium", "Blink Fast",
                                                                     "Swell Slow", "Swell Medium", "Swell Fast"]}
    if on and brightness is not None:
        attrs["brightness"] = brightness
    return st(f"light.{GD}_{name}_light", "on" if on else "off", None, None, name, None, **attrs)


def switch(name, on=False, **attrs):
    return st(f"switch.{GD}_{name}", "on" if on else "off", None, None, name, None, **attrs)


def binary(name, on=True, **attrs):
    return st(f"binary_sensor.{GD}_{name}", "on" if on else "off", None, None, name, None, **attrs)


def compass_states(**over):
    states = [
        light("bedroom", False), light("bunk_room", False), light("kitchen_ceiling", True, 255),
        light("kitchen_accent", True, 199),  # 78 %
        switch("awning_light"), switch("porch_light", True, dtc_code=0, dtc_name="DTC_STORAGE_FAILURE", dtc_fault=True),
        switch("overhead_light"),
        switch("slide_ceiling_light", dtc_code=562, dtc_name="RGB_OUTPUT_G1_OVER_CURRENT", dtc_fault=True),
        switch("water_pump", dtc_code=12, dtc_name="CONFIGURATION_FAILURE", dtc_fault=True), switch("tank_heater"),
        switch("generator"), binary("generator_quiet_hours", False),
        st(f"sensor.{GD}_fresh_tank_level", 0, "%"), st(f"sensor.{GD}_grey_tank_1_level", 66, "%"),
        st(f"sensor.{GD}_grey_tank_2_level", 0, "%"), st(f"sensor.{GD}_black_tank_1_level", 33, "%"),
        st(f"sensor.{GD}_black_tank_2_level", 0, "%"),
        st(f"sensor.{GD}_system_voltage", 14.06, "V", "voltage"),
        st(f"sensor.{GD}_ac_voltage", "unavailable"), st(f"sensor.{GD}_system_temperature", "unavailable"),
        *[st(f"sensor.{GD}_slide_{n}", "Stopped") for n in range(1, 5)],
        st(f"sensor.{GD}_front_awning", "Stopped"), st(f"sensor.{GD}_rear_awning", "Stopped"),
        st(f"sensor.{GD}_fifth_wheel_leveler_position", "Stopped"),
        binary("gateway_connected"), binary("gateway_authenticated"),
        binary("data_healthy", True, transport="bluetooth", raw_gateway_connected=True, raw_gateway_authenticated=True,
               last_event_age_seconds=2),
        binary("in_motion_lockout", False),
        st(f"sensor.{GD}_device_count", 27), st(f"sensor.{GD}_table_id", 4), st(f"sensor.{GD}_protocol_version", 6),
        st(f"sensor.{GD}_bonded_adapter", "hci0"),
    ]
    for eid, value in over.items():
        for s in states:
            if s["entity_id"].endswith(eid):
                s["state"] = value
    return states


class FakeCompassArgus(FakeArgus):
    """Adds POST /api/services: updates states optimistically, like the integration does."""

    def __init__(self, states):
        super().__init__(states)
        self.calls: list[tuple[str, str, dict]] = []
        self.service_status = 200

    def handler(self, request):
        if request.method == "POST" and request.url.path.startswith("/api/services/"):
            if request.headers.get("Authorization") != f"Bearer {TOKEN}":
                return httpx.Response(401)
            _, _, _, domain, service = request.url.path.split("/")
            data = json.loads(request.content)
            self.calls.append((domain, service, data))
            if self.service_status != 200:
                return httpx.Response(self.service_status)
            ids = data["entity_id"] if isinstance(data["entity_id"], list) else [data["entity_id"]]
            changed = []
            for s in self.states:
                if s["entity_id"] in ids:
                    s["state"] = "on" if service == "turn_on" else "off"
                    if service == "turn_off":
                        s["attributes"].pop("brightness", None)
                    elif "brightness_pct" in data:
                        s["attributes"]["brightness"] = round(data["brightness_pct"] * 255 / 100)
                    elif domain == "light":
                        s["attributes"].setdefault("brightness", 128)
                    s["last_updated"] = s["last_reported"] = iso(ha_cache.now())
                    changed.append(s)
            return httpx.Response(200, json=changed)
        return super().handler(request)


@pytest.fixture
def argus(monkeypatch):
    fake = FakeCompassArgus(argus_states() + compass_states())
    monkeypatch.setattr(ha, "HAClient", partial(HAClient, transport=httpx.MockTransport(fake.handler)))
    ha._backoff["until"] = 0.0
    ha.live.update(state="off", since=None, last_event_at=None, last_error=None, events=0, failures=0)
    compass._pending.clear()
    compass._last_command.clear()
    compass._last_brightness.clear()
    compass._import_tried.add("*")  # tests import history explicitly
    hist._last.clear()
    hist._loaded.clear()
    return fake


async def setup(admin, app):
    await connect(admin)
    await poll(app)


def by_key(snap):
    return {d["key"]: d for d in snap["devices"]}


async def make_user(admin, make_client, name, role):
    r = await admin.post("/api/users", json={"username": name, "display_name": name, "password": "family-pass-1",
                                             "role": role})
    assert r.status_code == 201, r.text
    return await make_client(name, "family-pass-1")


# ---- settings and defaults ---------------------------------------------------------------------
def test_defaults_map_every_entity_from_the_spec():
    s = compass.CompassSettings()
    keys = {d.key: d for d in s.devices}
    assert len([d for d in s.devices if d.kind == "dimmable_light" and d.source == "compass"]) == 4
    assert len([d for d in s.devices if d.kind == "switched_light" and d.source == "compass"]) == 4
    assert len([d for d in s.devices if d.kind == "holding_tank"]) == 5
    # 0.24.0: the master bathroom's SONOFF relay, a switch entity treated as a light (not Compass hardware).
    mb = keys["master_bathroom_light"]
    assert (mb.kind, mb.source, mb.entity_id) == ("switched_light", "ha", "switch.master_bathroom_master_bathroom_light")
    assert keys["slide_ceiling_light"].enabled is False and keys["slide_ceiling_light"].installed == "unverified"
    assert not s.submodule_on("generator") and s.submodule_on("lighting")
    assert all(d.capacity_gal is None for d in s.devices)  # never invented
    assert keys["fresh"].low_pct == 33 and keys["grey_1"].approaching_pct == 66 and keys["black_1"].full_pct == 100
    assert keys["water_pump"].effective_control_role == "adult"
    assert keys["kitchen_accent"].effective_control_role == "member"
    for k in ("slide_1", "front_awning", "leveler", "generator", "fresh", "system_voltage"):
        assert keys[k].effective_control_role == "none"


async def test_settings_reject_control_of_monitoring_only_equipment(admin):
    s = (await admin.get("/api/modules/compass/settings")).json()["values"]
    for d in s["devices"]:
        if d["key"] == "slide_1":
            d["control_role"] = "adult"
    r = await admin.put("/api/modules/compass/settings", json={"devices": s["devices"]})
    assert r.status_code == 422
    assert "monitoring only" in r.text


async def test_settings_reject_wrong_domain(admin):
    s = (await admin.get("/api/modules/compass/settings")).json()["values"]
    s["devices"][0]["entity_id"] = "switch.gd_compass_bedroom_light"
    r = await admin.put("/api/modules/compass/settings", json={"devices": s["devices"]})
    assert r.status_code == 422 and "light." in r.text


# ---- state -------------------------------------------------------------------------------------
async def test_current_state_lights_tanks_and_health(admin, app, argus):
    await setup(admin, app)
    snap = (await admin.get("/api/compass/current")).json()
    d = by_key(snap)
    assert snap["health"]["status"] == "healthy"
    assert snap["health"]["data_healthy_attributes"]["transport"] == "bluetooth"
    assert snap["health"]["values"]["device_count"]["value"] == 27
    assert d["kitchen_accent"]["is_on"] is True and d["kitchen_accent"]["brightness_pct"] == 78
    assert d["bedroom"]["is_on"] is False and d["bedroom"]["brightness_pct"] is None
    assert "Swell Fast" in d["kitchen_accent"]["effect_list"]
    assert d["porch_light"]["is_on"] is True
    assert "slide_ceiling_light" not in d  # hidden until identified
    assert "generator" not in d  # generator submodule off by default
    assert "ac_voltage" not in d and "system_temperature" not in d  # unavailable: hidden
    assert d["system_voltage"]["value"] == 14.06
    assert d["grey_1"]["value"] == 66 and d["grey_1"]["fill_label"] == "About 2/3 full"
    assert d["grey_1"]["level"] == "approaching" and d["grey_1"]["severity"] == "warning"
    assert d["fresh"]["fill_label"] == "Empty" and d["fresh"]["level"] == "low"
    assert d["black_1"]["fill_label"] == "About 1/3 full" and d["black_1"]["level"] == "ok"
    assert d["fresh"]["estimated_gal"] is None
    assert d["slide_1"]["state"] == "Stopped" and d["slide_1"]["can_control"] is False
    assert d["water_pump"]["raw_diagnostics"]["verified"] is False
    assert d["kitchen_accent"]["can_control"] is True


async def test_unavailable_tank_is_never_zero(admin, app, argus):
    for s in argus.states:
        if s["entity_id"] == f"sensor.{GD}_black_tank_1_level":
            s["state"] = "unavailable"
    await setup(admin, app)
    d = by_key((await admin.get("/api/compass/current")).json())
    assert d["black_1"]["available"] is False
    assert d["black_1"]["value"] is None and d["black_1"]["fill_label"] is None and d["black_1"]["level"] is None


async def test_capacity_gives_estimated_gallons_only_when_configured(admin, app, argus):
    await setup(admin, app)
    s = (await admin.get("/api/modules/compass/settings")).json()["values"]
    for d in s["devices"]:
        if d["key"] == "grey_1":
            d["capacity_gal"] = 39
            d["name"] = "Galley grey"
    assert (await admin.put("/api/modules/compass/settings", json={"devices": s["devices"]})).status_code == 200
    d = by_key((await admin.get("/api/compass/current")).json())
    assert d["grey_1"]["name"] == "Galley grey"
    assert d["grey_1"]["entity_id"] == f"sensor.{GD}_grey_tank_1_level"  # renaming keeps the entity
    assert d["grey_1"]["estimated_gal"] == 25.7
    assert d["grey_2"]["estimated_gal"] is None


def test_fill_labels_and_alerts():
    assert cstate.fill_label(0) == "Empty" and cstate.fill_label(100) == "Full"
    assert cstate.fill_label(33) == "About 1/3 full" and cstate.fill_label(67) == "About 2/3 full"
    assert cstate.fill_label(50) == "About 50% full" and cstate.fill_label(None) is None
    assert cstate.tank_alert("black", 100, None, 66, 100) == ("full", "critical")
    assert cstate.tank_alert("grey", 0, None, 66, 100) == ("ok", None)
    assert cstate.tank_alert("fresh", 66, 33, None, None) == ("ok", None)
    assert cstate.tank_alert("fresh", None, 33, None, None) == (None, None)


@pytest.mark.parametrize("over,status", [
    ({"gateway_connected": "off"}, "disconnected"),
    ({"gateway_connected": "unavailable"}, "disconnected"),
    ({"gateway_authenticated": "off"}, "auth_problem"),
    ({"data_healthy": "off"}, "degraded"),
])
async def test_gateway_health(admin, app, argus, over, status):
    argus.states = argus_states() + compass_states(**over)
    await setup(admin, app)
    snap = (await admin.get("/api/compass/current")).json()
    assert snap["health"]["status"] == status
    d = by_key(snap)
    assert d["kitchen_accent"]["can_control"] is False
    assert d["kitchen_accent"]["control_blocked"]["code"] == "gateway_unhealthy"
    r = await admin.post("/api/compass/devices/kitchen_accent/command", json={"action": "off"})
    assert r.status_code == 409
    assert argus.calls == []


async def test_old_last_changed_alone_is_not_stale(admin, app, argus):
    for s in argus.states:  # nothing changed for two days; the integration still says healthy
        s["last_changed"] = s["last_updated"] = s["last_reported"] = iso(NOW - timedelta(days=2))
    await setup(admin, app)
    snap = (await admin.get("/api/compass/current")).json()
    assert snap["health"]["status"] == "healthy"
    assert by_key(snap)["grey_1"]["available"] is True


async def test_home_assistant_down_disables_controls(admin, app, argus):
    await setup(admin, app)
    argus.status = 500
    for _ in range(2):
        with pytest.raises(AdapterError):
            await poll(app)
    snap = (await admin.get("/api/compass/current")).json()
    assert snap["health"]["status"] == "ha_unavailable"
    assert by_key(snap)["grey_1"]["value"] == 66  # last known value stays visible
    assert by_key(snap)["kitchen_accent"]["control_blocked"]["code"] == "ha_unavailable"


# ---- commands ----------------------------------------------------------------------------------
async def test_dim_light_sends_validated_service_call(admin, app, argus):
    await setup(admin, app)
    r = await admin.post("/api/compass/devices/kitchen_accent/command", json={"action": "on", "brightness_pct": 25})
    assert r.status_code == 200, r.text
    assert argus.calls == [("light", "turn_on", {"entity_id": f"light.{GD}_kitchen_accent_light", "brightness_pct": 25})]
    assert r.json()["brightness_pct"] == 25  # HA reported brightness 64
    assert r.json()["pending"] is None
    async with db.session() as s:
        entry = (await s.execute(select(AuditEvent).where(AuditEvent.action == "compass.command"))).scalars().one()
    assert entry.detail["service"] == "light.turn_on" and entry.detail["brightness_pct"] == 25


async def test_off_then_on_restores_previous_brightness(admin, app, argus):
    await setup(admin, app)
    r = await admin.post("/api/compass/devices/kitchen_accent/command", json={"action": "off"})
    assert r.json()["is_on"] is False and r.json()["brightness_pct"] is None
    assert r.json()["last_brightness_pct"] == 78  # kept for the UI while off
    compass._last_command.clear()
    await admin.post("/api/compass/devices/kitchen_accent/command", json={"action": "on"})
    assert argus.calls[-1] == ("light", "turn_on", {"entity_id": f"light.{GD}_kitchen_accent_light"})


async def test_switch_light_and_rejections(admin, app, argus):
    await setup(admin, app)
    r = await admin.post("/api/compass/devices/porch_light/command", json={"action": "off"})
    assert r.status_code == 200
    assert argus.calls[-1] == ("switch", "turn_off", {"entity_id": f"switch.{GD}_porch_light"})
    r = await admin.post("/api/compass/devices/porch_light/command", json={"action": "on", "brightness_pct": 50})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_supported"
    for key in ("slide_1", "front_awning", "leveler", "fresh", "system_voltage"):
        r = await admin.post(f"/api/compass/devices/{key}/command", json={"action": "on"})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "monitoring_only", key
    r = await admin.post("/api/compass/devices/generator/command", json={"action": "on"})
    assert r.status_code == 409
    r = await admin.post("/api/compass/devices/slide_ceiling_light/command", json={"action": "on"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "device_off"
    r = await admin.post("/api/compass/devices/nope/command", json={"action": "on"})
    assert r.status_code == 404
    r = await admin.post("/api/compass/devices/kitchen_accent/command", json={"action": "on", "brightness_pct": 0})
    assert r.status_code == 422
    r = await admin.post("/api/compass/devices/kitchen_accent/command", json={"action": "toggle"})
    assert r.status_code == 422
    assert len(argus.calls) == 1


async def test_disabled_submodule_blocks_commands(admin, app, argus):
    await setup(admin, app)
    r = await admin.put("/api/modules/compass/settings", json={"submodules": {"lighting": {"enabled": False}}})
    assert r.status_code == 200
    snap = (await admin.get("/api/compass/current")).json()
    assert "kitchen_accent" not in by_key(snap)
    r = await admin.post("/api/compass/devices/kitchen_accent/command", json={"action": "off"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "submodule_off"


async def test_unavailable_light_cannot_be_controlled(admin, app, argus):
    for s in argus.states:
        if s["entity_id"] == f"light.{GD}_bedroom_light":
            s["state"] = "unavailable"
    await setup(admin, app)
    d = by_key((await admin.get("/api/compass/current")).json())
    assert d["bedroom"]["is_on"] is None  # unknown, not "off"
    r = await admin.post("/api/compass/devices/bedroom/command", json={"action": "on"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "unavailable"


async def test_roles(admin, app, argus, make_client):
    await setup(admin, app)
    kid = await make_user(admin, make_client, "kid", "member")
    guest = await make_user(admin, make_client, "guest", "viewer")
    assert (await kid.post("/api/compass/devices/porch_light/command", json={"action": "off"})).status_code == 200
    r = await kid.post("/api/compass/devices/water_pump/command", json={"action": "on"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_permitted"
    r = await guest.post("/api/compass/devices/bedroom/command", json={"action": "on"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_permitted"
    assert by_key((await guest.get("/api/compass/current")).json())["bedroom"]["can_control"] is False
    # Hidden devices are only listed for admins.
    assert "slide_ceiling_light" not in by_key((await kid.get("/api/compass/current?include_hidden=true")).json())
    assert "slide_ceiling_light" in by_key((await admin.get("/api/compass/current?include_hidden=true")).json())


async def test_failed_command_is_reported_and_marked(admin, app, argus):
    await setup(admin, app)
    argus.service_status = 500
    r = await admin.post("/api/compass/devices/bedroom/command", json={"action": "on"})
    assert r.status_code == 502
    d = by_key((await admin.get("/api/compass/current")).json())
    assert d["bedroom"]["pending"]["status"] == "failed"
    assert d["bedroom"]["is_on"] is False  # state stays what Home Assistant reports


async def test_pending_until_home_assistant_reports(admin, app, argus):
    await setup(admin, app)
    # Home Assistant accepts the call but reports nothing changed (yet).
    orig = argus.handler

    def no_change(request):
        if request.method == "POST":
            argus.calls.append(("light", "turn_on", json.loads(request.content)))
            return httpx.Response(200, json=[])
        return orig(request)

    argus.handler = no_change
    app_ha = partial(HAClient, transport=httpx.MockTransport(no_change))
    ha.HAClient = app_ha  # restored by monkeypatch in the fixture
    r = await admin.post("/api/compass/devices/bedroom/command", json={"action": "on"})
    assert r.status_code == 200
    assert r.json()["pending"]["status"] == "sent"
    compass._pending["bedroom"]["sent_at"] -= timedelta(seconds=20)
    d = by_key((await admin.get("/api/compass/current")).json())
    assert d["bedroom"]["pending"]["status"] == "unconfirmed"
    # A wall switch (or a late report) brings the state: the pending marker clears once it matches.
    compass._pending["bedroom"]["status"] = "sent"
    compass._pending["bedroom"]["sent_at"] = ha_cache.now()
    for s in argus.states:
        if s["entity_id"] == f"light.{GD}_bedroom_light":
            s["state"] = "on"
            s["attributes"]["brightness"] = 128
    await poll(app)
    assert by_key((await admin.get("/api/compass/current")).json())["bedroom"]["pending"] is None


async def test_slider_flood_is_throttled(admin, app, argus):
    await setup(admin, app)
    r1 = await admin.post("/api/compass/devices/bedroom/command", json={"action": "on", "brightness_pct": 40})
    r2 = await admin.post("/api/compass/devices/bedroom/command", json={"action": "on", "brightness_pct": 41})
    assert r1.status_code == 200 and r2.status_code == 429
    assert len(argus.calls) == 1


async def test_all_lights_off_touches_lights_only(admin, app, argus):
    for s in argus.states:  # pump and heater are on: they must stay on
        if s["entity_id"] in (f"switch.{GD}_water_pump", f"switch.{GD}_tank_heater", f"switch.{GD}_generator"):
            s["state"] = "on"
    await setup(admin, app)
    r = await admin.post("/api/compass/lights/off")
    assert r.status_code == 200, r.text
    assert sorted(r.json()["sent"]) == ["kitchen_accent", "kitchen_ceiling", "porch_light"]
    sent = {e for _, _, data in argus.calls for e in data["entity_id"]}
    assert sent == {f"light.{GD}_kitchen_accent_light", f"light.{GD}_kitchen_ceiling_light", f"switch.{GD}_porch_light"}
    assert all(service == "turn_off" for _, service, _ in argus.calls)
    assert not any("pump" in e or "heater" in e or "generator" in e or "slide_ceiling" in e for e in sent)


async def test_room_on_and_off(admin, app, argus):
    await setup(admin, app)
    r = await admin.post("/api/compass/lights/off", json={"room": "kitchen"})
    assert sorted(r.json()["sent"]) == ["kitchen_accent", "kitchen_ceiling"]
    r = await admin.post("/api/compass/lights/on", json={"room": "Outside"})
    assert sorted(r.json()["sent"]) == ["awning_light"]  # porch is already on
    assert argus.calls[-1] == ("switch", "turn_on", {"entity_id": [f"switch.{GD}_awning_light"]})
    assert (await admin.post("/api/compass/lights/on", json={})).status_code == 422


async def test_home_assistant_allow_list_is_the_last_guard(app, argus):
    async with db.session() as s:
        for domain, service, data in (("cover", "open_cover", {"entity_id": "cover.x"}),
                                      ("switch", "toggle", {"entity_id": "switch.x"}),
                                      ("light", "turn_on", {"entity_id": "switch.x"}),
                                      ("light", "turn_on", {"entity_id": "light.x", "flash": "long"}),
                                      ("homeassistant", "restart", {})):
            with pytest.raises(ha.NotAllowed):
                await ha.call_service(s, app.state.registry, domain, service, data)
    assert argus.calls == []


# ---- live updates over WebSocket ---------------------------------------------------------------
class FakeSocket:
    """Stands in for a websockets connection to Home Assistant."""

    def __init__(self, auth_ok=True):
        self.sent: list[dict] = []
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.inbox.put_nowait(json.dumps({"type": "auth_required", "ha_version": "2026.12.1"}))
        self.auth_ok = auth_ok
        self.closed = False
        self.subscribed = False
        self.later: list = []  # events sent before the subscription are held until it is confirmed

    def _put(self, item):
        if self.subscribed:
            self.inbox.put_nowait(item)
        else:
            self.later.append(item)

    def push(self, new_state, entity_id=None):
        eid = entity_id or (new_state or {}).get("entity_id")
        self._put(json.dumps({"id": 1, "type": "event", "event": {
            "event_type": "state_changed", "data": {"entity_id": eid, "old_state": None, "new_state": new_state}}}))

    def close_from_server(self):
        self._put(None)

    async def send(self, raw):
        msg = json.loads(raw)
        self.sent.append(msg)
        if msg["type"] == "auth":
            self.inbox.put_nowait(json.dumps({"type": "auth_ok" if self.auth_ok and msg["access_token"] == TOKEN
                                                      else "auth_invalid"}))
        if msg["type"] == "subscribe_events":
            self.inbox.put_nowait(json.dumps({"id": msg["id"], "type": "result", "success": True, "result": None}))
            self.subscribed = True
            for item in self.later:
                self.inbox.put_nowait(item)
            self.later = []

    async def recv(self):
        item = await self.inbox.get()
        if item is None:
            import websockets
            raise websockets.ConnectionClosedOK(None, None)
        return item

    async def close(self):
        self.closed = True


async def test_ws_authenticates_subscribes_and_batches(monkeypatch):
    sock = FakeSocket()
    sock.push(light("bedroom", True, 128))
    sock.push(light("bedroom", True, 255))  # newer state of the same entity wins
    sock.push(None, entity_id="sensor.removed")
    sock.close_from_server()
    batches = []

    async def fake_connect(url, timeout):
        assert url == "ws://10.100.0.20/api/websocket"
        return sock

    async def on_batch(states, removed):
        batches.append((states, removed))

    connected = []

    async def on_connected():
        connected.append(True)

    monkeypatch.setattr(hws, "connect", fake_connect)
    await hws.stream_states("http://10.100.0.20", TOKEN, on_batch, on_connected=on_connected, batch_seconds=0.05)
    assert sock.sent[0] == {"type": "auth", "access_token": TOKEN}
    assert sock.sent[1] == {"id": 1, "type": "subscribe_events", "event_type": "state_changed"}
    assert connected == [True] and sock.closed
    states = [s for b in batches for s in b[0]]
    assert [s["attributes"]["brightness"] for s in states] == [255]
    assert batches[-1][1] == ["sensor.removed"]
    assert hws.ws_url("https://ha.example") == "wss://ha.example/api/websocket"


async def test_ws_bad_token(monkeypatch):
    sock = FakeSocket(auth_ok=False)

    async def fake_connect(url, timeout):
        return sock

    monkeypatch.setattr(hws, "connect", fake_connect)
    with pytest.raises(AdapterError) as exc:
        await hws.stream_states("http://10.100.0.20", TOKEN, lambda s, r: None)
    assert "rejected the access token" in str(exc.value) and TOKEN not in str(exc.value)


async def test_ws_job_feeds_cache_and_wall_switch_reaches_compass(admin, app, argus, monkeypatch):
    await setup(admin, app)
    sock = FakeSocket()

    async def fake_connect(url, timeout):
        return sock

    monkeypatch.setattr(hws, "connect", fake_connect)
    reg = app.state.registry
    from rvcc.core.contract import JobContext

    events = []
    from rvcc.core import realtime

    orig = realtime.hub.broadcast

    async def spy(event):
        events.append(event)
        await orig(event)

    monkeypatch.setattr(realtime.hub, "broadcast", spy)
    task = asyncio.create_task(ha.ws_job(JobContext("homeassistant", reg.settings_for("homeassistant"), reg)))
    for _ in range(100):
        if ha.live["state"] == "connected":
            break
        await asyncio.sleep(0.02)
    assert ha.live["state"] == "connected"
    status = (await admin.get("/api/homeassistant/status")).json()
    assert status["live"]["state"] == "connected"
    # Somebody presses the bedroom wall switch.
    sock.push(light("bedroom", True, 230))
    for _ in range(100):
        d = by_key((await admin.get("/api/compass/current")).json())
        if d["bedroom"]["is_on"]:
            break
        await asyncio.sleep(0.05)
    assert d["bedroom"]["is_on"] is True and d["bedroom"]["brightness_pct"] == 90
    assert any(e.payload.get("module") == "compass" for e in events)
    # While the socket is up the 5 s watch poll is skipped.
    n = len(argus.requests)
    await ha.watch_job(JobContext("homeassistant", reg.settings_for("homeassistant"), reg))
    assert len(argus.requests) == n
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ha.live["state"] == "off"


async def test_compass_module_listed(admin):
    mods = {m["id"]: m for m in (await admin.get("/api/modules")).json()}
    assert mods["compass"]["enabled"] is True
    assert {c["id"] for c in mods["compass"]["cards"]} == {"compass.lighting", "compass.tanks", "compass.health",
                                                           "compass.floorplan", "compass.utilities", "compass.motion"}
    async with db.session() as s:
        await s.execute(text("select 1"))


# ---- Phase 2: scenes, effects --------------------------------------------------------------------
async def put_settings(admin, **values):
    return await admin.put("/api/modules/compass/settings", json=values)


async def test_scenes_only_take_lights(admin):
    r = await put_settings(admin, scenes=[{"key": "x", "name": "Bad", "actions": [{"device": "water_pump", "on": True}]}])
    assert r.status_code == 422 and "not a light" in r.text
    r = await put_settings(admin, scenes=[{"key": "x", "name": "Bad", "actions": [{"device": "porch_light", "on": True,
                                                                                    "brightness_pct": 40}]}])
    assert r.status_code == 422
    r = await put_settings(admin, scenes=[{"key": "x", "name": "Bad", "actions": [{"device": "generator", "on": True}]}])
    assert r.status_code == 422


async def test_scene_activation(admin, app, argus):
    await setup(admin, app)
    r = await put_settings(admin, scenes=[{"key": "movie", "name": "Movie", "actions": [
        {"device": "kitchen_ceiling", "on": False}, {"device": "kitchen_accent", "on": True, "brightness_pct": 10},
        {"device": "bedroom", "on": True, "brightness_pct": 10}, {"device": "porch_light", "on": True},
        {"device": "slide_ceiling_light", "on": True}]}])
    assert r.status_code == 200, r.text
    assert (await admin.get("/api/compass/current")).json()["scenes"][0]["name"] == "Movie"
    r = await admin.post("/api/compass/scenes/movie/activate")
    assert r.status_code == 200, r.text
    assert sorted(r.json()["sent"]) == ["bedroom", "kitchen_accent", "kitchen_ceiling"]  # porch already on
    assert [x["key"] for x in r.json()["skipped"]] == ["slide_ceiling_light"]  # disabled
    calls = sorted((d, sv, tuple(sorted(data["entity_id"])), data.get("brightness_pct")) for d, sv, data in argus.calls)
    assert calls == [("light", "turn_off", (f"light.{GD}_kitchen_ceiling_light",), None),
                     ("light", "turn_on", (f"light.{GD}_bedroom_light", f"light.{GD}_kitchen_accent_light"), 10)]
    d = by_key((await admin.get("/api/compass/current")).json())
    assert d["bedroom"]["brightness_pct"] == 10 and d["kitchen_ceiling"]["is_on"] is False
    assert (await admin.post("/api/compass/scenes/nope/activate")).status_code == 404


async def test_effects_are_advanced_and_validated(admin, app, argus):
    await setup(admin, app)
    r = await admin.post("/api/compass/devices/kitchen_accent/command", json={"action": "on", "effect": "Disco"})
    assert r.status_code == 409
    r = await admin.post("/api/compass/devices/porch_light/command", json={"action": "on", "effect": "Blink Slow"})
    assert r.status_code == 409
    r = await admin.post("/api/compass/devices/kitchen_accent/command", json={"action": "on", "effect": "Swell Slow"})
    assert r.status_code == 200
    assert argus.calls[-1] == ("light", "turn_on", {"entity_id": f"light.{GD}_kitchen_accent_light", "effect": "Swell Slow"})


# ---- Phase 2: history, alerts --------------------------------------------------------------------
def set_entity(fake, entity_id, state):
    for s in fake.states:
        if s["entity_id"] == entity_id:
            s["state"] = str(state)
            s["last_changed"] = s["last_updated"] = s["last_reported"] = iso(ha_cache.now())


async def test_tank_history_is_stepped_with_gaps(admin, app, argus):
    await setup(admin, app)
    tank = f"sensor.{GD}_grey_tank_1_level"
    for v in (66, 66, 100, "unavailable", 0):
        set_entity(argus, tank, v)
        await poll(app)
    h = (await admin.get("/api/compass/history?range=24h")).json()["series"]
    assert [p[1] for p in h["grey_1"]["points"]] == [66, 100, None, 0]  # unchanged 66 not repeated; gap kept
    assert h["grey_1"]["last_change"]["from"] == 100 and h["grey_1"]["last_change"]["to"] == 0
    assert "slide_1" not in h and "kitchen_accent" not in h


async def test_pump_runtime(admin, app, argus):
    await setup(admin, app)
    async with db.session() as s:
        await s.execute(text("DELETE FROM compass_samples WHERE device_key = 'water_pump'"))
        now = ha_cache.now()
        from rvcc.modules.compass.models import CompassSample
        s.add_all([CompassSample(device_key="water_pump", at=now - timedelta(hours=3), value=1.0, source="live"),
                   CompassSample(device_key="water_pump", at=now - timedelta(hours=2), value=0.0, source="live")])
        await s.commit()
    hist._last.clear()
    hist._loaded.clear()
    d = by_key((await admin.get("/api/compass/current")).json())
    assert abs(d["water_pump"]["on_seconds_24h"] - 3600) < 5
    assert d["water_pump"]["on_since"] is None


async def test_history_import_from_home_assistant(admin, app, argus):
    await setup(admin, app)
    async with db.session() as s:
        await s.execute(text("DELETE FROM compass_samples"))
        await s.commit()
    hist._last.clear()
    hist._loaded.clear()
    t0 = ha_cache.now() - timedelta(days=3)
    tank = f"sensor.{GD}_black_tank_1_level"
    argus.history = [[{"entity_id": tank, "state": "0", "last_changed": iso(t0)},
                      {"state": "33", "last_changed": iso(t0 + timedelta(hours=5))},
                      {"state": "33", "last_changed": iso(t0 + timedelta(hours=6))},
                      {"state": "unavailable", "last_changed": iso(t0 + timedelta(hours=7))}]]
    r = await admin.post("/api/compass/import-history?days=5")
    assert r.status_code == 200, r.text
    assert r.json()["imported"]["black_1"] == 3
    h = (await admin.get("/api/compass/history?range=7d")).json()["series"]["black_1"]
    assert [p[1] for p in h["points"]] == [0, 33, None]


async def alerts_now(app):
    async with db.session() as s:
        return await compass.alert_conditions(s, app.state.registry)


async def test_tank_and_gateway_alerts(admin, app, argus):
    set_entity(argus, f"sensor.{GD}_black_tank_1_level", 100)
    await setup(admin, app)
    conds = {c.key: c for c in await alerts_now(app)}
    assert conds["compass:tank:black_1"].severity == "critical"
    assert conds["compass:tank:grey_1"].severity == "warning" and "approaching" in conds["compass:tank:grey_1"].title
    assert conds["compass:tank:fresh"].severity == "warning" and "empty" in conds["compass:tank:fresh"].title
    assert "compass:gateway" not in conds
    assert not any("water_pump" in k or "porch" in k for k in conds)  # never from the relay "fault codes"
    # Alerts can be turned off per tank; an unavailable tank raises nothing.
    s = (await admin.get("/api/modules/compass/settings")).json()["values"]
    for d in s["devices"]:
        if d["key"] == "fresh":
            d["alerts"] = False
    await put_settings(admin, devices=s["devices"])
    set_entity(argus, f"sensor.{GD}_black_tank_1_level", "unavailable")
    set_entity(argus, f"binary_sensor.{GD}_gateway_connected", "off")
    await poll(app)
    conds = {c.key: c for c in await alerts_now(app)}
    assert "compass:tank:fresh" not in conds and "compass:tank:black_1" not in conds
    assert conds["compass:gateway"].severity == "warning"


def test_when_a_raised_tank_alert_may_end():
    from rvcc.modules.compass import tank_alerts as ta
    now = ha_cache.now()

    def ago(**k):
        return now - timedelta(**k)

    def full_enough(v):
        return v >= 66

    # Flipping: counted from the last time it came down; a gap changes nothing.
    pts = [[ago(hours=30), 66], [ago(hours=20), 33], [ago(hours=5), 66], [ago(hours=4), 33], [ago(hours=3), None], [ago(hours=2), 33]]
    assert ta.good_since(pts, full_enough, now) == ago(hours=4)
    assert ta.good_since([[ago(hours=1), 66]], full_enough, now) == now
    # One step down is not enough until it lasts; empty is after ten minutes; a recorded dump at once.
    assert not ta.may_clear("black", 33, 66, ago(hours=11), now, False)
    assert ta.may_clear("black", 33, 66, ago(hours=12), now, False)
    assert not ta.may_clear("black", 0, 66, ago(minutes=9), now, False)
    assert ta.may_clear("black", 0, 66, ago(minutes=10), now, False)
    assert ta.may_clear("black", 33, 66, now, now, True)
    assert not ta.may_clear("fresh", 66, 33, ago(hours=2), now, False)
    assert ta.may_clear("fresh", 100, 33, ago(minutes=10), now, False)


async def test_tank_at_a_step_edge_raises_one_alert(admin, app, argus):
    from rvcc.modules.compass.models import CompassSample
    from rvcc.modules.control_center.models import Alert
    tank = f"sensor.{GD}_black_tank_1_level"
    set_entity(argus, tank, 66)
    await setup(admin, app)

    async def check(level):
        set_entity(argus, tank, level)
        await poll(app)
        assert (await admin.post("/api/alerts/evaluate")).status_code == 204
        async with db.session() as s:
            return list((await s.execute(select(Alert).where(Alert.key == "compass:tank:black_1")
                                         .order_by(Alert.raised_at))).scalars())

    for level in (66, 33, 66, 33, "unavailable", 33, 66, 33):
        rows = await check(level)
        assert len(rows) == 1 and rows[0].cleared_at is None and rows[0].severity == "warning", level
    assert "right now" in rows[0].detail
    # Getting worse still escalates, and flipping at the full edge keeps it critical.
    for level in (100, 66, 100, 66):
        rows = await check(level)
        assert len(rows) == 1 and rows[0].cleared_at is None and rows[0].severity == "critical", level
    # Empty for a moment keeps it; empty for ten minutes ends it.
    rows = await check(0)
    assert rows[0].cleared_at is None
    async with db.session() as s:
        await s.execute(text("UPDATE compass_samples SET at = at - interval '11 minutes' WHERE device_key = 'black_1'"))
        await s.execute(text("UPDATE cc_alerts SET raised_at = raised_at - interval '11 minutes'"))
        await s.commit()
    rows = await check(0)
    assert len(rows) == 1 and rows[0].cleared_at is not None
    # Filling up again after that is a new alert, and a dump logged by hand ends it at the next lower reading.
    rows = await check(66)
    assert len(rows) == 2 and rows[1].cleared_at is None
    r = await admin.post("/api/compass/events", json={"device": "black_1", "kind": "dump"})
    assert r.status_code == 201, r.text
    rows = await check(33)
    assert len(rows) == 2 and rows[1].cleared_at is not None


# ---- Phase 2: floorplan ------------------------------------------------------------------------
def png(w, h):
    import struct
    import zlib
    raw = b"".join(b"\x00" + b"\x80" * (w * 3) for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def test_image_inspection():
    assert fp.inspect(png(1440, 486)) == ("image/png", 1440, 486)
    jpeg = (b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
            b"\xff\xc0\x00\x11\x08\x01\xe6\x05\xa0\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01\xff\xd9")
    assert fp.inspect(jpeg) == ("image/jpeg", 1440, 486)
    with pytest.raises(fp.BadImage):
        fp.inspect(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>")
    with pytest.raises(fp.BadImage):
        fp.inspect(png(4, 4))


async def test_floorplan_upload_replace_and_positions(admin, app, argus, make_client):
    await setup(admin, app)
    assert (await admin.get("/api/compass/current")).json()["floorplan"] is None
    assert (await admin.get("/api/compass/floorplan")).status_code == 404
    r = await admin.put("/api/compass/floorplan", content=b"not an image", headers={"content-type": "image/png"})
    assert r.status_code == 422
    r = await admin.put("/api/compass/floorplan", content=png(1440, 486), headers={"content-type": "image/png"})
    assert r.status_code == 200 and r.json() == {"width": 1440, "height": 486, "version": 1}
    img = await admin.get("/api/compass/floorplan")
    assert img.status_code == 200 and img.headers["content-type"] == "image/png" and img.content[:4] == b"\x89PNG"
    r = await admin.put("/api/compass/floorplan", content=png(800, 300), headers={"content-type": "image/png"})
    assert r.json()["version"] == 2  # replaced
    r = await admin.put("/api/compass/positions", json={"positions": {"bedroom": {"x": 80, "y": 30},
                                                                      "kitchen_accent": {"x": 35.5, "y": 70}}})
    assert r.status_code == 200, r.text
    snap = (await admin.get("/api/compass/current")).json()
    assert snap["floorplan"]["width"] == 800
    assert by_key(snap)["bedroom"]["floorplan"] == {"x": 80, "y": 30}
    assert (await admin.put("/api/compass/positions", json={"positions": {"bedroom": {"x": 120, "y": 3}}})).status_code == 422
    assert (await admin.put("/api/compass/positions", json={"positions": {"nope": None}})).status_code == 404
    r = await admin.put("/api/compass/positions", json={"positions": {"bedroom": None}})
    assert by_key((await admin.get("/api/compass/current")).json())["bedroom"]["floorplan"] is None
    kid = await make_user(admin, make_client, "kid2", "member")
    assert (await kid.get("/api/compass/floorplan")).status_code == 200
    assert (await kid.put("/api/compass/floorplan", content=png(100, 100))).status_code == 403
    assert (await kid.put("/api/compass/positions", json={"positions": {}})).status_code == 403
    assert (await admin.delete("/api/compass/floorplan")).json() == {"removed": True}


async def test_missing_integration_is_not_a_disconnect_alert(admin, app, argus):
    argus.states = argus_states()  # OneControl not installed: no gd_compass entities at all
    await setup(admin, app)
    snap = (await admin.get("/api/compass/current")).json()
    assert snap["health"]["status"] == "not_configured"
    assert "OneControl" in snap["health"]["detail"]
    assert not [c for c in await alerts_now(app) if c.key == "compass:gateway"]
