import asyncio

import pytest

API = "/api/checklist"


def content(*stages):
    return {"stages": list(stages)}


def stage(id, *tasks, groups=()):
    return {"id": id, "name": id.title(), "groups": list(groups), "tasks": list(tasks)}


def task(id, *, deps=(), required=True, safety=False, group=None):
    return {"id": id, "title": id.replace("-", " ").title(), "depends_on": list(deps), "required": required,
            "safety_critical": safety, "group": group}


SIMPLE = content(
    stage("prep", task("pack"), task("snacks", required=False)),
    stage("hitch", task("hitch", deps=["pack"], safety=True), task("walkaround", deps=["hitch"])),
)


@pytest.fixture
async def family(admin, make_client):
    for username, role in (("parent", "adult"), ("kid", "member"), ("grandma", "viewer")):
        r = await admin.post("/api/users", json={"username": username, "display_name": username.title(),
                                                 "role": role, "password": "family-pass-1"})
        assert r.status_code == 201
    return {
        "admin": admin,
        "parent": await make_client("parent", "family-pass-1"),
        "kid": await make_client("kid", "family-pass-1"),
        "viewer": await make_client("grandma", "family-pass-1"),
    }


async def make_template(c, body=SIMPLE, publish=True):
    r = await c.post(f"{API}/templates", json={"name": "Test", "kind": "custom", "content": body})
    assert r.status_code == 201, r.text
    t = r.json()
    if publish:
        r = await c.post(f"{API}/templates/{t['id']}/publish", json={"notes": "v1"})
        assert r.status_code == 200, r.text
    return t


async def start(c, template_id):
    r = await c.post(f"{API}/cycles", json={"template_id": template_id})
    assert r.status_code == 201, r.text
    return r.json()


def find(cycle, def_id):
    for s in cycle["stages"]:
        for t in s["tasks"]:
            if t["task_def_id"] == def_id:
                return t
    raise KeyError(def_id)


async def set_state(c, t, state, note=None):
    return await c.post(f"{API}/tasks/{t['id']}/state", json={"state": state, "version": t["version"], "note": note})


async def active(c):
    return (await c.get(f"{API}/cycles/active")).json()


# ---- templates ------------------------------------------------------------------
async def test_template_validation_blocks_publish(family):
    bad = content(stage("a", task("x", deps=["y"]), task("y", deps=["x"])), stage("b"))
    t = await make_template(family["parent"], bad, publish=False)
    assert any("Circular" in i["message"] for i in t["issues"])
    assert any("no tasks" in i["message"] for i in t["issues"])
    r = await family["parent"].post(f"{API}/templates/{t['id']}/publish", json={})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "template_invalid"


async def test_dependency_on_later_stage_rejected(family):
    bad = content(stage("a", task("x", deps=["y"])), stage("b", task("y")))
    t = await make_template(family["parent"], bad, publish=False)
    assert any("later stage" in i["message"] for i in t["issues"])


async def test_safety_task_cannot_be_sensor_completed_in_template(family):
    bad = content(stage("a", {**task("x", safety=True), "completion_policy": "sensor_may_complete"}))
    t = await make_template(family["parent"], bad, publish=False)
    assert t["issues"]


async def test_members_cannot_edit_templates(family):
    r = await family["kid"].post(f"{API}/templates", json={"name": "x", "content": SIMPLE})
    assert r.status_code == 403


async def test_draft_save_conflict(family):
    t = await make_template(family["parent"], publish=False)
    body = {"name": "A", "kind": "custom", "description": "", "content": SIMPLE, "draft_version": t["draft_version"]}
    assert (await family["parent"].put(f"{API}/templates/{t['id']}", json=body)).status_code == 200
    stale = await family["admin"].put(f"{API}/templates/{t['id']}", json={**body, "name": "B"})
    assert stale.status_code == 409


async def test_editing_template_does_not_change_running_cycle(family):
    c = family["parent"]
    t = await make_template(c)
    cycle = await start(c, t["id"])
    tmpl = (await c.get(f"{API}/templates/{t['id']}")).json()
    edited = content(stage("prep", task("totally-new")))
    r = await c.put(f"{API}/templates/{t['id']}", json={"name": "Edited", "kind": "custom", "description": "",
                                                       "content": edited, "draft_version": tmpl["draft_version"]})
    assert r.status_code == 200
    assert (await c.post(f"{API}/templates/{t['id']}/publish", json={})).json()["version"] == 2
    now = await active(c)
    assert now["template_version"] == 1
    assert [s["stage_def_id"] for s in now["stages"]] == ["prep", "hitch"]
    assert now["id"] == cycle["id"]


async def test_demo_templates_are_published_and_valid(family):
    r = await family["parent"].post(f"{API}/templates/demo")
    assert r.status_code == 201
    names = [t["name"] for t in r.json()]
    assert len(names) == 4 and all("(example)" in n for n in names)
    assert all(t["latest_version"] == 1 for t in r.json())
    assert sum(t["is_default"] for t in r.json()) == 1


# ---- cycle rules ------------------------------------------------------------------
async def test_full_cycle_flow_and_archive(family):
    c, kid, parent = family["admin"], family["kid"], family["parent"]
    t = await make_template(parent)
    assert (await c.get(f"{API}/status")).json()["mode"] == "camped"
    cycle = await start(parent, t["id"])
    assert (await c.get(f"{API}/status")).json()["mode"] == "in_cycle"
    assert (await c.post(f"{API}/cycles", json={"template_id": t["id"]})).status_code == 409

    assert (await set_state(kid, find(cycle, "pack"), "complete")).status_code == 200
    stage0 = cycle["stages"][0]
    r = await kid.post(f"{API}/cycles/{cycle['id']}/stages/{stage0['id']}/complete")
    assert r.status_code == 200, r.text  # optional 'snacks' may stay open
    cycle = r.json()
    assert cycle["current_stage"] == 1

    # Safety-critical: kid cannot confirm, parent can.
    r = await set_state(kid, find(cycle, "hitch"), "complete")
    assert r.status_code == 403
    assert (await set_state(parent, find(cycle, "hitch"), "complete")).status_code == 200
    cycle = await active(parent)
    assert (await set_state(kid, find(cycle, "walkaround"), "complete")).status_code == 200

    # Kid cannot finish; parent completes the last stage then finishes explicitly.
    stage1 = cycle["stages"][1]
    assert (await parent.post(f"{API}/cycles/{cycle['id']}/stages/{stage1['id']}/complete")).status_code == 200
    assert (await kid.post(f"{API}/cycles/{cycle['id']}/finish", json={})).status_code == 403
    r = await parent.post(f"{API}/cycles/{cycle['id']}/finish", json={"notes": "Smooth"})
    assert r.status_code == 200 and r.json()["status"] == "completed"

    assert (await c.get(f"{API}/status")).json()["mode"] == "camped"
    history = (await c.get(f"{API}/cycles")).json()
    assert [h["id"] for h in history] == [cycle["id"]]
    assert history[0]["tasks_done"] == 3
    # A new cycle starts fresh and the archived one is untouched.
    new = await start(parent, t["id"])
    assert all(task["state"] == "pending" for s in new["stages"] for task in s["tasks"])
    old = (await c.get(f"{API}/cycles/{cycle['id']}")).json()
    assert find(old, "hitch")["state"] == "complete"
    events = (await c.get(f"{API}/cycles/{cycle['id']}/events")).json()
    kinds = [e["kind"] for e in events]
    assert kinds[0] == "cycle.started" and kinds[-1] == "cycle.completed"
    csv = await c.get(f"{API}/cycles/{cycle['id']}/export?format=csv")
    assert csv.status_code == 200 and "Hitch" in csv.text


async def test_dependencies_enforced(family):
    parent = family["parent"]
    body = content(stage("s", task("a"), task("b", deps=["a"])))
    t = await make_template(parent, body)
    cycle = await start(parent, t["id"])
    r = await set_state(parent, find(cycle, "b"), "complete")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "dependencies_unmet"


async def test_stage_cannot_complete_with_required_open(family):
    parent = family["parent"]
    cycle = await start(parent, (await make_template(parent))["id"])
    r = await parent.post(f"{API}/cycles/{cycle['id']}/stages/{cycle['stages'][0]['id']}/complete")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "stage_incomplete"
    r = await parent.post(f"{API}/cycles/{cycle['id']}/stages/{cycle['stages'][1]['id']}/complete")
    assert r.json()["detail"]["code"] == "not_current_stage"


async def test_skip_only_optional_with_reason(family):
    parent = family["parent"]
    cycle = await start(parent, (await make_template(parent))["id"])
    assert (await set_state(parent, find(cycle, "pack"), "skipped", "no")).json()["detail"]["code"] == "task_required"
    assert (await set_state(parent, find(cycle, "snacks"), "skipped")).status_code == 422
    assert (await set_state(parent, find(cycle, "snacks"), "skipped", "Not needed")).status_code == 200


async def test_reopening_prerequisite_invalidates_dependents(family):
    parent = family["parent"]
    body = content(stage("s", task("a"), task("b", deps=["a"]), task("c", deps=["b"])))
    cycle = await start(parent, (await make_template(parent, body))["id"])
    for d in ("a", "b", "c"):
        cycle = await active(parent)
        assert (await set_state(parent, find(cycle, d), "complete")).status_code == 200
    cycle = await active(parent)
    assert (await set_state(parent, find(cycle, "a"), "pending")).status_code == 200
    cycle = await active(parent)
    assert find(cycle, "b")["state"] == "pending" and find(cycle, "c")["state"] == "pending"
    events = (await parent.get(f"{API}/cycles/{cycle['id']}/events")).json()
    assert sum(e["kind"] == "task.invalidated" for e in events) == 2


async def test_viewer_is_read_only(family):
    parent, viewer = family["parent"], family["viewer"]
    cycle = await start(parent, (await make_template(parent))["id"])
    assert (await viewer.get(f"{API}/cycles/active")).status_code == 200
    assert (await set_state(viewer, find(cycle, "pack"), "complete")).status_code == 403


async def test_cancel_requires_admin_and_reason(family):
    parent, admin = family["parent"], family["admin"]
    cycle = await start(parent, (await make_template(parent))["id"])
    assert (await parent.post(f"{API}/cycles/{cycle['id']}/cancel", json={"reason": "Trip off"})).status_code == 403
    assert (await admin.post(f"{API}/cycles/{cycle['id']}/cancel", json={"reason": ""})).status_code == 422
    r = await admin.post(f"{API}/cycles/{cycle['id']}/cancel", json={"reason": "Trip postponed"})
    assert r.json()["status"] == "cancelled"
    assert (await set_state(parent, find(cycle, "pack"), "complete")).json()["detail"]["code"] == "cycle_not_active"


async def test_blocked_needs_reason(family):
    parent = family["parent"]
    cycle = await start(parent, (await make_template(parent))["id"])
    assert (await set_state(parent, find(cycle, "pack"), "blocked")).status_code == 422
    r = await set_state(parent, find(cycle, "pack"), "blocked", "Waiting for laundry")
    assert r.status_code == 200 and r.json()["note"] == "Waiting for laundry"


# ---- concurrency ------------------------------------------------------------------
async def test_simultaneous_edits_one_wins(family):
    parent, kid = family["parent"], family["kid"]
    cycle = await start(parent, (await make_template(parent))["id"])
    t = find(cycle, "pack")
    results = await asyncio.gather(set_state(parent, t, "complete"), set_state(kid, t, "in_progress"))
    codes = sorted(r.status_code for r in results)
    assert codes == [200, 409]
    loser = next(r for r in results if r.status_code == 409)
    assert loser.json()["detail"]["code"] == "version_conflict"
    assert loser.json()["detail"]["current"]["version"] == 2


async def test_simultaneous_starts_one_cycle(family):
    parent, admin = family["parent"], family["admin"]
    t = await make_template(parent)
    results = await asyncio.gather(*[c.post(f"{API}/cycles", json={"template_id": t["id"]}) for c in (parent, admin)])
    assert sorted(r.status_code for r in results) == [201, 409]


async def test_cycle_survives_restart(family, app):
    from rvcc.main import create_app
    from tests.conftest import all_manifests
    import httpx

    parent = family["parent"]
    cycle = await start(parent, (await make_template(parent))["id"])
    await set_state(parent, find(cycle, "pack"), "complete")
    fresh = create_app(all_manifests(), run_background=False)
    async with fresh.router.lifespan_context(fresh):
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=fresh), base_url="http://test", cookies=parent.cookies)
        again = (await c.get(f"{API}/cycles/active")).json()
        await c.aclose()
    assert find(again, "pack")["state"] == "complete"


async def test_disabling_checklist_keeps_data(family):
    admin, parent = family["admin"], family["parent"]
    cycle = await start(parent, (await make_template(parent))["id"])
    await set_state(parent, find(cycle, "pack"), "complete")
    assert (await admin.post("/api/modules/checklist/disable")).status_code == 200
    assert (await parent.get(f"{API}/cycles/active")).status_code == 403
    assert (await admin.post("/api/modules/checklist/enable")).status_code == 200
    assert find(await active(parent), "pack")["state"] == "complete"


async def test_events_emitted_for_live_sync(family):
    from rvcc.core.events import Dispatcher
    from rvcc.db import db

    parent = family["parent"]
    cycle = await start(parent, (await make_template(parent))["id"])
    await set_state(parent, find(cycle, "pack"), "complete")
    seen = []
    d = Dispatcher()
    d._session_factory = db.sessionmaker

    async def capture(evt):
        seen.append(evt.type)

    d.broadcast = capture
    await d.drain()
    assert "checklist.task.updated" in seen and "checklist.task.completed" in seen
    assert "checklist.cycle.started" in seen
