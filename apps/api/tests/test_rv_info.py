"""RV info: editable specs, readable by everybody."""


async def test_specs_start_with_values_and_can_be_edited(admin, make_client):
    info = (await admin.get("/api/rv-info")).json()
    assert info["height_in"] and info["length_in"] and info["show_on_dashboard"] is True
    assert info["height_measured"] is False

    r = await admin.put("/api/modules/rv_info/settings", json={"height_in": 163.5, "height_measured": True, "sleeps": None})
    assert r.status_code == 200, r.text
    await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "kid-pass-12", "role": "viewer"})
    kid = await make_client("kid", "kid-pass-12")
    after = (await kid.get("/api/rv-info")).json()
    assert (after["height_in"], after["height_measured"], after["sleeps"]) == (163.5, True, None)
    assert after["length_in"] == info["length_in"]  # untouched
    assert (await kid.put("/api/modules/rv_info/settings", json={"height_in": 100})).status_code == 403


async def test_impossible_sizes_are_refused(admin):
    for bad in (0, -5, 99_999):
        assert (await admin.put("/api/modules/rv_info/settings", json={"height_in": bad})).status_code == 422


async def test_specs_survive_turning_the_module_off(admin):
    await admin.put("/api/modules/rv_info/settings", json={"height_in": 165})
    await admin.post("/api/modules/rv_info/disable")
    assert (await admin.get("/api/rv-info")).status_code == 403
    await admin.post("/api/modules/rv_info/enable")
    assert (await admin.get("/api/rv-info")).json()["height_in"] == 165


async def test_tires_start_with_the_ones_on_the_rv_and_can_be_edited(admin):
    info = (await admin.get("/api/rv-info")).json()
    assert (info["tire_make"], info["tire_size"], info["tire_max_load_lb"], info["tire_count"]) == ("Cooper", "215/75R17.5", 4805, 4)
    assert (info["tire_psi"], info["tire_psi_verified"]) == (123, False)  # still to be verified

    r = await admin.put("/api/modules/rv_info/settings", json={"tire_psi": 115, "tire_psi_verified": True, "tire_wheel_in": None})
    assert r.status_code == 200, r.text
    after = (await admin.get("/api/rv-info")).json()
    assert (after["tire_psi"], after["tire_psi_verified"], after["tire_wheel_in"], after["tire_model"]) == (115, True, None, "Work Series RHT 2")
    for bad in ({"tire_psi": 0}, {"tire_count": 0}, {"tire_max_load_lb": -1}):
        assert (await admin.put("/api/modules/rv_info/settings", json=bad)).status_code == 422
