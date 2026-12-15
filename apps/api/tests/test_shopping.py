"""Shopping lists (Buy Me a Pie through Home Assistant), against a mocked Home Assistant."""

import json
from datetime import UTC, datetime
from functools import partial

import httpx
import pytest

from rvcc.adapters.homeassistant import HAClient
from rvcc.db import db
from rvcc.modules import homeassistant as ha
from rvcc.modules import shopping
from rvcc.modules.shopping import logic

from .test_homeassistant import TOKEN, FakeArgus, argus_states, connect, poll, st

GROC = "todo.buymeapie_groceries"
FIX = "todo.buymeapie_thing_to_fix"
HD = "todo.buymeapie_home_depot"

CATEGORIES = [{"group_id": g, "name": f"Group {g}", "color": "#000000" if g == 0 else f"#{g:02d}{g:02d}{g:02d}"}
              for g in sorted(logic.GROUP_ORDER)]  # numerically sorted on purpose


class FakeBMAP(FakeArgus):
    """Adds the todo and buymeapie services, keeping items and item_metadata like the integration."""

    def __init__(self):
        self.items = {
            GROC: [{"summary": "Eggs", "uid": "u-eggs", "status": "needs_action", "description": "12"},
                   {"summary": "Milk", "uid": "u-milk", "status": "needs_action", "description": "2 lb"},
                   {"summary": "Apples", "uid": "u-apples", "status": "needs_action"},
                   {"summary": "Bread", "uid": "u-bread", "status": "completed"}],
            FIX: [{"summary": "Screen door", "uid": "u-door", "status": "needs_action"}],
            HD: [],
        }
        self.meta = {GROC: {"u-eggs": {"group_id": 15, "amount": "12", "color": "#4CC9F5"},
                            "u-milk": {"group_id": 12, "amount": "2 lb", "color": "#F4B72F"},
                            "u-apples": {"group_id": 7, "amount": None, "color": "#AA0000"}}}
        super().__init__(argus_states() + [self._list_state(e) for e in self.items]
                         + [st("todo.chores", 3, None, None, "Chores")])  # a todo list that is not Buy Me a Pie
        self.calls: list[tuple[str, str, dict]] = []
        self.fail_service: dict[tuple[str, str], int] = {}
        self.next_uid = 1

    def _list_state(self, eid):
        names = {GROC: "Groceries", FIX: "Thing to fix", HD: "Home Depot"}
        return st(eid, sum(1 for i in self.items[eid] if i["status"] == "needs_action"), None, None, names[eid], None,
                  source_list_id=f"id-{eid}", source_list_name=names[eid], item_metadata=self.meta.get(eid, {}),
                  categories=CATEGORIES)

    def _sync(self, eid):
        new = self._list_state(eid)
        new["last_updated"] = new["last_reported"] = datetime.now(UTC).isoformat()  # as HA does
        for i, s in enumerate(self.states):
            if s["entity_id"] == eid:
                self.states[i] = new
        return new

    def handler(self, request):
        p = request.url.path
        if request.method == "POST" and p.startswith("/api/services/"):
            if request.headers.get("Authorization") != f"Bearer {TOKEN}":
                return httpx.Response(401)
            _, _, _, domain, service = p.split("/")
            data = json.loads(request.content)
            self.calls.append((domain, service, data))
            status = self.fail_service.get((domain, service))
            if status:
                return httpx.Response(status, json={"message": "Buy Me a Pie is unreachable"})
            want = "return_response" in request.url.query.decode()
            resp: dict = {}
            changed = []
            eid = data.get("entity_id")
            if (domain, service) == ("todo", "get_items"):
                resp = {eid: {"items": [i for i in self.items[eid] if i["status"] in data["status"]]}}
            elif (domain, service) == ("buymeapie", "add_item"):
                name, _, qty = data["item"].partition(":")
                uid = f"new-{self.next_uid}"
                self.next_uid += 1
                item = {"summary": name, "uid": uid, "status": "needs_action", **({"description": qty} if qty else {})}
                self.items[eid].append(item)
                self.meta.setdefault(eid, {})[uid] = {"group_id": data.get("group_id", 0), "amount": qty or None,
                                                      "color": None}
                changed.append(self._sync(eid))
                resp = {"item": item, "remembered": bool(data.get("remember_category"))}
            elif (domain, service) == ("todo", "update_item"):
                item = next(i for i in self.items[eid] if i["uid"] == data["item"])
                if "status" in data:
                    item["status"] = data["status"]
                if "rename" in data:
                    item["summary"] = data["rename"]
                if "description" in data:
                    item["description"] = data["description"]
                changed.append(self._sync(eid))
            elif (domain, service) == ("todo", "remove_item"):
                self.items[eid] = [i for i in self.items[eid] if i["uid"] != data["item"]]
                changed.append(self._sync(eid))
            elif (domain, service) == ("buymeapie", "set_item_category"):
                m = self.meta.setdefault(eid, {}).setdefault(data["uid"], {})
                m["group_id"], m["color"] = data["group_id"], "#123456"
                changed.append(self._sync(eid))
                resp = {"uid": data["uid"], "group_id": data["group_id"]}
            elif (domain, service) == ("buymeapie", "search_products"):
                resp = {"available": True, "products": [
                    {"title": "Milk", "group_id": 12, "color": "#F4B72F", "use_count": 52},
                    {"title": "Milk chocolate", "group_id": 9, "color": "#999999", "use_count": 3}]}
            elif (domain, service) == ("buymeapie", "get_categories"):
                resp = {"categories": CATEGORIES}
            if want:
                return httpx.Response(200, json={"changed_states": changed, "service_response": resp})
            return httpx.Response(200, json=changed)
        return super().handler(request)


@pytest.fixture
def bmap(monkeypatch):
    fake = FakeBMAP()
    monkeypatch.setattr(ha, "HAClient", partial(HAClient, transport=httpx.MockTransport(fake.handler)))
    ha._backoff["until"] = 0.0
    shopping._reset()
    return fake


async def setup(admin, app):
    await connect(admin)
    await poll(app)


# ---- pure helpers ------------------------------------------------------------------------------
def test_join_items_by_uid_and_quantities_are_text():
    items = logic.join_items(
        [{"summary": "Eggs", "uid": "a", "status": "needs_action", "description": "12"},
         {"summary": "Milk", "uid": "b", "status": "completed"},
         {"summary": "Eggs", "uid": "c", "status": "needs_action", "description": "1 gallon"},
         {"summary": "No uid"}],
        {"a": {"group_id": 15, "amount": "12", "color": "#4CC9F5"}, "b": {"group_id": 12, "amount": 2.0, "color": "#F4B72F"},
         "c": {"group_id": 0, "color": "#FFFFFF"}})
    assert [i["uid"] for i in items] == ["a", "b", "c"]
    assert items[0] == {"uid": "a", "name": "Eggs", "quantity": "12", "status": "needs_action", "group_id": 15, "color": "#4CC9F5"}
    assert items[1]["quantity"] == "2" and items[1]["status"] == "completed"
    assert items[2]["quantity"] == "1 gallon" and items[2]["color"] is None  # group 0: no colour


def test_metadata_as_a_list_is_joined_too():
    items = logic.join_items([{"summary": "Eggs", "uid": "a"}], [{"uid": "a", "group_id": 3, "color": "#333"}])
    assert items[0]["group_id"] == 3 and items[0]["color"] == "#333" and items[0]["quantity"] == ""


def test_categories_keep_buy_me_a_pie_order_not_numeric():
    cats = logic.categories(CATEGORIES)
    assert [c["group_id"] for c in cats] == list(logic.GROUP_ORDER)
    assert cats[-1]["group_id"] == 0 and cats[-1]["color"] is None
    assert cats[0]["color"] == "#070707"  # colours come from the integration
    assert [c["group_id"] for c in logic.categories({"12": "#F4B72F", "7": {"color": "#111"}, "40": "#abc"})] == [7, 12, 40]


def test_item_text_shorthand():
    assert logic.item_text(" Milk ", "2") == "Milk:2"
    assert logic.item_text("Milk:2", "") == "Milk:2"
    assert logic.item_text("Ground beef", "2 lb") == "Ground beef:2 lb"


# ---- lists -------------------------------------------------------------------------------------
async def test_lists_are_discovered_by_source_list_id(admin, app, bmap):
    await setup(admin, app)
    r = await admin.get("/api/shopping/lists")
    assert r.status_code == 200, r.text
    body = r.json()
    assert [x["entity_id"] for x in body["lists"]] == [GROC, HD, FIX]  # default first, then by name
    assert body["default_list"] == GROC
    assert {x["entity_id"]: x["outstanding"] for x in body["lists"]} == {GROC: 3, FIX: 1, HD: 0}
    assert "todo.chores" not in [x["entity_id"] for x in body["lists"]]
    assert body["lists"][0]["name"] == "Groceries"


async def test_extra_and_hidden_lists(admin, app, bmap):
    await setup(admin, app)
    r = await admin.put("/api/modules/shopping/settings", json={"lists": ["todo.chores"], "hidden_lists": [HD]})
    assert r.status_code == 200, r.text
    ids = [x["entity_id"] for x in (await admin.get("/api/shopping/lists")).json()["lists"]]
    assert "todo.chores" in ids and HD not in ids
    assert (await admin.get(f"/api/shopping/lists/{HD}")).status_code == 404
    r = await admin.put("/api/modules/shopping/settings", json={"lists": ["light.kitchen"]})
    assert r.status_code == 422


async def test_list_items_joined_with_metadata(admin, app, bmap):
    await setup(admin, app)
    r = await admin.get(f"/api/shopping/lists/{GROC}")
    assert r.status_code == 200, r.text
    body = r.json()
    items = {i["name"]: i for i in body["items"]}
    assert items["Eggs"]["quantity"] == "12" and items["Eggs"]["color"] == "#4CC9F5" and items["Eggs"]["group_id"] == 15
    assert items["Milk"]["quantity"] == "2 lb"
    assert items["Bread"]["status"] == "completed"
    assert body["stale"] is False and body["loaded"] is True and body["can_edit"] is True
    assert [c["group_id"] for c in body["categories"]][:3] == [7, 6, 5]
    assert ("todo", "get_items", {"entity_id": GROC, "status": ["needs_action", "completed"]}) in bmap.calls


async def test_home_assistant_down_keeps_last_list_marked_stale(admin, app, bmap):
    await setup(admin, app)
    await admin.get(f"/api/shopping/lists/{GROC}")
    bmap.status = 502
    async with db.session() as s:
        with pytest.raises(Exception):
            await shopping.refresh_list(s, app.state.registry, GROC)
    body = (await admin.get(f"/api/shopping/lists/{GROC}")).json()
    assert len(body["items"]) == 4  # never replaced by an empty list
    assert body["stale"] is True and body["last_error"]
    assert (await admin.post(f"/api/shopping/lists/{GROC}/refresh")).status_code == 502


async def test_add_item_with_quantity_and_category(admin, app, bmap):
    await setup(admin, app)
    r = await admin.post(f"/api/shopping/lists/{GROC}/items", json={"name": "Milk", "quantity": "2"})
    assert r.status_code == 201, r.text
    add = [c for c in bmap.calls if c[1] == "add_item"]
    assert add == [("buymeapie", "add_item", {"entity_id": GROC, "item": "Milk:2"})]  # automatic category
    body = r.json()
    assert body["added"]["summary"] == "Milk"
    assert sum(1 for i in body["list"]["items"] if i["name"] == "Milk") == 2  # duplicates allowed, by uid
    r = await admin.post(f"/api/shopping/lists/{GROC}/items",
                         json={"name": "Oat milk", "group_id": 12, "remember_category": True})
    assert r.status_code == 201
    add = [c for c in bmap.calls if c[1] == "add_item"][-1]
    assert add[2] == {"entity_id": GROC, "item": "Oat milk", "group_id": 12, "remember_category": True}


async def test_add_is_never_repeated(admin, app, bmap):
    await setup(admin, app)
    body = {"name": "Eggs", "quantity": "6", "request_id": "tap-1"}
    assert (await admin.post(f"/api/shopping/lists/{GROC}/items", json=body)).status_code == 201
    r = await admin.post(f"/api/shopping/lists/{GROC}/items", json=body)
    assert r.json()["duplicate"] is True
    assert len([c for c in bmap.calls if c[1] == "add_item"]) == 1
    bmap.fail_service[("buymeapie", "add_item")] = 500
    r = await admin.post(f"/api/shopping/lists/{GROC}/items", json={"name": "Butter", "request_id": "tap-2"})
    assert r.status_code == 502 and "Buy Me a Pie is unreachable" in r.json()["detail"]["message"]
    assert r.json()["detail"]["list"]["items"]  # the re-read list comes back with the error
    assert len([c for c in bmap.calls if c[1] == "add_item"]) == 2  # tried once, not retried


async def test_check_off_restore_and_delete_by_uid(admin, app, bmap):
    await setup(admin, app)
    r = await admin.patch(f"/api/shopping/lists/{GROC}/items/u-eggs", json={"status": "completed"})
    assert r.status_code == 200, r.text
    assert ("todo", "update_item", {"entity_id": GROC, "item": "u-eggs", "status": "completed"}) in bmap.calls
    assert {i["uid"]: i["status"] for i in r.json()["list"]["items"]}["u-eggs"] == "completed"
    r = await admin.patch(f"/api/shopping/lists/{GROC}/items/u-eggs", json={"status": "needs_action"})
    assert {i["uid"]: i["status"] for i in r.json()["list"]["items"]}["u-eggs"] == "needs_action"
    r = await admin.delete(f"/api/shopping/lists/{GROC}/items/u-bread")
    assert r.status_code == 200
    assert "u-bread" not in [i["uid"] for i in r.json()["list"]["items"]]
    assert ("todo", "remove_item", {"entity_id": GROC, "item": "u-bread"}) in bmap.calls


async def test_edit_and_category_change_partial_failure(admin, app, bmap):
    await setup(admin, app)
    r = await admin.patch(f"/api/shopping/lists/{GROC}/items/u-milk",
                          json={"name": "Whole milk", "quantity": "1 gallon", "group_id": 12, "remember_category": True})
    assert r.status_code == 200, r.text
    assert r.json()["saved"] == ["item", "category"]
    milk = next(i for i in r.json()["list"]["items"] if i["uid"] == "u-milk")
    assert milk["name"] == "Whole milk" and milk["quantity"] == "1 gallon"
    assert ("buymeapie", "set_item_category",
            {"entity_id": GROC, "uid": "u-milk", "group_id": 12, "remember_category": True}) in bmap.calls
    bmap.fail_service[("buymeapie", "set_item_category")] = 500
    r = await admin.patch(f"/api/shopping/lists/{GROC}/items/u-eggs", json={"quantity": "18", "group_id": 3})
    assert r.status_code == 502
    d = r.json()["detail"]
    assert d["saved"] == ["item"] and d["failed"] == "category" and "Saved: item" in d["message"]


async def test_viewer_cannot_edit_but_can_read(admin, app, bmap, make_client):
    await setup(admin, app)
    r = await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "family-pass-1",
                                             "role": "viewer"})
    assert r.status_code == 201
    kid = await make_client("kid", "family-pass-1")
    assert (await kid.get(f"/api/shopping/lists/{GROC}")).json()["can_edit"] is False
    r = await kid.post(f"/api/shopping/lists/{GROC}/items", json={"name": "Candy"})
    assert r.status_code == 403
    assert not [c for c in bmap.calls if c[1] == "add_item"]


async def test_unknown_list_is_refused(admin, app, bmap):
    await setup(admin, app)
    assert (await admin.post("/api/shopping/lists/todo.chores/items", json={"name": "x"})).status_code == 404
    assert (await admin.post("/api/shopping/lists/light.x/items", json={"name": "x"})).status_code == 404


async def test_product_autocomplete_and_shared_cache(admin, app, bmap):
    await setup(admin, app)
    r = await admin.get("/api/shopping/products?q=milk")
    assert r.status_code == 200
    assert r.json()["products"][0] == {"name": "Milk", "group_id": 12, "color": "#F4B72F", "use_count": 52}
    await admin.get("/api/shopping/products?q=MILK")
    assert len([c for c in bmap.calls if c[1] == "search_products"]) == 1
    bmap.fail_service[("buymeapie", "search_products")] = 500
    r = await admin.get("/api/shopping/products?q=zzz")
    assert r.status_code == 200 and r.json()["available"] is False  # adding still works without suggestions


async def test_categories_endpoint(admin, app, bmap):
    await setup(admin, app)
    cats = (await admin.get("/api/shopping/categories")).json()["categories"]
    assert [c["group_id"] for c in cats] == list(logic.GROUP_ORDER)


async def test_any_change_to_a_list_entity_triggers_a_refresh(admin, app, bmap, monkeypatch):
    await setup(admin, app)
    scheduled = []
    monkeypatch.setattr(shopping, "_schedule", lambda reg, eid, delay=1.0: scheduled.append(eid))
    async with db.session() as s:
        await shopping._on_ha_update(s, {GROC, "sensor.other"}, app.state.registry)
    assert scheduled == [GROC]


async def test_allow_list_guards_shopping_services(app, bmap):
    async with db.session() as s:
        for domain, service, data in (("todo", "add_item", {"entity_id": "light.x", "item": "x"}),
                                      ("buymeapie", "add_item", {"entity_id": GROC, "item": "x", "extra": 1}),
                                      ("buymeapie", "delete_list", {"entity_id": GROC}),
                                      ("blink", "trigger_camera", {"entity_id": "alarm_control_panel.x"}),
                                      ("alarm_control_panel", "alarm_arm_away", {"entity_id": "alarm_control_panel.x"})):
            with pytest.raises(ha.NotAllowed):
                await ha.call_service(s, None, domain, service, data)
