"""Email reports: Mailgun client, schedules, retries, report content and the API. No test calls Mailgun."""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import insert, select

from rvcc.adapters import AdapterError, mailgun
from rvcc.db import db
from rvcc.modules import email_reports as er
from rvcc.modules.compass.models import CompassEvent, CompassOpenValve, CompassSample
from rvcc.modules.control_center.models import Alert
from rvcc.modules.email_reports import data, render, schedule
from rvcc.modules.email_reports.models import EmailMessage
from rvcc.modules.network.tracking.models import CoverageHourly, WanHourly
from rvcc.modules.propane.models import PropaneSample
from rvcc.modules.reservations.models import Stay
from rvcc.modules.tbb_power.models import TBBSample
from rvcc.modules.trips.models import TripStop

TZ = ZoneInfo("America/Chicago")
SETTINGS = {"api_key": "key-secret-1", "from_address": "rv@example.com", "domain": "mg.example.com",
            "recipients": ["a@example.com", "b@example.com"]}
MONDAY = datetime(2026, 12, 21, 8, 0, tzinfo=TZ)


@pytest.fixture
def outbox(monkeypatch):
    """Replaces Mailgun. Put an exception in `fail` to make sending fail."""
    class Box(list):
        fail: Exception | None = None

    box = Box()

    async def send(**kw):
        if box.fail:
            raise box.fail
        box.append(kw)
        return f"<{len(box)}@mg.example.com>"

    monkeypatch.setattr(mailgun, "send", send)
    return box


async def setup(admin, **extra):
    r = await admin.put("/api/modules/email_reports/settings", json=SETTINGS | extra)
    assert r.status_code == 200, r.text
    return r.json()


async def tick(app, now):
    async with db.session() as s:
        await er.tick(s, app.state.registry, now)


async def stored() -> list[EmailMessage]:
    async with db.session() as s:
        return list((await s.execute(select(EmailMessage).order_by(EmailMessage.created_at))).scalars())


async def add(*rows):
    async with db.session() as s:
        s.add_all(rows)
        await s.commit()


def stay(arrival: date, departure: date, **kw) -> Stay:
    return Stay(id=uuid.uuid4(), name=kw.pop("name", "Pine Lake"), arrival_date=arrival, departure_date=departure,
                timezone="America/Chicago", hookups=["Power"], notes="", extra={},
                created_at=datetime(2026, 12, 1, tzinfo=UTC), check_out_time=time(11), **kw)


# ---- Mailgun client ------------------------------------------------------------------------------------------
def _transport(status=200, body=None, seen=None):
    def handle(req: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(req)
        return httpx.Response(status, json=body if body is not None else {"id": "<1@x>", "message": "Queued. Thank you."})
    return httpx.MockTransport(handle)


def _args(**kw):
    return dict(api_key="k", domain="mg.example.com", region="us", sender="RV <rv@example.com>", to=["a@example.com", "b@example.com"],
                subject="Hi", html="<p>x</p>", text="x") | kw


async def test_mailgun_request():
    seen = []
    assert await mailgun.send(**_args(region="eu", transport=_transport(seen=seen))) == "<1@x>"
    req = seen[0]
    assert str(req.url) == "https://api.eu.mailgun.net/v3/mg.example.com/messages"
    assert req.headers["authorization"].startswith("Basic ")
    form = parse_qs(req.content.decode())
    assert form["to"] == ["a@example.com", "b@example.com"]
    assert form["o:tracking"] == ["no"]


@pytest.mark.parametrize("status,rejected", [(400, True), (401, True), (403, True), (404, True), (429, False), (500, False)])
async def test_mailgun_errors(status, rejected):
    with pytest.raises(AdapterError) as e:
        await mailgun.send(**_args(transport=_transport(status, {"message": "no"})))
    assert isinstance(e.value, mailgun.MailRejected) is rejected


async def test_mailgun_offline_is_temporary():
    def down(_):
        raise httpx.ConnectError("no route")

    with pytest.raises(AdapterError) as e:
        await mailgun.send(**_args(transport=httpx.MockTransport(down)))
    assert not isinstance(e.value, mailgun.MailRejected)


# ---- schedule ------------------------------------------------------------------------------------------------
def test_weekly_times():
    f = schedule.last_weekly
    assert f(MONDAY, "monday", "08:00", TZ) == MONDAY
    assert f(MONDAY - timedelta(minutes=1), "monday", "08:00", TZ) == MONDAY - timedelta(days=7)
    assert f(MONDAY + timedelta(days=6), "monday", "08:00", TZ) == MONDAY
    assert schedule.next_weekly(MONDAY, "monday", "08:00", TZ) == MONDAY + timedelta(days=7)
    a, b = schedule.week_before(MONDAY, TZ)
    assert (a, b) == (datetime(2026, 12, 14, tzinfo=TZ), datetime(2026, 12, 21, tzinfo=TZ))


def test_weekly_keeps_local_time_across_dst():
    now = datetime(2026, 11, 3, 12, tzinfo=TZ)  # clocks went back on November 1
    due = schedule.last_weekly(now, "monday", "08:00", TZ)
    assert (due.hour, due.date()) == (8, date(2026, 11, 2))
    a, b = schedule.week_before(due, TZ)
    assert (b.astimezone(UTC) - a.astimezone(UTC)) == timedelta(days=7, hours=1)


def test_due_window_and_backoff():
    on = MONDAY - timedelta(days=1)
    assert schedule.is_due(MONDAY, MONDAY, on)
    assert not schedule.is_due(MONDAY, MONDAY + timedelta(hours=49), on)
    assert not schedule.is_due(MONDAY, MONDAY + timedelta(hours=1), MONDAY + timedelta(minutes=1))
    assert [schedule.retry_delay(n).total_seconds() / 60 for n in (1, 2, 5, 6, 50)] == [5, 10, 80, 120, 120]


async def test_weekly_is_sent_once(admin, app, outbox):
    await setup(admin)
    await tick(app, MONDAY - timedelta(hours=1))
    assert not outbox
    for m in (0, 1, 5):
        await tick(app, MONDAY + timedelta(minutes=m))
    assert len(outbox) == 1
    assert outbox[0]["subject"] == "RV weekly report: Dec 14 – 20, 2026"
    assert outbox[0]["domain"] == "mg.example.com" and outbox[0]["to"] == SETTINGS["recipients"]
    await tick(app, MONDAY + timedelta(days=7))
    assert len(outbox) == 2


async def test_turning_on_or_moving_the_day_never_sends_an_old_report(admin, app, outbox):
    await setup(admin)
    await tick(app, MONDAY + timedelta(hours=3))  # first run is after this week's due time
    await setup(admin, weekly_day="sunday")
    await tick(app, MONDAY + timedelta(hours=4))
    assert not outbox and not await stored()


async def test_nothing_happens_until_set_up(admin, app, outbox):
    await tick(app, MONDAY)
    assert not await stored()
    r = await admin.post("/api/email-reports/send", json={"kind": "test"})
    assert r.status_code == 409 and "Mailgun sending key" in r.json()["detail"]["message"]


async def test_offline_retries_then_sends_the_same_report(admin, app, outbox):
    await setup(admin)
    await tick(app, MONDAY - timedelta(hours=1))
    outbox.fail = AdapterError("Mailgun not reachable")
    await tick(app, MONDAY)
    await tick(app, MONDAY + timedelta(minutes=2))  # too soon: not tried again
    [m] = await stored()
    assert (m.status, m.attempts) == ("queued", 1)
    outbox.fail = None
    await tick(app, MONDAY + timedelta(minutes=6))
    [m2] = await stored()
    assert (m2.status, m2.attempts, m2.last_error) == ("sent", 2, None)
    assert outbox[0]["html"] == m.html


async def test_gives_up_after_three_days(admin, app, outbox):
    await setup(admin)
    await tick(app, MONDAY - timedelta(hours=1))
    outbox.fail = AdapterError("Mailgun not reachable")
    await tick(app, MONDAY)
    await tick(app, MONDAY + timedelta(days=3))
    [m] = await stored()
    assert m.status == "failed"


async def test_rejected_fails_at_once_alerts_and_can_be_sent_again(admin, app, outbox):
    await setup(admin)
    await tick(app, MONDAY - timedelta(hours=1))
    outbox.fail = mailgun.MailRejected("Mailgun did not accept the API key")
    await tick(app, MONDAY)
    [m] = await stored()
    assert m.status == "failed"
    async with db.session() as s:
        [c] = await er.alert_conditions(s, app.state.registry)
    assert c.severity == "info" and "API key" in c.detail
    mod = next(x for x in (await admin.get("/api/modules")).json() if x["id"] == "email_reports")
    assert mod["health"] == "error"
    outbox.fail = None
    r = await admin.post(f"/api/email-reports/messages/{m.id}/retry")
    assert r.json()["status"] == "sent" and len(outbox) == 1
    assert (await admin.post(f"/api/email-reports/messages/{m.id}/retry")).status_code == 409
    async with db.session() as s:
        assert await er.alert_conditions(s, app.state.registry) == []


# ---- stay report -----------------------------------------------------------------------------------------------
async def test_stay_report_goes_out_at_check_out(admin, app, outbox):
    await setup(admin, weekly_enabled=False)
    out = datetime(2026, 12, 18, 11, tzinfo=TZ)
    st = stay(date(2026, 12, 15), date(2026, 12, 18))
    cancelled = stay(date(2026, 12, 16), date(2026, 12, 18), name="Cancelled", cancelled_at=out)
    await add(st, cancelled)
    await tick(app, out - timedelta(minutes=1))
    assert not outbox
    await tick(app, out)
    await tick(app, out + timedelta(minutes=1))
    assert [m["subject"] for m in outbox] == ["Stay report: Pine Lake"]
    async with db.session() as s:  # stayed longer after all: a new report on the new day
        (await s.get(Stay, st.id)).departure_date = date(2026, 12, 19)
        await s.commit()
    await tick(app, out + timedelta(hours=1))
    assert len(outbox) == 1
    await tick(app, out + timedelta(days=1))
    assert len(outbox) == 2


async def test_stay_entered_afterwards_is_not_mailed(admin, app, outbox):
    await setup(admin, weekly_enabled=False)
    out = datetime(2026, 12, 18, 11, tzinfo=TZ)
    await tick(app, out - timedelta(days=1))
    st = stay(date(2026, 12, 15), date(2026, 12, 18))
    st.created_at = out + timedelta(hours=2)
    await add(st)
    await tick(app, out + timedelta(hours=3))
    assert not outbox


async def test_stay_window_uses_the_gps_when_linked(app):
    st = stay(date(2026, 12, 15), date(2026, 12, 18))
    arrived, left = datetime(2026, 12, 15, 13, 10, tzinfo=TZ), datetime(2026, 12, 18, 9, 40, tzinfo=TZ)
    await add(st)
    now = datetime(2026, 12, 18, 11, tzinfo=TZ)
    async with db.session() as s:
        assert await data.stay_window(s, st, now, True) == (datetime(2026, 12, 15, 14, tzinfo=TZ), now)  # check-in/out
        s.add(TripStop(name="Pine Lake", latitude=30, longitude=-97, arrived_at=arrived, departed_at=left, stay_id=st.id,
                       source="auto", address={}, notes="", extra={}))
        await s.commit()
        assert await data.stay_window(s, st, now, True) == (arrived, left)
        assert await data.stay_window(s, st, now, False) == (datetime(2026, 12, 15, 14, tzinfo=TZ), now)


# ---- content -----------------------------------------------------------------------------------------------------
async def _enable(admin, *ids):
    for i in ids:
        await admin.post(f"/api/modules/{i}/enable")


async def test_weekly_content(admin, app):
    await _enable(admin, "homeassistant", "tbb_power", "propane", "compass", "network")
    reg = app.state.registry
    start, end = schedule.week_before(MONDAY, TZ)
    u = start.astimezone(UTC)
    rows = [stay(date(2026, 12, 13), date(2026, 12, 17), name="Tom & Jerry's <RV>"),
            stay(date(2026, 12, 24), date(2026, 12, 27), name="Next Camp"),
            CompassSample(device_key="black", at=u, value=66.0, source="live")]
    for h in range(7 * 24):
        rows.append(CoverageHourly(router_id="main", hour=u + timedelta(hours=h), covered_s=3600))
        rows.append(WanHourly(router_id="main", interface="eth0", hour=u + timedelta(hours=h), rx_bytes=10**9, tx_bytes=0,
                              seconds=3600, max_rx_bps=0, max_tx_bps=0))
    noon = u + timedelta(hours=12)
    for m in range(0, 121):  # 600 W for two hours on the first day = 1.2 kWh
        rows.append(TBBSample(device_key="solar", at=noon + timedelta(minutes=m), values={"output_power": 600, "battery_voltage": 13.1},
                              units={"output_power": "W"}, source="live"))
    # After a gap of a day the next sample must not add energy for the time in between.
    rows.append(TBBSample(device_key="solar", at=noon + timedelta(days=1), values={"output_power": 600}, units={"output_power": "W"}, source="live"))
    for sev, n in (("warning", 2), ("info", 1)):
        rows += [Alert(id=uuid.uuid4(), key=f"k-{sev}", severity=sev, title=f"{sev} alert", detail="", module="alerts",
                       raised_at=noon + timedelta(hours=i), cleared_at=noon + timedelta(hours=i + 1)) for i in range(n)]
    key = er_propane_key(reg)
    for h in range(0, 7 * 24, 2):
        rows.append(PropaneSample(tank_key=key, at=u + timedelta(hours=h), percent=80 - h * 0.1, lb=0, source="live"))
    await add(*rows)

    r = await data.weekly(reg, start, end, TZ, MONDAY)
    by = {s.title: s for s in r.sections}
    assert by["Where we were"].rows == [("Tom & Jerry's <RV>", "Dec 13 – 17, 2026")]
    assert dict(by["Internet"].rows)["Total"].startswith("168 GB")
    assert [b.text for b in by["Internet"].bars] == ["24.0 GB"] * 7
    assert by["Solar"].highlight == ("Solar produced", "1.2 kWh")
    assert [b.text for b in by["Solar"].bars][:3] == ["1.2 kWh", "no data", "no data"]
    assert 4.5 < float(by["Propane"].highlight[1].split()[0]) < 5.5  # about 16.6% of a 30 lb tank
    assert by["Alerts"].items == ["warning alert (2 times)"]
    assert by["Coming up"].rows == [("Next Camp", "Dec 24 – 27, 2026 (3 nights)")]

    page, plain = render.html(r), render.text(r)
    assert "Tom &amp; Jerry&#x27;s &lt;RV&gt;" in page and "<RV>" not in page
    assert "Tom & Jerry's <RV>" in plain and "168 GB" in plain


def er_propane_key(reg) -> str:
    from rvcc.modules import propane

    return propane.settings_from(reg).active_tanks()[0].key


async def test_nothing_measured_is_left_out_not_zero(admin, app):
    await _enable(admin, "homeassistant", "tbb_power", "propane", "compass", "network")
    start, end = schedule.week_before(MONDAY, TZ)
    r = await data.weekly(app.state.registry, start, end, TZ, MONDAY)
    assert {s.title for s in r.sections} <= {"Alerts"}


async def test_a_broken_section_does_not_cost_the_report(app, monkeypatch):
    async def broken(_):
        raise RuntimeError("boom")

    async def fine(_):
        return render.Section("Fine", [("a", "b")])

    got = await data.collect((broken, fine), app.state.registry, MONDAY - timedelta(days=1), MONDAY, TZ, MONDAY)
    assert [s.title for s in got] == ["Fine"]


async def test_tank_events_and_levels(admin, app):
    await _enable(admin, "homeassistant", "compass")
    from rvcc.modules import compass

    s = compass.settings_from(app.state.registry)
    d = next(x for x in s.devices if x.kind == "holding_tank" and x.tank_type == "black")
    at = MONDAY - timedelta(days=2)
    ev = dict(device_key=d.key, kind="dump", source="manual", note="", created_at=at)
    await add(CompassSample(device_key=d.key, at=at, value=33.0, source="live"), CompassEvent(at=at, dismissed=False, **ev),
              CompassEvent(at=at + timedelta(hours=5), dismissed=True, **ev))
    async with db.session() as session:
        sec = await data.tanks(data.Ctx(session, app.state.registry, MONDAY - timedelta(days=7), MONDAY, TZ, MONDAY))
        await session.execute(insert(CompassOpenValve).values(device_key=d.key, opened_at=at))
        opened = await data.tanks(data.Ctx(session, app.state.registry, MONDAY - timedelta(days=7), MONDAY, TZ, MONDAY))
    assert sec.rows == [(d.name, "33%")]
    assert opened.rows == [(d.name, "33%, valve left open")]
    assert sec.items == [f"{d.name} dumped Sat 8:00 AM"]


# ---- API and settings --------------------------------------------------------------------------------------------
async def test_key_is_never_returned(admin, app, outbox):
    body = await setup(admin)
    assert "key-secret-1" not in str(body)
    await setup(admin, api_key="********", from_name="Camper")  # the mask keeps the stored key
    r = await admin.post("/api/email-reports/send", json={"kind": "test"})
    assert r.json()["status"] == "sent" and "key-secret-1" not in r.text
    assert outbox[0]["api_key"] == "key-secret-1" and outbox[0]["sender"] == "Camper <rv@example.com>"
    assert "key-secret-1" not in (await admin.get("/api/email-reports/status")).text


async def test_domain_defaults_to_the_sender(admin, outbox):
    await setup(admin, domain="")
    await admin.post("/api/email-reports/send", json={"kind": "test"})
    assert outbox[0]["domain"] == "example.com"


@pytest.mark.parametrize("bad", [{"recipients": ["nope"]}, {"recipients": ["a@b.com\nBcc: x@y.com"]}, {"from_address": "x"},
                                 {"domain": "https://mg.example.com/"}, {"weekly_time": "8"}])
async def test_bad_settings_are_refused(admin, bad):
    assert (await admin.put("/api/modules/email_reports/settings", json=SETTINGS | bad)).status_code == 422


async def test_preview_send_and_history(admin, app, outbox):
    await setup(admin)
    today = datetime.now(TZ).date()
    st = stay(today - timedelta(days=2), today + timedelta(days=2))
    await add(st)
    p = (await admin.get("/api/email-reports/preview", params={"kind": "stay", "stay_id": str(st.id)})).json()
    assert p["subject"] == "Stay report: Pine Lake" and "so far" in p["html"]
    assert not await stored()
    assert (await admin.get("/api/email-reports/preview")).status_code == 200
    assert (await admin.get("/api/email-reports/preview", params={"kind": "stay"})).status_code == 404
    r = (await admin.post("/api/email-reports/send", json={"kind": "stay", "stay_id": str(st.id)})).json()
    items = (await admin.get("/api/email-reports/messages")).json()["items"]
    assert [i["id"] for i in items] == [r["id"]] and items[0]["scheduled"] is False
    assert "Pine Lake" in (await admin.get(f"/api/email-reports/messages/{r['id']}")).json()["html"]
    s = (await admin.get("/api/email-reports/status")).json()
    assert s["missing"] == [] and s["stay"]["next"]["name"] == "Pine Lake"


async def test_roles(admin, make_client, outbox):
    await setup(admin)
    for name, role in (("mem", "member"), ("grown", "adult")):
        r = await admin.post("/api/users", json={"username": name, "display_name": name, "password": "password-1", "role": role})
        assert r.status_code == 201, r.text
    mem, grown = await make_client("mem", "password-1"), await make_client("grown", "password-1")
    assert (await mem.get("/api/email-reports/messages")).status_code == 403
    assert (await grown.get("/api/email-reports/messages")).status_code == 200
    assert (await grown.post("/api/email-reports/send", json={"kind": "test"})).status_code == 403


async def test_disabled_and_enabled_again_keeps_everything(admin, app, outbox):
    await setup(admin)
    await admin.post("/api/email-reports/send", json={"kind": "test"})
    await admin.post("/api/modules/email_reports/disable")
    assert (await admin.get("/api/email-reports/messages")).status_code == 403
    await admin.post("/api/modules/email_reports/enable")
    assert len((await admin.get("/api/email-reports/messages")).json()["items"]) == 1
    assert (await admin.get("/api/email-reports/status")).json()["missing"] == []
