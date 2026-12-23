"""Compass Connect Phase 3: dump/refill detection and logging, tank usage, raw diagnostics, slide/awning
status and the read-only checklist panel. Against a mocked Home Assistant."""

from datetime import timedelta

from sqlalchemy import text

from rvcc.db import db
from rvcc.modules import compass
from rvcc.modules.compass import events as ev
from rvcc.modules.compass import history as hist
from rvcc.modules.compass.models import CompassEvent, CompassSample
from rvcc.modules.homeassistant import cache as ha_cache

from .test_compass import GD, argus, make_user, setup, st  # noqa: F401  (argus is a fixture)

H = timedelta(hours=1)
SETTLE = timedelta(minutes=20)


def pts(start, *values, step=H):
    return [(start + i * step, v) for i, v in enumerate(values)]


# ---- detection rules ----------------------------------------------------------------------------
def test_grey_dump_is_a_settled_drop_to_empty():
    t0 = ha_cache.now() - timedelta(days=2)
    found = ev.infer(pts(t0, 0, 33, 66, 0), "grey", SETTLE, ha_cache.now())
    assert [(f.kind, f.from_pct, f.to_pct, f.at) for f in found] == [("dump", 66, 0, t0 + 3 * H)]


def test_brief_bounce_and_gaps_are_not_dumps():
    t0 = ha_cache.now() - timedelta(days=2)
    bounce = [(t0, 66.0), (t0 + H, 0.0), (t0 + H + timedelta(minutes=5), 66.0)]
    assert ev.infer(bounce, "black", SETTLE, ha_cache.now()) == []
    # An unavailable gap is never read as empty.
    assert ev.infer(pts(t0, 66, None, 66), "black", SETTLE, ha_cache.now()) == []
    # The newest level has not held long enough yet.
    now = ha_cache.now()
    assert ev.infer([(now - 2 * H, 66.0), (now - timedelta(minutes=5), 0.0)], "grey", SETTLE, now) == []


def test_two_step_drop_counts_after_ten_minutes():
    now = ha_cache.now()
    m = timedelta(minutes=1)
    # Luke's case, 2026-12-22: 66 for hours, a minute at 33 while draining, then empty.
    drain = [(now - 3 * H, 66.0), (now - 13 * m, 33.0), (now - 12 * m, 0.0)]
    assert [(f.from_pct, f.at) for f in ev.infer(drain, "grey", SETTLE, now)] == [(66, now - 12 * m)]
    assert ev.infer(drain, "grey", SETTLE, now - 4 * m) == []
    # Filling again before 20 minutes no longer hides the dump.
    assert len(ev.infer([(now - 5 * H, 66.0), (now - H, 0.0), (now - 48 * m, 33.0)], "grey", SETTLE, now)) == 1
    # Straight back to where it was is a bounce, even after 12 minutes.
    assert ev.infer([(now - 5 * H, 66.0), (now - H, 0.0), (now - 48 * m, 66.0)], "grey", SETTLE, now) == []
    # One step can be sensor bounce, so it still needs the full time.
    assert ev.infer([(now - 3 * H, 33.0), (now - 12 * m, 0.0)], "grey", SETTLE, now) == []


def test_pending_until_recorded():
    now = ha_cache.now()
    m = timedelta(minutes=1)
    points = [(now - 3 * H, 33.0), (now - 8 * m, 0.0)]
    p = ev.pending(points, "grey", SETTLE, [])
    assert p == {"kind": "dump", "at": now - 8 * m, "from_pct": 33, "to_pct": 0, "confirm_at": now + 12 * m}
    assert ev.pending(points, "grey", SETTLE, [("dump", now)]) is None  # logged by hand already
    assert ev.pending(points + [(now, None)], "grey", SETTLE, []) is None
    assert ev.pending(points[:1], "grey", SETTLE, []) is None


def test_fresh_refill_needs_a_rise_to_two_thirds_or_full():
    t0 = ha_cache.now() - timedelta(days=2)
    found = ev.infer(pts(t0, 33, 0, 100, 66, 33, 66), "fresh", SETTLE, ha_cache.now())
    assert [(f.kind, f.to_pct) for f in found] == [("refill", 100), ("refill", 66)]
    assert ev.infer(pts(t0, 0, 33), "fresh", SETTLE, ha_cache.now()) == []  # a third is not a refill
    assert ev.infer(pts(t0, 100, 0), "fresh", SETTLE, ha_cache.now()) == []  # fresh never "dumps"


def test_usage_figures():
    now = ha_cache.now()
    days = [now - timedelta(days=d) for d in (12, 8, 4)]
    events = [{"kind": "dump", "at": at, "dismissed": False} for at in days]
    events.append({"kind": "dump", "at": now - timedelta(days=1), "dismissed": True})
    points = [(days[-1], 0.0), (days[-1] + timedelta(days=1), 33.0), (days[-1] + timedelta(days=3), 66.0)]
    u = ev.usage(points, events, "black", now)
    assert u["kind"] == "dump" and u["days_since"] == 4.0 and u["average_days_between"] == 4.0
    assert [(s["level"], s["days_after"]) for s in u["steps_since_event"]] == [(33.0, 1.0), (66.0, 3.0)]
    assert ev.usage([], [], "fresh", now)["last_event"] is None


# ---- API -----------------------------------------------------------------------------------------
async def seed(device, *values, step=H, start=None):
    start = start or ha_cache.now() - timedelta(days=3)
    async with db.session() as s:
        await s.execute(text("DELETE FROM compass_samples WHERE device_key = :k"), {"k": device})
        s.add_all([CompassSample(device_key=device, at=start + i * step, value=v, source="live")
                   for i, v in enumerate(values)])
        await s.commit()
    hist._last.clear()
    hist._loaded.clear()


async def detect(app):
    async with db.session() as s:
        return await compass.detect_events(s, compass.settings_from(app.state.registry), ha_cache.now())


async def test_inferred_dump_listed_dismissed_and_not_re_added(admin, app, argus):
    await setup(admin, app)
    await seed("grey_1", 33, 66, 0)
    assert await detect(app) == 1
    assert await detect(app) == 0
    evs = (await admin.get("/api/compass/events")).json()["events"]
    assert len(evs) == 1 and evs[0]["inferred"] and evs[0]["kind"] == "dump" and evs[0]["device_name"] == "Grey Tank 1"
    r = await admin.patch(f"/api/compass/events/{evs[0]['id']}", json={"dismissed": True})
    assert r.status_code == 200 and r.json()["dismissed"]
    assert await detect(app) == 0  # a dismissed guess stays dismissed
    assert (await admin.get("/api/compass/events")).json()["events"] == []
    assert len((await admin.get("/api/compass/events?include_dismissed=true")).json()["events"]) == 1
    r = await admin.delete(f"/api/compass/events/{evs[0]['id']}")
    assert r.status_code == 409  # inferred events are dismissed, not deleted


async def test_fresh_dump_is_pending_then_recorded_once(admin, app, argus):
    await setup(admin, app)
    m = timedelta(minutes=1)
    now = ha_cache.now()
    await seed("grey_2", 33, 0, step=3 * H, start=now - 3 * H - 8 * m)
    assert await detect(app) == 0
    u = (await admin.get("/api/compass/usage")).json()["tanks"]
    assert u["grey_2"]["pending"]["kind"] == "dump" and u["grey_2"]["pending"]["from_pct"] == 33
    await seed("grey_2", 66, 0, step=3 * H, start=now - 3 * H - 12 * m)
    assert await detect(app) == 1
    u = (await admin.get("/api/compass/usage")).json()["tanks"]
    assert u["grey_2"]["pending"] is None and u["grey_2"]["last_event"]["from_pct"] == 66


async def test_hand_logged_dump_is_not_inferred_again(admin, app, argus):
    await setup(admin, app)
    await seed("grey_2", 66, 0, step=2 * H, start=ha_cache.now() - 150 * timedelta(minutes=1))
    at = (ha_cache.now() - timedelta(minutes=10)).isoformat()
    assert (await admin.post("/api/compass/events", json={"device": "grey_2", "kind": "dump", "at": at})).status_code == 201
    assert await detect(app) == 0


async def test_detection_can_be_turned_off(admin, app, argus):
    await setup(admin, app)
    await admin.put("/api/modules/compass/settings", json={"detect_events": False})
    await seed("grey_1", 66, 0)
    from rvcc.core.contract import JobContext
    await compass.sample_job(JobContext("compass", {}, registry=app.state.registry))
    async with db.session() as s:
        assert (await s.execute(text("SELECT count(*) FROM compass_events"))).scalar() == 0


async def test_manual_log_rules_and_usage(admin, app, argus, make_client):
    await setup(admin, app)
    r = await admin.post("/api/compass/events", json={"device": "fresh", "kind": "dump"})
    assert r.status_code == 422  # fresh water takes refills
    r = await admin.post("/api/compass/events", json={"device": "slide_1", "kind": "dump"})
    assert r.status_code == 404
    at = (ha_cache.now() - timedelta(days=2)).isoformat()
    r = await admin.post("/api/compass/events", json={"device": "black_1", "kind": "dump", "at": at, "note": "Dump station"})
    assert r.status_code == 201, r.text
    assert r.json()["source"] == "manual" and not r.json()["inferred"]
    u = (await admin.get("/api/compass/usage")).json()["tanks"]
    assert u["black_1"]["last_event"]["note"] == "Dump station" and u["black_1"]["days_since"] == 2.0
    assert u["fresh"]["kind"] == "refill" and u["fresh"]["last_event"] is None

    viewer = await make_user(admin, make_client, "kiddo", "viewer")
    assert (await viewer.post("/api/compass/events", json={"device": "black_1", "kind": "dump"})).status_code == 403
    member = await make_user(admin, make_client, "teen", "member")
    mine = (await member.post("/api/compass/events", json={"device": "grey_2", "kind": "dump"})).json()
    assert (await member.delete(f"/api/compass/events/{r.json()['id']}")).status_code == 403  # not theirs
    assert (await member.delete(f"/api/compass/events/{mine['id']}")).status_code == 200
    assert (await admin.delete(f"/api/compass/events/{r.json()['id']}")).status_code == 200


async def test_future_manual_time_rejected(admin, app, argus):
    await setup(admin, app)
    at = (ha_cache.now() + timedelta(days=1)).isoformat()
    r = await admin.post("/api/compass/events", json={"device": "grey_1", "kind": "dump", "at": at})
    assert r.status_code == 422


async def test_diagnostics_are_raw_admin_only_and_list_discovered(admin, app, argus, make_client):
    argus.states.append(st(f"sensor.{GD}_mystery_thing", "42"))
    await setup(admin, app)
    member = await make_user(admin, make_client, "teen", "member")
    assert (await member.get("/api/compass/diagnostics")).status_code == 403
    d = (await admin.get("/api/compass/diagnostics")).json()
    ents = {e["entity_id"]: e for e in d["entities"]}
    pump = ents[f"switch.{GD}_water_pump"]
    assert pump["status"] == "configured" and pump["attributes"]["dtc_name"] == "CONFIGURATION_FAILURE"
    assert pump["raw_diagnostics"]["verified"] is False
    assert ents[f"sensor.{GD}_mystery_thing"]["status"] == "discovered"
    assert ents[f"binary_sensor.{GD}_data_healthy"]["gateway_role"] == "data_healthy"
    assert "sensor.basement_pro_check_5b05_tank_level" not in ents
    assert d["health"]["status"] == "healthy"


async def test_slides_are_movement_status_and_checklist_panel_is_read_only(admin, app, argus):
    await setup(admin, app)
    c = (await admin.get("/api/compass/checklist-status")).json()
    items = {i["key"]: i for i in c["items"]}
    assert items["slide_1"]["text"] == "Stopped" and items["slide_1"]["note"] == "Movement status, not position"
    assert items["grey_1"]["text"] and items["water_pump"]["text"] == "Off"
    assert c["in_motion_lockout"] is False and "Kitchen Ceiling" in c["lights_on"]
    assert "Nothing here ticks" in c["note"]
    # No control route exists for motion equipment.
    r = await admin.post("/api/compass/devices/slide_1/command", json={"action": "on"})
    assert r.status_code in (403, 409, 422)


async def test_events_table_exists():
    async with db.session() as s:
        s.add(CompassEvent(device_key="x", kind="dump", at=ha_cache.now(), source="manual", note="", dismissed=False,
                           created_at=ha_cache.now()))
        await s.commit()
