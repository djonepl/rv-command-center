"""Security & Cameras (Blink through Home Assistant), against a mocked Home Assistant.

Values are the ones Lukas verified on 2026-12-15.
"""

import asyncio
import json
import struct
from datetime import UTC, datetime
from functools import partial

import httpx
import pytest

from rvcc.adapters.homeassistant import HAClient
from rvcc.db import db
from rvcc.modules import cameras
from rvcc.modules import homeassistant as ha
from rvcc.modules.cameras import logic
from rvcc.modules.cameras.models import CameraSnapshot

from .test_homeassistant import TOKEN, FakeArgus, argus_states, connect, poll, st

TS1 = 1765800000  # 2025-12-15 12:00 UTC
SYNC = "alarm_control_panel.blink_rv_home"


def jpeg(w, h, tag=b"a"):
    return b"\xff\xd8\xff\xc0\x00\x11\x08" + struct.pack(">HH", h, w) + b"\x03" + b"\x00" * 9 + tag * 50


def thumb(ts):
    return f"https://rest-u034.immedia-semi.com/api/v3/media/accounts/1/networks/2/thumbnail/thumbnail.jpg?ts={ts}&ext="


def camera_states(ts=TS1):
    return [
        st("camera.outside_front", "idle", None, None, "Outside Front", None, brand="Blink", battery="low",
           battery_voltage=122, wifi_strength=-62, temperature=55, temperature_c=12.8, temperature_calibrated=55,
           motion_enabled=True, motion_detected=False, thumbnail=thumb(ts), version="10.80", sync_module="RV Home",
           recent_clips=[{"clip": "https://x/clip.mp4"}], entity_picture="/api/camera_proxy/camera.outside_front?token=SECRET"),
        st("camera.outside_back", "idle", None, None, "Outside Back", None, brand="Blink", battery="ok",
           battery_voltage=146, wifi_strength=-64, temperature=55, motion_enabled=True, motion_detected=False,
           thumbnail=thumb(ts)),
        st("camera.outside_front_door", "idle", None, None, "Outside Front Door", None, brand="Blink", battery="ok",
           battery_level=1, sync_signal_strength=5, wifi_strength=None, temperature=None, motion_enabled=True,
           thumbnail=thumb(ts)),
        sync_state(),
        st("camera.kitchen", "idle", None, None, "Kitchen cam", None, brand="Wyze"),
    ]


def sync_state():
    s = st(SYNC, "disarmed", None, None, "RV Home", None, status="online", version="21.1.21", local_storage=False)
    s["attributes"]["name"] = "RV Home"
    return s


class FakeBlink(FakeArgus):
    def __init__(self):
        super().__init__(argus_states() + camera_states())
        self.images = {"camera.outside_front": jpeg(1280, 720), "camera.outside_back": jpeg(1280, 720, b"b"),
                       "camera.outside_front_door": jpeg(960, 960, b"c")}
        self.calls: list[tuple[str, str, dict]] = []
        self.image_requests: list[str] = []
        self.on_trigger = None  # what a trigger does: None = nothing changes (as seen on the low-battery front camera)
        self.trigger_response = None  # an exception to raise (a timeout) or a status code

    def set_attr(self, eid, **attrs):
        for s in self.states:
            if s["entity_id"] == eid:
                s["attributes"].update(attrs)
                s["last_updated"] = s["last_reported"] = datetime.now(UTC).isoformat()  # as HA does

    def handler(self, request):
        p = request.url.path
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401)
        if p.startswith("/api/camera_proxy/"):
            eid = p.rsplit("/", 1)[1]
            self.image_requests.append(eid)
            if eid not in self.images:
                return httpx.Response(404)
            return httpx.Response(200, content=self.images[eid], headers={"content-type": "image/jpeg"})
        if request.method == "POST" and p.startswith("/api/services/"):
            _, _, _, domain, service = p.split("/")
            data = json.loads(request.content)
            self.calls.append((domain, service, data))
            if self.on_trigger:
                self.on_trigger(data["entity_id"])
            if isinstance(self.trigger_response, Exception):
                raise self.trigger_response
            if self.trigger_response:
                return httpx.Response(self.trigger_response, json={"message": "Blink refused"})
            return httpx.Response(200, json=[])  # an empty answer is not a failure
        return super().handler(request)


@pytest.fixture
def blink(monkeypatch):
    fake = FakeBlink()
    monkeypatch.setattr(ha, "HAClient", partial(HAClient, transport=httpx.MockTransport(fake.handler)))
    ha._backoff["until"] = 0.0
    cameras._reset()
    return fake


async def setup(admin, app, **settings):
    await connect(admin)
    await poll(app)
    base = {"capture_metadata_poll_seconds": 2, "capture_image_poll_seconds": 3, "capture_timeout_seconds": 10}
    r = await admin.put("/api/modules/cameras/settings", json=base | settings)
    assert r.status_code == 200, r.text


def by_key(snap):
    return {c["key"]: c for c in snap["cameras"]}


# ---- pure helpers ------------------------------------------------------------------------------
def test_thumbnail_timestamp():
    assert logic.thumbnail_time(thumb(TS1)) == datetime.fromtimestamp(TS1, UTC)
    assert logic.thumbnail_time(thumb(TS1 * 1000)) == datetime.fromtimestamp(TS1, UTC)
    assert logic.thumbnail_time("https://x/thumb.jpg") is None
    assert logic.thumbnail_time(None) is None
    assert logic.thumbnail_time("https://x/t.jpg?ts=abc") is None


def test_battery_and_nulls():
    door = camera_states()[2]["attributes"]
    r = logic.readings(door)
    assert r["battery"] == "ok" and r["battery_low"] is False
    assert r["wifi_strength"] is None and r["temperature_f"] is None  # null is unavailable, not 0
    d = logic.diagnostics(door)
    assert d["battery_level_raw"] == 1  # raw only; never shown as 1 %
    front = logic.readings(camera_states()[0]["attributes"])
    assert front["battery_low"] is True and front["wifi_strength"] == -62 and front["temperature_f"] == 55
    assert "battery_pct" not in front and "battery_percent" not in front


def test_sync_module_connectivity_and_armed_are_separate():
    s = logic.sync_module("disarmed", {"status": "online", "version": "21.1.21", "local_storage": False}, True)
    assert (s["connectivity"], s["armed"], s["firmware"], s["local_storage"]) == ("online", False, "21.1.21", False)
    s = logic.sync_module("armed_away", {"status": "offline"}, True)
    assert (s["connectivity"], s["armed"]) == ("offline", True)
    s = logic.sync_module("unavailable", {}, True)
    assert (s["connectivity"], s["armed"]) == ("unavailable", None)


# ---- current state -----------------------------------------------------------------------------
async def test_current_cameras_sync_module_and_summary(admin, app, blink):
    await setup(admin, app)
    r = await admin.get("/api/cameras/current")
    assert r.status_code == 200, r.text
    snap = r.json()
    cams = by_key(snap)
    assert list(cams) == ["front", "back", "front_door"]  # the Wyze camera is not Blink
    assert cams["front"]["battery"] == "low" and cams["front"]["battery_low"] is True
    assert cams["front"]["diagnostics"]["battery_voltage_raw"] == 122
    assert cams["front"]["diagnostics"]["recent_clips"] == 1
    assert cams["front"]["thumbnail_at"].startswith("2025-12-15T12:00:00")
    assert cams["front_door"]["sync_signal_strength"] == 5 and cams["front_door"]["wifi_strength"] is None
    assert snap["sync_module"]["connectivity"] == "online" and snap["sync_module"]["armed"] is False
    assert snap["sync_module"]["firmware"] == "21.1.21" and snap["sync_module"]["local_storage"] is False
    assert snap["summary"] == {"cameras": 3, "low_battery": 1, "unavailable": 0, "connectivity": "online", "armed": False}
    text = r.text
    assert "SECRET" not in text and "immedia-semi" not in text and "clip.mp4" not in text and TOKEN not in text


async def test_discovered_blink_camera_is_shown(admin, app, blink):
    blink.states.append(st("camera.outside_side", "idle", None, None, "Outside Side", None, brand="Blink", battery="ok"))
    await setup(admin, app)
    cams = by_key((await admin.get("/api/cameras/current")).json())
    assert cams["outside_side"]["source"] == "discovered"
    await admin.put("/api/modules/cameras/settings", json={"discover": False})
    assert "outside_side" not in by_key((await admin.get("/api/cameras/current")).json())


async def test_images_fetched_only_when_thumbnail_changes(admin, app, blink):
    await setup(admin, app)
    async with db.session() as s:
        assert await cameras.check_all(s, app.state.registry) == 3
        assert await cameras.check_all(s, app.state.registry) == 0  # same thumbnail time: no download
    assert len(blink.image_requests) == 3
    r = await admin.get("/api/cameras/front/image")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content == blink.images["camera.outside_front"]
    assert (await admin.get("/api/cameras/front/image", headers={"If-None-Match": r.headers["etag"]})).status_code == 304
    snap = by_key((await admin.get("/api/cameras/current")).json())
    assert snap["front"]["image"]["width"] == 1280 and snap["front"]["image"]["height"] == 720
    assert snap["front_door"]["image"]["width"] == 960 and snap["front_door"]["image"]["height"] == 960
    blink.set_attr("camera.outside_back", thumbnail=thumb(TS1 + 600))
    blink.images["camera.outside_back"] = jpeg(1280, 720, b"y")
    await poll(app)
    async with db.session() as s:
        assert await cameras.check_all(s, app.state.registry) == 1
    assert blink.image_requests[-1] == "camera.outside_back"


async def test_failed_download_keeps_previous_image(admin, app, blink):
    await setup(admin, app)
    async with db.session() as s:
        await cameras.check_all(s, app.state.registry)
    blink.images["camera.outside_front"] = b"<html>not an image</html>"
    blink.set_attr("camera.outside_front", thumbnail=thumb(TS1 + 60))
    await poll(app)
    async with db.session() as s:
        await cameras.check_all(s, app.state.registry)
    r = await admin.get("/api/cameras/front/image")
    assert r.status_code == 200 and r.content.startswith(b"\xff\xd8")
    front = by_key((await admin.get("/api/cameras/current")).json())["front"]
    assert front["image"]["last_error"]


async def test_capture_without_new_image_says_so(admin, app, blink):
    await setup(admin, app)
    async with db.session() as s:
        await cameras.check_all(s, app.state.registry)
    r = await admin.post("/api/cameras/front/capture")
    assert r.status_code == 202, r.text
    front = by_key((await admin.get("/api/cameras/current")).json())["front"]
    assert front["capture"]["pending"] is True and front["image"]["available"]  # old image still shown
    assert front["capture"]["can_capture"] is False
    assert (await admin.post("/api/cameras/front/capture")).status_code == 409  # no duplicate request
    assert await asyncio.wait_for(cameras._capturing["camera.outside_front"], 30) == "awaiting_snapshot"
    front = by_key((await admin.get("/api/cameras/current")).json())["front"]
    assert front["capture"]["status"] == "awaiting_snapshot" and front["capture"]["pending"] is False
    assert front["capture"]["message"] == "Waiting for updated snapshot"  # not a camera failure
    assert blink.calls == [("blink", "trigger_camera", {"entity_id": "camera.outside_front"})]  # sent once only
    r = await admin.post("/api/cameras/front/capture")
    assert r.status_code == 429 and r.json()["detail"]["retry_after"] > 0
    # Lukas, 2026-12-15: Blink can take minutes. The regular refresh finds the image and confirms it.
    blink.images["camera.outside_front"] = jpeg(1280, 720, b"late")
    async with db.session() as s:
        assert await cameras.check_all(s, app.state.registry, force=True) == 1
    front = by_key((await admin.get("/api/cameras/current")).json())["front"]
    assert front["capture"]["status"] == "confirmed" and front["capture"]["confirmed_at"]
    assert "after the verification period" in front["capture"]["detail"]
    assert len(blink.calls) == 1


async def test_new_thumbnail_time_alone_does_not_confirm(admin, app, blink):
    """Only a different image (by hash) confirms a capture; a new time with the old picture keeps waiting."""
    await setup(admin, app)
    async with db.session() as s:
        await cameras.check_all(s, app.state.registry)
    blink.on_trigger = lambda eid: blink.set_attr(eid, thumbnail=thumb(TS1 + 500))
    assert (await admin.post("/api/cameras/front/capture")).status_code == 202
    assert await asyncio.wait_for(cameras._capturing["camera.outside_front"], 30) == "awaiting_snapshot"
    assert "camera.outside_front" in blink.image_requests
    assert len(blink.calls) == 1


async def test_sync_notice_after_a_while(admin, app, blink):
    await setup(admin, app, capture_sync_notice_seconds=5)
    async with db.session() as s:
        await cameras.check_all(s, app.state.registry)
    assert (await admin.post("/api/cameras/front/capture")).status_code == 202
    await asyncio.sleep(1)
    front = by_key((await admin.get("/api/cameras/current")).json())["front"]
    assert front["capture"]["status"] == "waiting"
    await asyncio.sleep(5)
    front = by_key((await admin.get("/api/cameras/current")).json())["front"]
    assert front["capture"]["status"] == "syncing" and front["capture"]["pending"] is True
    assert front["capture"]["message"] == "Capture requested — waiting for Blink synchronization."
    await asyncio.wait_for(cameras._capturing["camera.outside_front"], 30)
    assert len(blink.calls) == 1


async def test_capture_confirmed_by_new_thumbnail(admin, app, blink):
    await setup(admin, app)
    async with db.session() as s:
        await cameras.check_all(s, app.state.registry)

    def snapped(eid):
        blink.set_attr(eid, thumbnail=thumb(TS1 + 3600))
        blink.images[eid] = jpeg(1280, 720, b"z")

    blink.on_trigger = snapped
    assert (await admin.post("/api/cameras/back/capture")).status_code == 202
    assert await asyncio.wait_for(cameras._capturing["camera.outside_back"], 30) == "confirmed"
    back = by_key((await admin.get("/api/cameras/current")).json())["back"]
    assert back["capture"]["status"] == "confirmed" and back["capture"]["message"] == "Capture confirmed."
    assert back["capture"]["confirmed_at"]
    assert back["image"]["thumbnail_at"].startswith(datetime.fromtimestamp(TS1 + 3600, UTC).isoformat()[:19])
    assert back["image"]["time_source"] == "thumbnail" and back["image"]["taken_at"] == back["image"]["thumbnail_at"]
    r = await admin.get("/api/cameras/back/image")
    assert r.content == blink.images["camera.outside_back"]
    assert "no-cache" in r.headers["cache-control"]


async def test_timed_out_request_is_still_confirmed_by_the_new_image(admin, app, blink):
    """Lukas, 2026-12-15: the request timed out but the camera took the picture and HA showed it."""
    await setup(admin, app)
    async with db.session() as s:
        await cameras.check_all(s, app.state.registry)

    def snapped(eid):  # the picture arrives, but the thumbnail time does not change
        blink.images[eid] = jpeg(1280, 720, b"n")

    blink.on_trigger = snapped
    blink.trigger_response = httpx.ReadTimeout("slow")
    assert (await admin.post("/api/cameras/front/capture")).status_code == 202
    assert await asyncio.wait_for(cameras._capturing["camera.outside_front"], 30) == "confirmed"
    front = by_key((await admin.get("/api/cameras/current")).json())["front"]
    assert front["capture"]["status"] == "confirmed"
    assert "did not answer" in front["capture"]["detail"]
    assert front["image"]["time_source"] == "received"  # no claim about when it was taken
    assert front["image"]["taken_at"] == front["image"]["changed_at"]
    assert (await admin.get(f"/api/cameras/front/image?v={front['image']['version']}")).content == blink.images["camera.outside_front"]
    assert len(blink.calls) == 1


async def test_timeout_phase_is_shown_while_checking(admin, app, blink, monkeypatch):
    await setup(admin, app)
    blink.trigger_response = httpx.ReadTimeout("slow")
    assert (await admin.post("/api/cameras/front/capture")).status_code == 202
    await asyncio.sleep(0.5)
    front = by_key((await admin.get("/api/cameras/current")).json())["front"]
    assert front["capture"]["status"] == "timed_out_checking" and front["capture"]["pending"] is True
    assert front["capture"]["message"] == "Request timed out — checking for new image…"
    await asyncio.wait_for(cameras._capturing["camera.outside_front"], 30)


async def test_rejected_request(admin, app, blink):
    await setup(admin, app)
    blink.trigger_response = 400
    assert (await admin.post("/api/cameras/front/capture")).status_code == 202
    assert await asyncio.wait_for(cameras._capturing["camera.outside_front"], 30) == "rejected"
    front = by_key((await admin.get("/api/cameras/current")).json())["front"]
    assert front["capture"]["message"] == "Capture request rejected." and "Blink refused" in front["capture"]["detail"]
    assert len(blink.calls) == 1


async def test_periodic_refresh_finds_images_taken_elsewhere(admin, app, blink):
    """A picture taken in the Blink app or HA: same thumbnail time, new bytes; found without waking a camera."""
    await setup(admin, app)
    async with db.session() as s:
        await cameras.check_all(s, app.state.registry)
        blink.images["camera.outside_front_door"] = jpeg(960, 960, b"q")
        assert await cameras.check_all(s, app.state.registry) == 0  # event path: same thumbnail, no download
        assert await cameras.check_all(s, app.state.registry, force=True) == 1  # the 60 s refresh
    door = by_key((await admin.get("/api/cameras/current")).json())["front_door"]
    assert door["image"]["time_source"] == "received"
    assert (await admin.get("/api/cameras/front_door/image")).content == blink.images["camera.outside_front_door"]
    assert blink.calls == []  # never a trigger


async def test_capture_roles_and_disabled(admin, app, blink, make_client):
    await setup(admin, app)
    r = await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "family-pass-1",
                                             "role": "viewer"})
    kid = await make_client("kid", "family-pass-1")
    assert (await kid.get("/api/cameras/current")).status_code == 200
    assert (await kid.post("/api/cameras/front/capture")).status_code == 403
    await admin.put("/api/modules/cameras/settings", json={"view_role": "member"})
    assert (await kid.get("/api/cameras/current")).status_code == 403
    await admin.put("/api/modules/cameras/settings", json={"capture_enabled": False})
    assert (await admin.post("/api/cameras/front/capture")).status_code == 403
    assert blink.calls == []


async def test_capture_all_is_sequential(admin, app, blink):
    await setup(admin, app, capture_timeout_seconds=15)
    order = []

    def snapped(eid):
        order.append(eid)
        assert list(cameras._capturing) == [eid]  # the previous camera's check has finished
        blink.set_attr(eid, thumbnail=thumb(TS1 + 99))
        blink.images[eid] = jpeg(640, 360, eid.encode())

    blink.on_trigger = snapped
    r = await admin.post("/api/cameras/capture-all")
    assert r.status_code == 202, r.text
    assert r.json()["queued"] == ["front", "back", "front_door"]
    assert (await admin.post("/api/cameras/capture-all")).status_code == 409
    await asyncio.wait_for(cameras._capture_all["all"], 60)
    assert order == ["camera.outside_front", "camera.outside_back", "camera.outside_front_door"]


async def test_positions_and_alerts(admin, app, blink):
    await setup(admin, app)
    r = await admin.put("/api/cameras/positions", json={"positions": {"front": {"x": 10, "y": 50}}})
    assert r.status_code == 200, r.text
    assert by_key((await admin.get("/api/cameras/current")).json())["front"]["floorplan"] == {"x": 10.0, "y": 50.0}
    assert (await admin.put("/api/cameras/positions", json={"positions": {"nope": None}})).status_code == 404
    async with db.session() as s:
        conds = await cameras.alert_conditions(s, app.state.registry)
    assert [c.key for c in conds] == ["cameras:battery:front"]
    blink.set_attr(SYNC, status="offline")
    await poll(app)
    async with db.session() as s:
        conds = await cameras.alert_conditions(s, app.state.registry)
    assert "cameras:sync_module" in [c.key for c in conds]


async def test_settings_validation(admin):
    r = await admin.put("/api/modules/cameras/settings", json={"cameras": [{"key": "x", "entity_id": "sensor.x", "name": "X"}]})
    assert r.status_code == 422
    r = await admin.put("/api/modules/cameras/settings", json={"sync_module": "switch.x"})
    assert r.status_code == 422


async def test_home_assistant_down_keeps_last_image(admin, app, blink):
    await setup(admin, app)
    async with db.session() as s:
        await cameras.check_all(s, app.state.registry)
    blink.status = 502
    r = await admin.get("/api/cameras/front/image")
    assert r.status_code == 200
    async with db.session() as s:
        row = await s.get(CameraSnapshot, "camera.outside_front")
        assert row.data is not None
