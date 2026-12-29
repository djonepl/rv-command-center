from sqlalchemy import select

from rvcc.core.models import AuditEvent, ModuleState
from rvcc.db import db


async def _modules(c):
    return {m["id"]: m for m in (await c.get("/api/modules")).json()}


async def test_builtin_apps_registered_and_enabled(admin):
    mods = await _modules(admin)
    assert mods["checklist"]["enabled"] and mods["checklist"]["is_app"]
    assert mods["control_center"]["enabled"] and mods["control_center"]["is_app"]
    assert mods["checklist"]["nav"][0]["path"] == "/checklist"


async def test_disabled_module_api_rejected_and_reenabled(admin):
    assert (await admin.get("/api/checklist/status")).status_code == 200
    r = await admin.post("/api/modules/checklist/disable")
    assert r.status_code == 200 and r.json()["changed"] == ["checklist"]
    r = await admin.get("/api/checklist/status")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "module_disabled"
    # The other app is unaffected.
    assert (await admin.get("/api/control-center/status")).status_code == 200
    assert (await admin.post("/api/modules/checklist/enable")).status_code == 200
    assert (await admin.get("/api/checklist/status")).status_code == 200


async def test_disable_preserves_settings(admin):
    r = await admin.put("/api/modules/test_base/settings", json={"refresh_seconds": 99, "label": "Kept"})
    assert r.status_code == 200, r.text
    await admin.post("/api/modules/test_base/disable", params={"cascade": True})
    await admin.post("/api/modules/test_base/enable")
    values = (await admin.get("/api/modules/test_base/settings")).json()["values"]
    assert values["refresh_seconds"] == 99 and values["label"] == "Kept"


async def test_dependency_checks(admin):
    r = await admin.post("/api/modules/test_base/disable")
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "required_by_enabled_modules"
    assert r.json()["detail"]["dependents"] == ["test_addon"]
    r = await admin.post("/api/modules/test_base/disable", params={"cascade": True})
    assert r.status_code == 200 and r.json()["changed"] == ["test_addon", "test_base"]
    r = await admin.post("/api/modules/test_addon/enable")
    assert r.status_code == 409 and r.json()["detail"]["missing"] == ["test_base"]
    assert (await admin.post("/api/modules/test_base/enable")).status_code == 200
    assert (await admin.post("/api/modules/test_addon/enable")).status_code == 200


async def test_settings_validation_and_secret_redaction(admin):
    bad = await admin.put("/api/modules/test_base/settings", json={"refresh_seconds": "soon"})
    assert bad.status_code == 422
    ok = await admin.put("/api/modules/test_base/settings", json={"api_key": "s3cret"})
    assert ok.status_code == 200
    body = (await admin.get("/api/modules/test_base/settings")).json()
    assert body["values"]["api_key"] == "********"
    assert "s3cret" not in str(body)
    # Sending the mask back keeps the stored secret.
    await admin.put("/api/modules/test_base/settings", json={"api_key": "********", "label": "x"})
    test = (await admin.post("/api/modules/test_base/test")).json()
    assert test["ok"] is True
    async with db.session() as s:
        details = [a.detail for a in (await s.execute(select(AuditEvent))).scalars()]
    assert "s3cret" not in str(details)


async def test_only_admin_changes_modules(admin, make_client):
    await admin.post("/api/users", json={"username": "adult1", "display_name": "A", "role": "adult", "password": "adult-pass-1"})
    adult = await make_client("adult1", "adult-pass-1")
    assert (await adult.get("/api/modules")).status_code == 200
    assert (await adult.post("/api/modules/checklist/disable")).status_code == 403
    assert (await adult.get("/api/modules/test_base/settings")).status_code == 403


async def test_state_survives_restart(admin):
    """A new app instance (as after a container restart) loads enabled state from the database."""
    from rvcc.main import create_app
    from tests.conftest import all_manifests

    await admin.post("/api/modules/control_center/disable?cascade=true")
    fresh = create_app(all_manifests(), run_background=False)
    async with fresh.router.lifespan_context(fresh):
        assert not fresh.state.registry.is_enabled("control_center")
        assert fresh.state.registry.is_enabled("checklist")


async def test_module_changes_are_audited(admin):
    await admin.post("/api/modules/control_center/disable?cascade=true")
    audit = (await admin.get("/api/audit")).json()
    assert any(a["action"] == "module.disabled" and a["target"] == "control_center" for a in audit)


async def test_settings_saved_by_an_older_version_get_the_new_defaults(admin):
    """0.38.0 showed a blank page, because settings added since the last save were missing from the answer."""
    async with db.session() as s:
        row = await s.get(ModuleState, "atlas")
        row.settings = {"intensity": 40}
        await s.commit()
    values = (await admin.get("/api/modules/atlas/settings")).json()["values"]
    assert values["intensity"] == 40
    assert values["chat_playback"] == "device" and values["chat_history_days"] == 0
