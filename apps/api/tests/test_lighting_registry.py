"""Lighting registry (0.24.0): lights from any Home Assistant integration next to the Compass lights.

The first one is Lukas's SONOFF MINI-D relay in the master bathroom (Matter over Wi-Fi). Home Assistant
calls it an outlet switch; RV Central treats it as an on/off light.
"""

import pytest

from rvcc.modules import compass

from .test_compass import GD, argus, by_key, setup, switch  # noqa: F401  (argus is a fixture)
from .test_homeassistant import st

MB = "switch.master_bathroom_master_bathroom_light"
FW = "update.master_bathroom_master_bathroom_light_firmware"
PO = "select.master_bathroom_master_bathroom_light_power_on_behavior"


def sonoff_states(on=False, available=True):
    return [
        st(MB, ("on" if on else "off") if available else "unavailable", None, "outlet", "Master Bathroom Light", None),
        st(FW, "off", None, "firmware", "Master Bathroom Light Firmware", None, installed_version="1.4.2",
           latest_version="1.4.2", title="SONOFF MINI-D"),
        st(PO, "previous", None, None, "Power-on behavior", None, options=["off", "on", "toggle", "previous"]),
        st("switch.basement_water_heater", "off", None, "outlet", "Water heater", None),
        st("light.ikea_reading_lamp", "off", None, None, "Reading lamp", None, supported_color_modes=["brightness"]),
    ]


@pytest.fixture
def sonoff(argus):  # noqa: F811
    argus.states.extend(sonoff_states())
    return argus


def mb_state(fake, value):
    for s in fake.states:
        if s["entity_id"] == MB:
            s["state"] = value


async def test_master_bathroom_light_is_a_light(admin, app, sonoff):
    await setup(admin, app)
    d = by_key((await admin.get("/api/compass/current")).json())["master_bathroom_light"]
    assert d["submodule"] == "lighting" and d["kind"] == "switched_light" and d["controls"] == ["on", "off"]
    assert d["name"] == "Master Bathroom Light" and d["room"] == "Master Bathroom" and d["icon"] == "bulb"
    assert (d["manufacturer"], d["model"], d["integration"], d["source"]) == ("SONOFF", "MINI-D", "Matter", "ha")
    assert d["is_on"] is False and d["available"] and d["can_control"]
    assert "brightness_pct" not in d  # never a slider
    assert d["floorplan"] == {"x": 65.0, "y": 34.0} and d["show_floorplan"] and d["include_in_all"]
    info = d["device_info"]
    assert info["firmware"]["installed_version"] == "1.4.2" and info["firmware"]["update_available"] is False
    assert info["power_on"]["option"] == "previous"


async def test_switch_entity_uses_switch_services(admin, app, sonoff):
    await setup(admin, app)
    r = await admin.post("/api/compass/devices/master_bathroom_light/command", json={"action": "on"})
    assert r.status_code == 200, r.text
    assert sonoff.calls[-1] == ("switch", "turn_on", {"entity_id": MB})
    assert r.json()["is_on"] is True
    compass._last_command.clear()
    r = await admin.post("/api/compass/devices/master_bathroom_light/command", json={"action": "on", "brightness_pct": 40})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_supported"
    # The power-on behaviour and firmware are never touched.
    assert not any(c[0] in ("select", "update") for c in sonoff.calls)


async def test_unavailable_relay_blocks_commands(admin, app, sonoff):
    mb_state(sonoff, "unavailable")
    await setup(admin, app)
    d = by_key((await admin.get("/api/compass/current")).json())["master_bathroom_light"]
    assert d["available"] is False and d["is_on"] is None and d["can_control"] is False
    r = await admin.post("/api/compass/devices/master_bathroom_light/command", json={"action": "on"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "unavailable"
    assert sonoff.calls == []


async def test_non_compass_light_does_not_wait_for_the_compass_gateway(admin, app, sonoff):
    for s in sonoff.states:
        if s["entity_id"] == f"binary_sensor.{GD}_gateway_connected":
            s["state"] = "off"
    await setup(admin, app)
    d = by_key((await admin.get("/api/compass/current")).json())
    assert d["porch_light"]["control_blocked"]["code"] == "gateway_unhealthy"
    assert d["master_bathroom_light"]["can_control"] is True


async def test_all_lights_include_the_relay_unless_excluded(admin, app, sonoff):
    mb_state(sonoff, "on")
    await setup(admin, app)
    r = await admin.post("/api/compass/lights/off")
    assert "master_bathroom_light" in r.json()["sent"]
    assert ("switch", "turn_off") in {(c[0], c[1]) for c in sonoff.calls}
    assert MB in {e for _, _, data in sonoff.calls for e in data["entity_id"]}
    # Room on/off follows the room.
    r = await admin.post("/api/compass/lights/on", json={"room": "Master Bathroom"})
    assert r.json()["sent"] == ["master_bathroom_light"]
    # Excluded from All lights: left alone.
    r = await admin.patch("/api/compass/lighting/lights/master_bathroom_light", json={"include_in_all": False})
    assert r.status_code == 200, r.text
    n = len(sonoff.calls)
    r = await admin.post("/api/compass/lights/off")
    assert "master_bathroom_light" not in r.json()["sent"] and all(MB not in str(c) for c in sonoff.calls[n:])


async def test_wall_switch_change_is_reflected(admin, app, sonoff):
    from .test_homeassistant import poll
    await setup(admin, app)
    mb_state(sonoff, "on")  # somebody flips the wall switch
    await poll(app)
    assert by_key((await admin.get("/api/compass/current")).json())["master_bathroom_light"]["is_on"] is True


async def test_discovery_suggests_but_requires_confirmation_for_switches(admin, app, sonoff):
    await setup(admin, app)
    r = await admin.get("/api/compass/lighting/discover")
    assert r.status_code == 200, r.text
    ents = {e["entity_id"]: e for e in r.json()["entities"]}
    assert ents["light.ikea_reading_lamp"]["suggestion"] == "light" and not ents["light.ikea_reading_lamp"]["needs_confirmation"]
    assert ents["light.ikea_reading_lamp"]["dimmable_possible"] is True
    assert ents["switch.basement_water_heater"]["suggestion"] == "switch"
    assert ents["switch.basement_water_heater"]["needs_confirmation"] is True
    assert ents[MB]["used_by"] == "Compass: Master Bathroom Light"
    assert ents[f"switch.{GD}_water_pump"]["used_by"] == "Compass: Water Pump"
    assert not any(e["entity_id"].startswith(("sensor.", "select.", "update.")) for e in r.json()["entities"])
    # A switch is never made a light without confirmation.
    r = await admin.post("/api/compass/lighting/lights", json={"entity_id": "switch.basement_water_heater", "name": "Heater"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "confirm_required"


async def test_add_edit_remove_without_restart(admin, app, sonoff):
    await setup(admin, app)
    r = await admin.post("/api/compass/lighting/lights", json={
        "entity_id": "light.ikea_reading_lamp", "name": "Reading Lamp", "room": "Bedroom", "dimmable": True,
        "manufacturer": "IKEA", "integration": "Zigbee", "floorplan": {"x": 80, "y": 30}})
    assert r.status_code == 201, r.text
    key = r.json()["key"]
    assert key == "reading_lamp"
    d = by_key((await admin.get("/api/compass/current")).json())[key]
    assert d["kind"] == "dimmable_light" and d["can_control"] and d["source"] == "ha"
    compass._last_command.clear()
    r = await admin.post(f"/api/compass/devices/{key}/command", json={"action": "on", "brightness_pct": 30})
    assert r.status_code == 200 and sonoff.calls[-1] == ("light", "turn_on", {"entity_id": "light.ikea_reading_lamp", "brightness_pct": 30})
    # The same entity cannot be added twice.
    r = await admin.post("/api/compass/lighting/lights", json={"entity_id": "light.ikea_reading_lamp", "name": "Again"})
    assert r.status_code == 409
    # Dimming needs a light.* entity.
    r = await admin.post("/api/compass/lighting/lights", json={"entity_id": "switch.basement_water_heater", "name": "X",
                                                               "dimmable": True, "confirm_switch_is_light": True})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "not_dimmable"
    # Put it in a scene with a brightness, then make it on/off: the brightness is dropped, the entry kept.
    s = (await admin.get("/api/modules/compass/settings")).json()["values"]
    s["scenes"] = [{"key": "night", "name": "Night", "actions": [{"device": key, "on": True, "brightness_pct": 20},
                                                                  {"device": "master_bathroom_light", "on": True}]}]
    assert (await admin.put("/api/modules/compass/settings", json=s)).status_code == 200
    r = await admin.patch(f"/api/compass/lighting/lights/{key}", json={"dimmable": False, "name": "Lamp", "show_floorplan": False})
    assert r.status_code == 200, r.text
    s = (await admin.get("/api/modules/compass/settings")).json()["values"]
    assert s["scenes"][0]["actions"][0] == {"device": key, "on": True, "brightness_pct": None,
                                                  "hs_color": None, "color_temp_kelvin": None}
    d = by_key((await admin.get("/api/compass/current")).json())[key]
    assert d["kind"] == "switched_light" and d["name"] == "Lamp" and d["show_floorplan"] is False
    # Registry lists Compass and other lights together.
    reg = (await admin.get("/api/compass/lighting/registry")).json()
    keys = {x["key"]: x for x in reg["lights"]}
    assert {"bedroom", "porch_light", "master_bathroom_light", key} <= set(keys)
    assert keys["bedroom"]["source"] == "compass" and keys["master_bathroom_light"]["domain"] == "switch"
    # Remove: gone from the lights and from the scene.
    r = await admin.delete(f"/api/compass/lighting/lights/{key}")
    assert r.status_code == 200
    s = (await admin.get("/api/modules/compass/settings")).json()["values"]
    assert [a["device"] for a in s["scenes"][0]["actions"]] == ["master_bathroom_light"]
    assert key not in by_key((await admin.get("/api/compass/current")).json())


async def test_registry_is_admin_only(admin, app, sonoff, make_client):
    r = await admin.post("/api/users", json={"username": "lrkid", "display_name": "Kid", "password": "family-pass-1", "role": "member"})
    assert r.status_code == 201
    kid = await make_client("lrkid", "family-pass-1")
    for method, url in (("get", "/api/compass/lighting/registry"), ("get", "/api/compass/lighting/discover"),
                        ("delete", "/api/compass/lighting/lights/master_bathroom_light")):
        assert (await getattr(kid, method)(url)).status_code == 403
    r = await kid.post("/api/compass/lighting/lights", json={"entity_id": "light.ikea_reading_lamp", "name": "x"})
    assert r.status_code == 403


async def test_settings_reject_duplicate_light_entities(admin):
    s = (await admin.get("/api/modules/compass/settings")).json()["values"]
    s["devices"].append({**next(d for d in s["devices"] if d["key"] == "porch_light"), "key": "porch_2"})
    r = await admin.put("/api/modules/compass/settings", json=s)
    assert r.status_code == 422


def test_switched_light_accepts_light_and_switch_entities():
    for eid in ("switch.x_light", "light.x"):
        compass.DeviceConfig(key="x", kind="switched_light", entity_id=eid, name="X")
    with pytest.raises(ValueError):
        compass.DeviceConfig(key="x", kind="dimmable_light", entity_id="switch.x", name="X")
    with pytest.raises(ValueError):
        compass.DeviceConfig(key="x", kind="switched_light", entity_id="sensor.x", name="X")
