"""Equipment: the truck, the hitched rig, scale weighings and what they say about the ratings, and Atlas's answers."""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from rvcc.core.models import User
from rvcc.db import db
from rvcc.modules.atlas import answers, words
from rvcc.modules.atlas.intents import understand
from rvcc.modules.rv_info import rig
from rvcc.modules.rv_info.specs import RvInfoSettings, TruckSpecs

from .test_compass import make_user

PNG = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + (400).to_bytes(4, "big") + (300).to_bytes(4, "big") + b"\x08\x02\0\0\0"
PDF = b"%PDF-1.4\n%%EOF"
TRUCK = {"year": 2026, "vin": "TESTVIN123", "plate": "ABC123", "gvwr_lb": 14_000, "gcwr_lb": 40_000, "gawr_front_lb": 6_000, "gawr_rear_lb": 9_750,
         "hitch_rating_lb": 24_000, "hitch_vertical_lb": 6_000, "max_fifth_wheel_lb": 30_000, "payload_lb": 5_500}
HITCHED = {"kind": "hitched", "weighed_on": "2026-12-20", "location": "Pilot 123", "steer_lb": 5_000, "drive_lb": 7_600, "trailer_lb": 14_400,
           "gross_lb": 27_000, "truck_only_lb": 9_400, "same_load": True}


def weighing(**kw):
    base = dict(kind="hitched", weighed_on=date(2026, 12, 20), steer_lb=None, drive_lb=None, trailer_lb=None, gross_lb=None, truck_only_lb=None,
                same_load=False, fuel_pct=None)
    return SimpleNamespace(**{**base, **kw})


def ratings(truck=None, sources=None, **rv):
    return rig.Ratings(TruckSpecs(**(truck or {})), sources or {}, RvInfoSettings(**rv))


def check(a, key):
    return next(c for c in a["checks"] if c["key"] == key)


FULL = dict(steer_lb=5_000, drive_lb=7_600, trailer_lb=14_400, gross_lb=27_000)


# ---- calculations --------------------------------------------------------------------------
def test_pin_and_trailer_weight_from_a_ticket_of_the_same_visit():
    a = rig.analyse(weighing(**FULL, truck_only_lb=9_400, same_load=True), None, ratings(TRUCK))
    assert (a["truck"]["lb"], a["pin"]["lb"], a["trailer"]["lb"]) == (12_600, 3_200, 17_600)
    assert a["pin"]["source"] == "calculated" and a["total"]["source"] == "measured" and a["pin_pct"] == 18.2
    assert (check(a, "truck_gvwr")["remaining"], check(a, "rear_axle")["remaining"], check(a, "gcwr")["remaining"]) == (1_400, 2_150, 13_000)
    assert check(a, "trailer_gvwr")["remaining"] == 1_400 and check(a, "hitch_vertical")["remaining"] == 2_800


def test_missing_values_are_never_zero():
    a = rig.analyse(weighing(gross_lb=27_000), None, ratings())
    assert a["truck"] is a["pin"] is a["trailer"] is None and "truck-only" in a["pin_problem"]
    assert a["count"] == {"exceeded": 0, "close": 0, "ok": 0, "unknown": 9}
    assert all(c["remaining"] is None and c["missing"] for c in a["checks"])
    assert check(a, "gcwr")["missing"] == ["the truck's GCWR"]


def test_pin_weight_needs_the_same_load():
    r = ratings(TRUCK)
    assert rig.analyse(weighing(**FULL, truck_only_lb=9_400), None, r)["pin"] is None  # not confirmed
    other = weighing(kind="truck_only", gross_lb=9_400, fuel_pct=40, weighed_on=date(2026, 12, 1))
    a = rig.analyse(weighing(**FULL, same_load=True, fuel_pct=90), other, r)
    assert a["pin"] is None and "fuel" in a["pin_problem"]
    other.fuel_pct = 85
    a = rig.analyse(weighing(**FULL, same_load=True, fuel_pct=90), other, r)
    assert a["pin"]["lb"] == 3_200 and a["notes"] == ["The two weighings are 19 days apart."]
    a = rig.analyse(weighing(**FULL, same_load=True, truck_only_lb=13_000), None, r)
    assert a["pin"] is None and "belong together" in a["pin_problem"]


def test_exceeded_and_nearly_used_up_ratings():
    a = rig.analyse(weighing(**FULL, truck_only_lb=9_400, same_load=True), None, ratings({**TRUCK, "gawr_rear_lb": 7_500, "gvwr_lb": 13_000}, gvwr_lb=17_600))
    assert (check(a, "rear_axle")["status"], check(a, "rear_axle")["remaining"]) == ("exceeded", -100)
    assert check(a, "truck_gvwr")["status"] == "close"
    assert check(a, "trailer_gvwr")["status"] == "close"  # exactly at the rating is not over it
    # The trailer's axles alone already prove it, without a pin weight.
    a = rig.analyse(weighing(**FULL), None, ratings(gvwr_lb=14_000))
    assert check(a, "trailer_gvwr")["status"] == "exceeded" and check(a, "trailer_gvwr")["note"]


def test_ticket_that_does_not_add_up_is_pointed_out():
    assert "Check the ticket" in rig.analyse(weighing(**{**FULL, "gross_lb": 26_000}), None, ratings())["notes"][0]
    assert rig.analyse(weighing(**{**FULL, "gross_lb": 27_020}), None, ratings())["notes"] == []
    a = rig.analyse(weighing(**{**FULL, "gross_lb": None}), None, ratings())
    assert a["total"] == {"lb": 27_000, "source": "calculated"}


# ---- API -----------------------------------------------------------------------------------
async def get(c):
    r = await c.get("/api/equipment")
    assert r.status_code == 200, r.text
    return r.json()


async def save_truck(c, version=0, sources=None, **specs):
    return await c.put("/api/equipment/truck", json={"version": version, "specs": {**TRUCK, **specs}, "sources": sources or {}})


async def weigh(c, **kw):
    r = await c.post("/api/equipment/weighings", json={**HITCHED, **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_truck_starts_empty_and_is_edited_by_admins(admin, make_client):
    t = (await get(admin))["truck"]
    assert (t["specs"]["manufacturer"], t["specs"]["model"]) == ("RAM", "3500")
    assert [k for k, v in t["specs"].items() if v not in (None, "")] == ["manufacturer", "model"]  # no figure is assumed
    assert (await save_truck(admin, sources={"gvwr_lb": "label", "curb_lb": "published", "vin": "label"})).status_code == 204
    t = (await get(admin))["truck"]
    assert t["specs"]["gvwr_lb"] == 14_000 and t["sources"] == {"gvwr_lb": "label"} and t["version"] == 1
    r = await save_truck(admin, version=0)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "version_conflict"
    assert (await save_truck(admin, version=1, gvwr_lb=0)).status_code == 422
    kid, adult = await make_user(admin, make_client, "kid", "viewer"), await make_user(admin, make_client, "mum", "adult")
    assert (await save_truck(adult, version=1)).status_code == 403
    seen = (await get(kid))["truck"]
    assert seen["specs"]["vin"] is None and seen["specs"]["plate"] is None and seen["private_hidden"] is True and seen["specs"]["gvwr_lb"] == 14_000
    assert (await get(adult))["truck"]["specs"]["vin"] == "TESTVIN123"


async def test_rig_measurements(admin):
    assert (await get(admin))["rig"]["specs"]["length_in"] is None
    assert (await admin.put("/api/equipment/rig", json={"version": 0, "specs": {"length_in": 690, "height_in": 163}})).status_code == 204
    assert (await get(admin))["rig"] == {"version": 1, "specs": {"length_in": 690, "length_on": None, "height_in": 163, "height_on": None, "notes": ""}}


async def test_weighings_roles_and_comparison(admin, make_client):
    kid = await make_user(admin, make_client, "kid", "member")
    assert (await kid.post("/api/equipment/weighings", json=HITCHED)).status_code == 403
    assert (await admin.post("/api/equipment/weighings", json={"kind": "hitched", "weighed_on": "2026-12-20"})).status_code == 422
    assert (await admin.post("/api/equipment/weighings", json={**HITCHED, "kind": "truck_only"})).status_code == 422
    alone = await weigh(admin, kind="truck_only", weighed_on="2026-12-19", trailer_lb=None, steer_lb=4_900, drive_lb=4_500, gross_lb=9_400, fuel_pct=80)
    hitched = await weigh(admin, truck_only_lb=None, compare_id=alone, fuel_pct=85)
    assert (await admin.post("/api/equipment/weighings", json={**HITCHED, "truck_only_lb": None, "compare_id": hitched})).status_code == 400
    rows = (await get(kid))["weighings"]
    assert [r["id"] for r in rows] == [hitched, alone] and rows[0]["analysis"]["pin"]["lb"] == 3_200
    assert (await admin.delete(f"/api/equipment/weighings/{alone}")).status_code == 204
    row = (await get(admin))["weighings"][0]
    assert row["compare_id"] is None and row["same_load"] is False and row["analysis"]["pin"] is None


async def test_ticket_and_photo(admin, make_client):
    w = await weigh(admin)
    url = f"/api/equipment/weighings/{w}/ticket"
    assert (await admin.get(url)).status_code == 404
    assert (await admin.put(url, content=b"<html><script>")).status_code == 422
    assert (await admin.put(url + "?name=../../CAT%20ticket.exe", content=PDF)).status_code == 200
    r = await admin.get(url)
    assert r.content == PDF and r.headers["content-type"] == "application/pdf" and r.headers["x-content-type-options"] == "nosniff"
    assert "CAT%20ticket.exe.pdf" in r.headers["content-disposition"] and ".." not in r.headers["content-disposition"]
    wall = await make_user(admin, make_client, "wall", "viewer")
    assert (await wall.get(url)).status_code == 403
    assert (await admin.put("/api/equipment/truck/photo", content=PDF)).status_code == 422
    assert (await admin.put("/api/equipment/truck/photo", content=PNG)).status_code == 200
    assert (await wall.get("/api/equipment/truck/photo")).content == PNG
    assert (await admin.put("/api/equipment/truck/photo", content=PNG + b"2")).status_code == 200
    await admin.delete("/api/equipment/truck/photo")
    await admin.delete(f"/api/equipment/weighings/{w}")
    async with db.session() as s:
        from sqlalchemy import func, select

        from rvcc.modules.rv_info.models import EquipmentFile
        assert await s.scalar(select(func.count()).select_from(EquipmentFile)) == 0  # nothing is left behind


async def test_truck_in_maintenance_with_documents(admin, make_client):
    await save_truck(admin)
    vid = (await admin.put("/api/equipment/truck/maintenance", json={"create": True})).json()["vehicle_id"]
    await admin.post(f"/api/maintenance/vehicles/{vid}/readings", json={"odometer": 12_345})
    e = await get(admin)
    assert e["truck"]["maintenance_id"] == vid and e["mileage"]["odometer"] == 12_345
    v = (await admin.get("/api/maintenance/overview")).json()["vehicles"][0]
    assert (v["name"], v["kind"], v["year"], v["identifier"]) == ("RAM 3500", "truck", 2026, None)  # the VIN stays out
    service = (await admin.post(f"/api/maintenance/vehicles/{vid}/services", json={"performed_on": "2026-12-01", "title": "Oil"})).json()["id"]
    docs = f"/api/maintenance/vehicles/{vid}/documents"
    d = (await admin.post(f"{docs}?name=invoice.pdf&service_id={service}", content=PDF)).json()["id"]
    assert (await admin.get(f"/api/maintenance/documents/{d}")).content == PDF
    assert (await (await make_user(admin, make_client, "wall", "viewer")).get(docs)).status_code == 403
    await admin.delete(f"/api/maintenance/services/{service}")
    row = (await admin.get(docs)).json()[0]
    assert row["name"] == "invoice.pdf" and row["service_id"] is None and "data" not in row  # kept with the vehicle
    assert (await admin.delete(f"/api/maintenance/documents/{d}")).status_code == 204
    # Deleting the vehicle in Maintenance leaves the truck's specs alone.
    await admin.delete(f"/api/maintenance/vehicles/{vid}")
    e = await get(admin)
    assert e["truck"]["maintenance_id"] is None and e["mileage"] is None and e["truck"]["specs"]["gvwr_lb"] == 14_000


async def test_module_keeps_its_id_settings_and_address(admin):
    m = next(m for m in (await admin.get("/api/modules")).json() if m["id"] == "rv_info")
    assert (m["name"], m["nav"][0]["label"], m["nav"][0]["path"]) == ("Equipment", "Equipment", "/equipment")
    await admin.put("/api/modules/rv_info/settings", json={"fresh_gal": 90})
    assert (await get(admin))["water"]["gallons"] == 90 and (await admin.get("/api/rv-info")).json()["fresh_gal"] == 90


# ---- Atlas ---------------------------------------------------------------------------------
async def say(app, text):
    async with db.session() as s:
        a = answers.Ask(s, app.state.registry, User(role="admin"), datetime(2026, 12, 30, 18, tzinfo=UTC), ZoneInfo("America/New_York"))
        p = await answers.answer(a, understand(text)[0])
        return words.digits(p.text), p


async def test_atlas_says_what_is_missing(app, admin):
    for q, expect in (("How tall is our rig?", "Nobody has entered a measured height"), ("How long are we when hooked up?", "Nobody has entered a measured length"),
                      ("How much payload do we have left?", "I am missing the truck's gross weight rating and a scale weighing"),
                      ("How much does our truck weigh?", "No weighing of the truck is entered"), ("What is our rear axle rating?", "The rear axle rating is not entered"),
                      ("When is my next oil change?", "No maintenance items"), ("How much did we weigh at the last CAT Scale?", "No weighing is entered"),
                      ("Are we overweight?", "No weighing with the RV hitched")):
        text, p = await say(app, q)
        assert expect in text and p.known is False, (q, text)
    assert "by its published figure" in (await say(app, "How tall is our rig?"))[0]


async def test_atlas_answers_from_what_was_entered(app, admin):
    await save_truck(admin, sources={"gvwr_lb": "label"})
    await admin.put("/api/equipment/rig", json={"version": 0, "specs": {"length_in": 690, "height_in": 162.4, "height_on": "2026-12-28"}})
    await weigh(admin)
    vid = (await admin.put("/api/equipment/truck/maintenance", json={"create": True})).json()["vehicle_id"]
    await admin.post(f"/api/maintenance/vehicles/{vid}/readings", json={"odometer": 14_000})
    await admin.post(f"/api/maintenance/vehicles/{vid}/items", json={"name": "Oil change", "every_distance": 10_000, "baseline_odometer": 8_800})
    for q, expect in (
        ("How tall is our rig?", "Hitched up, our highest point is 13 feet 7 inches, measured on December 28th."),
        ("How long are we when hooked up?", "Hitched up, we are 57 feet 6 inches long, measured."),
        ("How much payload do we have left?", "the truck had 1400 pounds left before its gross weight rating."),
        ("How much does our truck weigh?", "The truck alone weighed 9400 pounds on December"),
        ("What is our rear axle rating?", "The rear axle rating is 9750 pounds. On December"),
        ("When is my next oil change?", "due in 4800 miles"),
        ("How much did we weigh at the last CAT Scale?", "truck and RV together weighed 27000 pounds"),
        ("How much additional weight would a full freshwater tank add?", "holds 83 gallons and weighs about 692 pounds. How full it is now I can't see."),
        ("What's our pin weight?", "The pin weight was 3200 pounds"),
    ):
        text, p = await say(app, q)
        assert expect in text and p.known, (q, text)
    text, _ = await say(app, "Are we overweight?")
    assert "not over any rating that I could check" in text and "could not check the trailer axle rating" in text
    assert "Nobody has confirmed that rating" in (await say(app, "What is our rear axle rating?"))[0]
