"""Maintenance: items fall due by time, distance or hours (whichever first), the service log resets them,
status changes are announced once, and overdue items show as alerts."""

from datetime import date, timedelta

from sqlalchemy import select

from rvcc.core.models import OutboxEvent
from rvcc.db import db
from rvcc.modules.maintenance import schedule
from rvcc.modules.maintenance.schedule import Done, Meters, Rule, add_interval, evaluate

T = date(2027, 3, 10)


# ---- pure rules ----------------------------------------------------------------------------
def test_month_intervals_clamp_to_the_end_of_the_month():
    assert add_interval(date(2027, 1, 31), 1, "months") == date(2027, 2, 28)
    assert add_interval(date(2028, 2, 29), 1, "years") == date(2029, 2, 28)
    assert add_interval(T, 2, "weeks") == T + timedelta(days=14)


def test_whichever_comes_first():
    rule = Rule(every_time=12, time_unit="months", every_distance=5000, remind_days=14, remind_distance=500)
    done = Done(on=T - timedelta(days=100), odometer=10_000)
    assert evaluate(rule, done, Meters(odometer=12_000), T).status == "ok"
    d = evaluate(rule, done, Meters(odometer=14_600), T)
    assert (d.status, d.reasons, d.distance_left) == ("due_soon", ["distance"], 400)
    d = evaluate(rule, done, Meters(odometer=15_200), T)
    assert (d.status, d.distance_left, d.estimated_on) == ("overdue", -200, T)
    d = evaluate(rule, Done(on=T - timedelta(days=400), odometer=14_000), Meters(odometer=14_100), T)
    assert d.status == "overdue" and d.reasons == ["time"] and d.days_left == -35


def test_distance_items_get_an_estimated_date_from_recent_use():
    rule = Rule(every_distance=3000)
    d = evaluate(rule, Done(odometer=1000), Meters(odometer=2000, distance_per_day=50), T)
    assert d.status == "ok" and d.estimated_on == T + timedelta(days=40) and d.due_on is None
    assert schedule.usage_rate([(T, 1000), (T + timedelta(days=20), 2000)]) == 50
    assert schedule.usage_rate([(T, 1000), (T + timedelta(days=3), 2000)]) is None  # too short to tell


def test_unknown_until_last_done_is_known_and_paused_items_never_fall_due():
    d = evaluate(Rule(every_time=6, every_distance=5000), Done(), Meters(odometer=100), T)
    assert d.status == "unknown" and len(d.missing) == 2
    assert evaluate(Rule(every_time=1, time_unit="days", active=False), Done(on=T - timedelta(days=9)), Meters(), T).status == "inactive"


# ---- API -----------------------------------------------------------------------------------
async def _vehicle(c, **k):
    body = {"name": "Tow car", "kind": "car", "distance_unit": "mi", **k}
    r = await c.post("/api/maintenance/vehicles", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _overview(c):
    r = await c.get("/api/maintenance/overview")
    assert r.status_code == 200, r.text
    return r.json()


async def _events(kind):
    async with db.session() as s:
        return [e.payload for e in (await s.execute(select(OutboxEvent).where(OutboxEvent.event_type == kind))).scalars()]


async def test_vehicle_items_service_log_and_reminders(admin):
    vid = await _vehicle(admin)
    assert (await admin.post(f"/api/maintenance/vehicles/{vid}/readings", json={"odometer": 60_000})).status_code == 204
    r = await admin.post(f"/api/maintenance/vehicles/{vid}/items", json={
        "name": "Oil change", "every_time": 6, "time_unit": "months", "every_distance": 5000,
        "baseline_on": (date.today() - timedelta(days=30)).isoformat(), "baseline_odometer": 55_300})
    assert r.status_code == 201, r.text
    item = r.json()["id"]

    o = await _overview(admin)
    it = o["vehicles"][0]["items"][0]
    assert it["due"]["status"] == "due_soon" and it["due"]["distance_left"] == 300
    assert it["due"]["detail"].startswith("Due in ") and "300 mi" in it["due"]["detail"]
    assert o["counts"]["due_soon"] == 1 and o["attention"][0]["message"].startswith("Oil change for Tow car: Due in")
    assert len(await _events("maintenance.due_soon")) == 1

    # Driving past it: overdue, announced once even if the odometer goes up again.
    await admin.post(f"/api/maintenance/vehicles/{vid}/readings", json={"odometer": 60_500})
    await admin.post(f"/api/maintenance/vehicles/{vid}/readings", json={"odometer": 60_600})
    o = await _overview(admin)
    assert o["vehicles"][0]["status"] == "overdue" and o["attention"][0]["detail"] == "Overdue by 300 mi"
    assert len(await _events("maintenance.overdue")) == 1
    r = await admin.get("/api/maintenance/reminders?level=overdue")
    assert [x["item"] for x in r.json()] == ["Oil change"]

    # Logging the service resets it, raises the odometer and announces that it is done.
    r = await admin.post(f"/api/maintenance/vehicles/{vid}/services", json={
        "performed_on": date.today().isoformat(), "item_ids": [item], "odometer": 60_650, "cost": "79.95",
        "performed_by": "Quick Lube"})
    assert r.status_code == 201, r.text
    o = await _overview(admin)
    v = o["vehicles"][0]
    assert v["odometer"] == 60_650 and v["items"][0]["due"]["status"] == "ok"
    assert v["items"][0]["last_done_odometer"] == 60_650 and o["attention"] == []
    assert (await _events("maintenance.ok"))[0]["item"] == "Oil change"
    log = (await admin.get(f"/api/maintenance/services?vehicle_id={vid}")).json()
    assert log[0]["title"] == "Oil change" and log[0]["cost"] == "79.95" and log[0]["items"][0]["name"] == "Oil change"

    # Deleting the entry puts the item back to what it was.
    assert (await admin.delete(f"/api/maintenance/services/{log[0]['id']}")).status_code == 204
    assert (await _overview(admin))["vehicles"][0]["items"][0]["due"]["status"] == "overdue"


async def test_rules_that_do_not_fit_the_vehicle_are_refused(admin):
    vid = await _vehicle(admin, name="Trailer", kind="trailer", distance_unit=None)
    r = await admin.post(f"/api/maintenance/vehicles/{vid}/items", json={"name": "Bearings", "every_distance": 12000})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "no_odometer"
    r = await admin.post(f"/api/maintenance/vehicles/{vid}/items", json={"name": "Nothing"})
    assert r.status_code == 422
    r = await admin.post(f"/api/maintenance/vehicles/{vid}/items", json={"name": "Bearings", "every_time": 1, "time_unit": "years"})
    assert r.status_code == 201
    trailer_item = r.json()["id"]
    car = await _vehicle(admin)
    await admin.post(f"/api/maintenance/vehicles/{car}/readings", json={"odometer": 1000})
    r = await admin.post(f"/api/maintenance/vehicles/{car}/readings", json={"odometer": 900})
    assert r.json()["detail"]["code"] == "odometer_backwards"
    r = await admin.post(f"/api/maintenance/vehicles/{car}/services", json={"performed_on": "2027-01-01", "item_ids": [trailer_item]})
    assert r.json()["detail"]["code"] == "wrong_items"


async def test_overdue_maintenance_shows_on_alerts(admin):
    vid = await _vehicle(admin)
    await admin.post(f"/api/maintenance/vehicles/{vid}/items", json={
        "name": "Inspection", "every_time": 1, "time_unit": "years", "baseline_on": (date.today() - timedelta(days=400)).isoformat()})
    assert (await admin.post("/api/alerts/evaluate")).status_code == 204
    alerts = (await admin.get("/api/alerts")).json()
    assert [(a["title"], a["severity"]) for a in alerts] == [("Maintenance: Inspection (Tow car)", "warning")]
    assert alerts[0]["detail"].startswith("Overdue by")
    r = await admin.put("/api/modules/maintenance/settings", json={"alert_level": "off"})
    assert r.status_code == 200, r.text
    await admin.post("/api/alerts/evaluate")
    assert (await admin.get("/api/alerts")).json() == []


async def test_demo_vehicles_and_viewer_cannot_edit(admin, make_client):
    r = await admin.post("/api/maintenance/demo")
    assert r.status_code == 201, r.text
    o = await _overview(admin)
    assert [v["name"] for v in o["vehicles"]] == ["Demo: Motorhome", "Demo: Tow car"] and all(v["demo"] for v in o["vehicles"])
    assert o["counts"]["items"] == 6 and o["counts"]["unknown"] == 0
    assert (await admin.post("/api/maintenance/demo")).status_code == 409
    await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "kid-pass-12", "role": "viewer"})
    kid = await make_client("kid", "kid-pass-12")
    assert (await kid.get("/api/maintenance/overview")).status_code == 200
    assert (await kid.post("/api/maintenance/vehicles", json={"name": "X"})).status_code == 403
    assert (await admin.delete("/api/maintenance/demo")).status_code == 204
    assert (await _overview(admin))["vehicles"] == []


async def test_general_reminders_not_tied_to_a_vehicle(admin):
    long_ago = (date.today() - timedelta(days=40)).isoformat()
    r = await admin.post("/api/maintenance/general/items", json={
        "name": "Water softener salt", "every_time": 4, "time_unit": "weeks", "baseline_on": long_ago})
    assert r.status_code == 201, r.text
    salt, list_id = r.json()["id"], r.json()["list_id"]
    r = await admin.post("/api/maintenance/general/items", json={"name": "Clean roof vent fans", "every_time": 3, "time_unit": "months"})
    assert r.json()["list_id"] == list_id  # one shared list
    r = await admin.post("/api/maintenance/general/items", json={
        "name": "Sanitize fresh tank", "every_time": 4, "time_unit": "weeks",
        "baseline_on": (date.today() - timedelta(days=18)).isoformat()})
    tank = r.json()["id"]
    r = await admin.post("/api/maintenance/general/items", json={"name": "Filter", "every_distance": 100})
    assert r.json()["detail"]["code"] == "no_odometer"

    o = await _overview(admin)
    assert o["vehicles"] == [] and o["general"]["id"] == list_id
    assert [i["name"] for i in o["general"]["items"]] == ["Clean roof vent fans", "Sanitize fresh tank", "Water softener salt"]
    # 10 days left of 4 weeks: not "due soon" yet, the lead is capped at a quarter of the interval.
    assert next(i for i in o["general"]["items"] if i["id"] == tank)["due"]["status"] == "ok"
    att = o["attention"][0]
    assert att["general"] is True and att["status"] == "overdue"
    assert att["message"] == "Water softener salt: Overdue by 12 days."
    assert (await _events("maintenance.overdue"))[0]["general"] is True

    await admin.post("/api/alerts/evaluate")
    assert [a["title"] for a in (await admin.get("/api/alerts")).json()] == ["Maintenance: Water softener salt"]

    # One tap marks it done today and resets it; the entry shows in the list's service log.
    r = await admin.post(f"/api/maintenance/items/{salt}/done")
    assert r.status_code == 201, r.text
    o = await _overview(admin)
    item = next(i for i in o["general"]["items"] if i["id"] == salt)
    assert item["due"]["status"] == "ok" and item["last_done_on"] == date.today().isoformat() and o["attention"] == []
    log = (await admin.get(f"/api/maintenance/services?vehicle_id={list_id}")).json()
    assert [x["title"] for x in log] == ["Water softener salt"]

    # The list is not a vehicle: no editing, deleting, readings, or making another one.
    body = {"name": "X", "kind": "general"}
    assert (await admin.put(f"/api/maintenance/vehicles/{list_id}", json={"name": "X"})).json()["detail"]["code"] == "general_list"
    assert (await admin.delete(f"/api/maintenance/vehicles/{list_id}")).json()["detail"]["code"] == "general_list"
    assert (await admin.post(f"/api/maintenance/vehicles/{list_id}/readings", json={"odometer": 5})).status_code == 400
    assert (await admin.post("/api/maintenance/vehicles", json=body)).json()["detail"]["code"] == "reserved_kind"


async def test_quick_done_needs_the_reading_for_distance_items(admin):
    vid = await _vehicle(admin)
    r = await admin.post(f"/api/maintenance/vehicles/{vid}/items", json={"name": "Oil", "every_distance": 5000})
    assert (await admin.post(f"/api/maintenance/items/{r.json()['id']}/done")).json()["detail"]["code"] == "needs_reading"
    r = await admin.post(f"/api/maintenance/vehicles/{vid}/items", json={"name": "Wipers", "every_time": 1, "time_unit": "years"})
    r = await admin.post(f"/api/maintenance/items/{r.json()['id']}/done", json={"performed_on": (date.today() - timedelta(days=3)).isoformat()})
    assert r.status_code == 201, r.text
    o = await _overview(admin)
    assert next(i for i in o["vehicles"][0]["items"] if i["name"] == "Wipers")["last_done_on"] == (date.today() - timedelta(days=3)).isoformat()
