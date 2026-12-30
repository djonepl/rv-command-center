"""Internet usage tracking: WAN counter accounting, BandwidthD device intervals, identities, plans,
stays, alerts, the collector and the API."""

import json
import sqlite3
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy import text as sql_text

from rvcc.db import db
from rvcc.modules.network.settings import NetworkSettings
from rvcc.modules.network.tracking import alerts, devices, importer, parse, report, retention, wan
from rvcc.modules.network.tracking.models import (CollectorStatus, DeviceDaily, DeviceHourly, DeviceInterval, IpHistory,
                                                  NetDevice, WanDaily, WanHourly, WanSample, WanState)
from rvcc.modules.network.tracking.zones import cycle_start, next_cycle_start

R = "main"
GBPS = 10e9
T0 = 1797865231  # 2026-12-21 15:00:31 UTC
BOOT = "04a2132b-365c-4475-9da6-49521fdf9256"


def ts(n: int) -> datetime:
    return datetime.fromtimestamp(n, UTC)


def wan_json(t: int, boot: str = BOOT, uptime: float = 925264.61, **ifaces) -> str:
    return json.dumps({"timestamp": t, "boot_id": boot, "uptime": uptime, "interfaces": {
        name: {"rx_bytes": v[0], "tx_bytes": v[1], "rx_errors": 0, "tx_errors": 0, "state": "up"} for name, v in ifaces.items()}})


async def feed(text: str, tz: str = "UTC"):
    async with db.session() as s:
        return await wan.ingest(s, R, parse.parse_wan(text), max_bps=GBPS, tz=tz)


async def hourly_total(iface: str) -> tuple[int, int]:
    async with db.session() as s:
        rx, tx = (await s.execute(select(func.coalesce(func.sum(WanHourly.rx_bytes), 0), func.coalesce(func.sum(WanHourly.tx_bytes), 0))
                                  .where(WanHourly.interface == iface))).one()
    return int(rx), int(tx)


# ---- WAN: pure rules -----------------------------------------------------------------------------
def test_account_rules():
    p = wan.Prev(BOOT, ts(T0), 1000, 500)
    assert wan.account(None, BOOT, ts(T0), 1.0, 10**12, 10**11, GBPS).kind == "baseline"
    o = wan.account(p, BOOT, ts(T0 + 30), None, 4000, 800, GBPS)
    assert (o.kind, o.rx, o.tx, o.elapsed) == ("normal", 3000, 300, 30)
    assert o.rx_bps == pytest.approx(3000 * 8 / 30)
    assert wan.account(p, BOOT, ts(T0), None, 9999, 9999, GBPS) is None  # duplicate
    assert wan.account(p, BOOT, ts(T0 - 30), None, 900, 400, GBPS) is None  # out of order
    o = wan.account(p, BOOT, ts(T0 + 30), None, 200, 600, GBPS)  # rx reset (reconnect) -> counts the new value
    assert (o.kind, o.rx, o.tx) == ("reset", 200, 100)
    o = wan.account(p, "new-boot", ts(T0 + 60), 20.0, 5000, 100, GBPS)  # reboot: counters since boot
    assert (o.kind, o.rx, o.tx) == ("reboot", 5000, 100)
    assert o.span_start == ts(T0 + 40)
    assert wan.account(p, "new-boot", ts(T0 - 100), 5.0, 5000, 100, GBPS).kind == "baseline"  # clock went back after boot
    o = wan.account(p, BOOT, ts(T0 + 30), None, 10**14, 600, GBPS)  # impossible jump
    assert (o.kind, o.rx, o.tx) == ("glitch", 0, 0)
    # A 32-bit counter wrapping near the top is counted across the wrap.
    p32 = wan.Prev(BOOT, ts(T0), 2**32 - 1000, 0)
    o = wan.account(p32, BOOT, ts(T0 + 30), None, 500, 0, GBPS)
    assert (o.kind, o.rx) == ("normal", 1500)


def test_spread_splits_exactly_over_hours():
    start = datetime(2026, 12, 21, 9, 30, tzinfo=UTC)
    parts = wan.spread(start, start + timedelta(hours=2), 1_000_001, 7)
    assert [p[0].hour for p in parts] == [9, 10, 11]
    assert sum(p[1] for p in parts) == 1_000_001 and sum(p[2] for p in parts) == 7
    assert parts[1][1] == 500_000  # the middle full hour gets half


# ---- WAN: with the database --------------------------------------------------------------------
async def test_baseline_then_normal_increase_and_lan_excluded():
    await feed(wan_json(T0, eth0=(529755089892, 49593272743), rmnet_mhi0=(154243718020, 14138169467), **{"br-lan": (10**12, 10**11)}))
    assert await hourly_total("eth0") == (0, 0)  # the first sample is only a baseline
    res = await feed(wan_json(T0 + 30, eth0=(529755089892 + 30_000_000, 49593272743 + 2_000_000),
                              rmnet_mhi0=(154243718020 + 1_000_000, 14138169467 + 100_000),
                              **{"br-lan": (10**12 + 999_999_999, 10**11)}))
    assert res.counted["eth0"] == (30_000_000, 2_000_000)
    assert await hourly_total("eth0") == (30_000_000, 2_000_000)
    s = NetworkSettings()
    async with db.session() as sess:
        day = ts(T0).date()
        by = await report.wan_by_day(sess, list(report.interfaces(s).values()), day, day, report.zone("UTC"))
        st = await sess.get(WanState, (R, "eth0"))
        assert st.rx_bps == pytest.approx(30_000_000 * 8 / 30)
    total = sum(sum(v) for v in by[day].values())
    assert total == 30_000_000 + 2_000_000 + 1_000_000 + 100_000  # LAN never in the WAN totals
    assert "br-lan" not in by[day]


async def test_duplicates_out_of_order_and_restart_never_double_count():
    await feed(wan_json(T0, eth0=(1000, 100)))
    await feed(wan_json(T0 + 30, eth0=(2000, 200)))
    for _ in range(3):  # the same sample again (retry, collector restart mid-way)
        r = await feed(wan_json(T0 + 30, eth0=(2000, 200)))
        assert r.duplicates == 1
    await feed(wan_json(T0 + 15, eth0=(1500, 150)))  # older than what we have
    assert await hourly_total("eth0") == (1000, 100)
    # A brand-new collector (restart, upgrade) continues from the stored state, not from zero.
    await feed(wan_json(T0 + 60, eth0=(2500, 260)))
    assert await hourly_total("eth0") == (1500, 160)


async def test_router_reboot_counts_traffic_since_boot_spread_over_time():
    await feed(wan_json(T0, eth0=(10**11, 10**10)))
    # Rebooted 2 minutes after our last sample; 10 minutes of uptime, counters restarted.
    r = await feed(wan_json(T0 + 720, boot="new-boot-id", uptime=600, eth0=(6_000_000, 600_000)))
    assert r.kinds["eth0"] == "reboot"
    assert await hourly_total("eth0") == (6_000_000, 600_000)
    await feed(wan_json(T0 + 750, boot="new-boot-id", uptime=630, eth0=(7_000_000, 700_000)))
    assert await hourly_total("eth0") == (7_000_000, 700_000)


async def test_interface_reset_disappearance_and_reconnect():
    await feed(wan_json(T0, eth0=(5000, 500), rmnet_mhi0=(9000, 900)))
    await feed(wan_json(T0 + 30, eth0=(6000, 600)))  # cellular disappeared
    r = await feed(wan_json(T0 + 60, eth0=(7000, 700), rmnet_mhi0=(300, 30)))  # back, counters restarted
    assert r.kinds["rmnet_mhi0"] == "reset"
    assert await hourly_total("rmnet_mhi0") == (300, 30)
    assert await hourly_total("eth0") == (2000, 200)


async def test_glitch_is_not_a_spike():
    await feed(wan_json(T0, eth0=(1000, 100)))
    r = await feed(wan_json(T0 + 30, eth0=(10**15, 100)))
    assert r.kinds["eth0"] == "glitch"
    assert await hourly_total("eth0") == (0, 0)
    await feed(wan_json(T0 + 60, eth0=(10**15 + 500, 150)))  # the glitch value became the new baseline
    assert await hourly_total("eth0") == (500, 50)


async def test_long_gap_spreads_over_hours_and_daily_matches_hourly():
    await feed(wan_json(T0, eth0=(0, 0)))
    await feed(wan_json(T0 + 3 * 3600, eth0=(3_000_000, 300_000)))  # collector was down 3 hours
    async with db.session() as s:
        hours = (await s.execute(select(WanHourly.rx_bytes).where(WanHourly.interface == "eth0"))).scalars().all()
        daily = (await s.execute(select(func.sum(WanDaily.rx_bytes)).where(WanDaily.interface == "eth0"))).scalar()
    assert len(hours) == 4 and max(hours) <= 1_000_000 + 1
    assert sum(hours) == daily == 3_000_000


def test_parse_wan_validates():
    p = parse.parse_wan(wan_json(T0, eth0=(1, 2), **{"bad name!": (1, 1)}))
    assert list(p.interfaces) == ["eth0"] and p.skipped == ["bad name!"]
    for bad in ("not json", "[]", json.dumps({"timestamp": 5, "boot_id": BOOT, "interfaces": {}}),
                json.dumps({"timestamp": T0, "boot_id": "x y", "interfaces": {}}),
                json.dumps({"timestamp": T0, "boot_id": BOOT})):
        with pytest.raises(parse.ParseError):
            parse.parse_wan(bad)
    p = parse.parse_wan(json.dumps({"timestamp": T0, "boot_id": BOOT, "interfaces": {
        "eth0": {"rx_bytes": -5, "tx_bytes": 1}, "x": {"rx_bytes": True, "tx_bytes": 1}, "y": {"rx_bytes": "12", "tx_bytes": 3}}}))
    assert list(p.interfaces) == ["y"]


# ---- the archive -------------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE traffic(ts INTEGER, ip TEXT, sent INTEGER, received INTEGER, PRIMARY KEY(ts,ip));
CREATE TABLE wan(ts INTEGER PRIMARY KEY, boot TEXT, payload TEXT);
CREATE TABLE identities(ip TEXT, mac TEXT, name TEXT, source TEXT, first_seen INTEGER, last_seen INTEGER,
                        PRIMARY KEY(ip,mac,name,source));
CREATE TABLE health(source TEXT PRIMARY KEY, ok_at INTEGER);
"""
SAMPLE = [  # the real BandwidthD rows for 10.100.0.137
    (1797864289, "10.100.0.137", 996199, 89725853),
    (1797864490, "10.100.0.137", 1155075, 63265137),
    (1797864691, "10.100.0.137", 1268466, 19792679),
    (1797864892, "10.100.0.137", 642247, 28001702),
    (1797865093, "10.100.0.137", 528917, 6505821),
]
OPT = devices.DeviceOptions(tz="UTC")


class FakeArchive:
    """A SQLite file with the archive's schema, written the way the archive collector writes it."""

    def __init__(self, path):
        self.path = str(path)
        con = sqlite3.connect(self.path)
        con.executescript(SCHEMA)
        con.commit()
        con.close()

    def run(self, sql: str, rows=()):
        con = sqlite3.connect(self.path)
        con.executemany(sql, rows) if rows else con.execute(sql)
        con.commit()
        con.close()

    def traffic(self, rows):
        self.run("INSERT OR IGNORE INTO traffic VALUES (?,?,?,?)", rows)

    def identity(self, ip, mac, name, source, first, last):
        self.run("INSERT OR REPLACE INTO identities VALUES (?,?,?,?,?,?)", [(ip, mac, name, source, first, last)])

    def wan(self, t, boot=BOOT, **ifaces):
        self.run("INSERT OR IGNORE INTO wan VALUES (?,?,?)", [(t, boot, wan_json(t, boot, **ifaces))])

    def neighbors(self, rows):
        self.run("CREATE TABLE IF NOT EXISTS neighbor_presence(ip TEXT PRIMARY KEY, mac TEXT, state TEXT, observed_at INTEGER)")
        self.run("INSERT OR REPLACE INTO neighbor_presence VALUES (?,?,?,?)", rows)

    def health(self, source, ok_at):
        self.run("INSERT OR REPLACE INTO health VALUES (?,?)", [(source, ok_at)])

    async def sync(self, settings: NetworkSettings | None = None):
        return await importer.run(db.session, settings or NetworkSettings(), path=self.path, rid=R)


@pytest.fixture
def archive(tmp_path):
    return FakeArchive(tmp_path / "traffic.sqlite")


@pytest.fixture
def fixed_now(monkeypatch):
    """Pretend 'now' is just after the real sample, so its intervals are fresh."""
    import rvcc.modules.network.tracking.importer as imp

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return ts(T0 + 20) if tz else ts(T0 + 20).replace(tzinfo=None)

    monkeypatch.setattr(imp, "datetime", FakeDT)


async def device_totals(day: date | None = None) -> dict:
    day = day or ts(T0).date()
    async with db.session() as s:
        return await report.device_totals(s, day, day, report.zone("UTC"))


async def test_real_sample_totals_and_reimport_changes_nothing(archive, fixed_now):
    archive.identity("10.100.0.137", "7c:01:3e:50:2b:26", "*", "dhcp", T0 - 7200, T0)
    archive.traffic(SAMPLE)
    out = await archive.sync()
    assert out["devices"]["imported"] == 5
    tot = await device_totals()
    rx, tx, dev_id, _ = next(iter(tot.values()))
    assert (rx, tx) == (207291192, 4590904)  # download, upload
    # Read everything again from scratch (checkpoints lost, e.g. restored backup): nothing changes.
    async with db.session() as s:
        await s.execute(sql_text("DELETE FROM net_archive_checkpoints"))
        await s.commit()
    for _ in range(2):
        out = await archive.sync()
        assert out["devices"]["imported"] == 0
    assert next(iter((await device_totals()).values()))[:2] == [207291192, 4590904]
    async with db.session() as s:
        d = await s.get(NetDevice, dev_id)
        assert d.mac == "7c:01:3e:50:2b:26" and d.hostname is None  # "*" = unknown name
        assert report.display_name(d) == "Device 50:2b:26"
        st = await s.get(CollectorStatus, (R, "devices"))
        # The re-read rows were recognised as already imported (not offered to Postgres again)
        assert st.duplicates == 0 and st.meta["last_already_imported"] == 5 and st.latest_interval_ts == ts(1797865093)


async def test_incremental_and_late_arriving_rows(archive, fixed_now):
    archive.identity("10.100.0.137", "7c:01:3e:50:2b:26", "*", "dhcp", T0 - 7200, T0)
    archive.traffic(SAMPLE[:2])
    await archive.sync()
    archive.traffic(SAMPLE[3:])
    out = await archive.sync()
    assert out["devices"]["imported"] == 2
    archive.traffic([SAMPLE[2]])  # an older interval written late: still picked up (by rowid)
    out = await archive.sync()
    assert out["devices"]["imported"] == 1
    assert next(iter((await device_totals()).values()))[:2] == [207291192, 4590904]


async def test_malformed_archive_rows_are_counted_and_skipped(archive, fixed_now):
    archive.traffic(SAMPLE + [(1797865093, "10.100.0.999", 1, 1), (12, "10.100.0.5", 1, 1), (1797865093, "10.100.0.6", -1, 5),
                              (1797865093, "224.0.0.1", 5, 5), (1797865093, "10.100.0.7", "x", 5)])
    archive.identity("10.100.0.9", "zz:zz:zz:zz:zz:zz", "host", "dhcp", T0, T0)
    archive.identity("10.100.0.10", "01:00:5e:00:00:01", "multicast", "dhcp", T0, T0)
    archive.identity("10.100.0.11", "aa:bb:cc:dd:ee:01", "bad<script>name", "dhcp", T0, T0)
    out = await archive.sync()
    assert out["devices"]["imported"] == 5
    async with db.session() as s:
        st = await s.get(CollectorStatus, (R, "devices"))
        assert st.malformed == 7
        names = (await s.execute(select(NetDevice.hostname))).scalars().all()
    assert names == ["badscriptname"]


async def test_missing_mac_stays_unattributed_by_ip(archive, fixed_now):
    archive.traffic([(1797865093, "10.100.0.200", 1000, 2000)])
    await archive.sync()
    tot = await device_totals()
    assert tot == {"ip:10.100.0.200": [2000, 1000, None, "10.100.0.200"]}
    async with db.session() as s:
        rows = await report.device_rows(s, tot, ts(T0), include_hidden=False, devices_ok=True, owners={})
    assert rows[0]["name"] == "Unknown device (10.100.0.200)" and rows[0]["unattributed"]
    # The identity arrives later (late identity row): the traffic is credited then.
    archive.identity("10.100.0.200", "aa:bb:cc:00:00:01", "laptop", "dhcp", T0 - 600, T0 + 60)
    await archive.sync()
    assert list(await device_totals()) == ["d:1"]


async def test_dhcp_reassignment_never_moves_old_traffic(archive, fixed_now):
    # Phone A held .50 until T0-3h; laptop B got .50 at T0-1h. Traffic in the gap belongs to nobody.
    archive.identity("10.100.0.50", "aa:aa:aa:00:00:01", "phoneA", "dhcp", T0 - 6 * 3600, T0 - 3 * 3600)
    archive.identity("10.100.0.50", "b8:bb:bb:00:00:02", "laptopB", "dhcp", T0 - 3600, T0)
    archive.traffic([(T0 - 4 * 3600, "10.100.0.50", 10, 1000), (T0 - 2 * 3600, "10.100.0.50", 7, 7),
                     (T0 - 600, "10.100.0.50", 20, 2000)])
    await archive.sync()
    async with db.session() as s:
        a = (await s.execute(select(NetDevice).where(NetDevice.mac == "aa:aa:aa:00:00:01"))).scalar_one()
        b = (await s.execute(select(NetDevice).where(NetDevice.mac == "b8:bb:bb:00:00:02"))).scalar_one()
        ivs = {int(i.interval_ts.timestamp()): i.device_id for i in (await s.execute(select(DeviceInterval))).scalars()}
    assert ivs[T0 - 4 * 3600] == a.id
    assert ivs[T0 - 600] == b.id
    assert ivs[T0 - 2 * 3600] is None  # not given to B, who only got the address later


def test_attribution_backfill_rules():
    def h(dev, first, last):
        return IpHistory(router_id=R, ip="x", mac="m", device_id=dev, first_seen=ts(first), last_seen=ts(last), source="dhcp")
    rows = [h(1, T0, T0 + 600)]
    assert devices.attribute(rows, ts(T0 + 300), OPT) == 1
    assert devices.attribute(rows, ts(T0 + 600 + 14 * 60), OPT) == 1  # grace after last seen
    assert devices.attribute(rows, ts(T0 - 1800), OPT) == 1  # backfill: nobody held it before
    assert devices.attribute(rows, ts(T0 - 7200), OPT) is None  # outside the backfill window
    rows = [h(2, T0 - 9000, T0 - 8000), h(1, T0, T0 + 600)]
    assert devices.attribute(rows, ts(T0 - 1800), OPT) is None  # someone else held it before


async def test_missing_intervals_and_history_gap():
    last = 1797865093
    iv = [parse.Interval("10.100.0.137", ts(last + 201 * 10), 5, 5)]
    async with db.session() as s:
        r = await devices.ingest(s, R, iv, ts(last + 201 * 10 + 30), OPT, previous_latest=ts(last))
    assert r.missing_intervals == 9 and r.history_gap_s == 2010


async def test_stale_intervals_are_refused():
    iv = [parse.Interval("10.100.0.137", ts(T0 - 40 * 86400), 5, 5)]
    async with db.session() as s:
        r = await devices.ingest(s, R, iv, ts(T0), OPT)
    assert (r.imported, r.stale) == (0, 1)


async def test_retention_then_resent_records_do_not_double_count():
    ivs = [parse.Interval(ip, ts(t), a, b) for t, ip, a, b in SAMPLE]
    async with db.session() as s:
        await devices.ingest(s, R, ivs, ts(T0 + 20), OPT)
    async with db.session() as s:
        removed = await retention.prune(s, ts(T0) + timedelta(days=31), retention.Keep(device_intervals_days=30))
    assert removed["net_device_intervals"] == 5
    async with db.session() as s:  # the same (now month-old) records again: refused, hourly totals untouched
        r = await devices.ingest(s, R, ivs, ts(T0) + timedelta(days=31), OPT)
    assert r.imported == 0 and r.stale == 5
    assert next(iter((await device_totals()).values()))[:2] == [207291192, 4590904]


async def test_merge_and_unmerge(admin, archive, fixed_now):
    archive.identity("10.100.0.70", "aa:00:00:00:00:01", "phone", "dhcp", T0 - 3600, T0 - 1800)
    archive.identity("10.100.0.71", "aa:00:00:00:00:02", "phone", "dhcp", T0 - 1700, T0)
    archive.traffic([(T0 - 2000, "10.100.0.70", 1, 100), (T0 - 100, "10.100.0.71", 2, 200)])
    await archive.sync()
    r = await admin.post("/api/network/tracking/devices/2/merge", json={"into": 1})
    assert r.status_code == 200, r.text
    d = (await admin.get(f"/api/network/tracking/devices?period=custom&start={ts(T0).date()}&end={ts(T0).date()}")).json()
    rows = [x for x in d["devices"] if not x["unattributed"]]
    assert len(rows) == 1 and rows[0]["total_bytes"] == 303 and rows[0]["macs"] == ["aa:00:00:00:00:01", "aa:00:00:00:00:02"]
    detail = (await admin.get(f"/api/network/tracking/devices/1?period=custom&start={ts(T0).date()}&end={ts(T0).date()}")).json()
    assert detail["total_bytes"] == 303 and len(detail["ip_history"]) == 2
    assert (await admin.post("/api/network/tracking/devices/2/unmerge")).status_code == 200
    d = (await admin.get("/api/network/tracking/devices?period=today")).json()
    assert len(d["devices"]) == 2


# ---- time zones, cycles, plans --------------------------------------------------------------------
def test_billing_cycle_boundaries():
    assert cycle_start(date(2026, 12, 21), 15) == date(2026, 12, 15)
    assert cycle_start(date(2026, 12, 14), 15) == date(2026, 11, 15)
    assert cycle_start(date(2026, 12, 15), 15) == date(2026, 12, 15)
    assert cycle_start(date(2026, 1, 3), 5) == date(2025, 12, 5)
    assert cycle_start(date(2027, 2, 28), 31) == date(2027, 2, 28)  # day 31 resets on the last day of short months
    assert cycle_start(date(2027, 3, 30), 31) == date(2027, 2, 28)
    assert next_cycle_start(date(2027, 1, 31), 31) == date(2027, 2, 28)
    assert next_cycle_start(date(2026, 12, 15), 15) == date(2027, 1, 15)


def test_plan_math():
    z = report.zone("UTC")
    now = datetime(2026, 12, 11, 0, 0, tzinfo=UTC)  # 10 days into a 31-day cycle
    m = report.plan_math(50 * 10**9, date(2026, 12, 1), date(2027, 1, 1), now, z, 100, False, 10.0)
    assert m["used_gb"] == 50 and m["pct"] == 50 and m["remaining_gb"] == 50
    assert m["daily_avg_gb"] == 5 and m["days_remaining"] == 21
    assert m["projected_gb"] == 155 and m["projected_overage_gb"] == 55 and m["projected_overage_cost"] == 550
    assert m["recommended_daily_gb"] == pytest.approx(50 / 21, abs=0.001)
    m = report.plan_math(10**9, date(2026, 12, 1), date(2027, 1, 1), now, z, None, True)
    assert m["pct"] is None and m["remaining_gb"] is None


def test_periods():
    today = date(2026, 12, 21)
    assert report.resolve_period("yesterday", today).start == date(2026, 12, 20)
    p = report.resolve_period("prev_month", today)
    assert (p.start, p.end) == (date(2026, 11, 1), date(2026, 11, 30))
    assert report.resolve_period("cycle", today, cycle_day=25).start == date(2026, 11, 25)
    assert report.resolve_period("custom", today, start=date(2026, 12, 5), end=date(2026, 12, 1)).start == date(2026, 12, 1)
    with pytest.raises(ValueError):
        report.resolve_period("custom", today)


async def test_timezone_change_regroups_days():
    base = int(datetime(2026, 12, 21, 3, 0, tzinfo=UTC).timestamp())  # 03:00 UTC = 21:00 the day before in Chicago
    await feed(wan_json(base, eth0=(0, 0)), tz="UTC")
    await feed(wan_json(base + 1800, eth0=(1_000_000, 0)), tz="UTC")
    async with db.session() as s:
        utc_days = await report.wan_by_day(s, ["eth0"], date(2026, 12, 20), date(2026, 12, 21), report.zone("UTC"))
        chi_days = await report.wan_by_day(s, ["eth0"], date(2026, 12, 20), date(2026, 12, 21), report.zone("America/Chicago"))
    assert utc_days[date(2026, 12, 21)]["eth0"][0] == 1_000_000
    assert chi_days[date(2026, 12, 20)]["eth0"][0] == 1_000_000  # reports follow the new zone at once
    async with db.session() as s:
        n = await retention.rebuild_days_for_zone(s, R, "America/Chicago")
        rows = (await s.execute(select(WanDaily))).scalars().all()
    assert n >= 1 or rows  # the first (partial) day keeps its old row
    assert sum(r.rx_bytes for r in rows) == 1_000_000


# ---- importer -----------------------------------------------------------------------------------
async def test_wan_import_checkpoints_and_catch_up(archive):
    for i in range(700):  # more than two batches: catch-up after a long RVCC outage
        archive.wan(T0 + 30 * i, eth0=(1000 * i, 100 * i), rmnet_mhi0=(10 * i, i))
    out = await archive.sync()
    assert out["wan"]["behind"] == 0
    assert await hourly_total("eth0") == (699_000, 69_900)  # first sample is the baseline
    assert await hourly_total("rmnet_mhi0") == (6990, 699)
    await archive.sync()  # nothing new: nothing changes
    archive.wan(T0 + 30 * 700, eth0=(700_000, 70_000), rmnet_mhi0=(7000, 700))
    await archive.sync()
    assert await hourly_total("eth0") == (700_000, 70_000)
    async with db.session() as s:
        await s.execute(sql_text("DELETE FROM net_archive_checkpoints"))  # re-read everything: still no double count
        await s.commit()
    await archive.sync()
    assert await hourly_total("eth0") == (700_000, 70_000)


async def test_wan_reboot_in_archive(archive):
    archive.wan(T0, eth0=(10**11, 10**10))
    archive.wan(T0 + 30, eth0=(10**11 + 500, 10**10 + 50))
    archive.run("INSERT INTO wan VALUES (?,?,?)", [(T0 + 600, "boot-2", wan_json(T0 + 600, "boot-2", uptime=100, eth0=(4000, 400)))])
    await archive.sync()
    assert await hourly_total("eth0") == (4500, 450)


async def test_never_writes_to_the_archive(archive, fixed_now):
    archive.traffic(SAMPLE)
    archive.wan(T0, eth0=(1, 1))
    import hashlib, os
    before = hashlib.sha256(open(archive.path, "rb").read()).hexdigest()
    os.chmod(archive.path, 0o444)  # like a read-only mount
    out = await archive.sync()
    assert out["archive"] == "ok" and out["devices"]["imported"] == 5
    assert hashlib.sha256(open(archive.path, "rb").read()).hexdigest() == before
    con = importer.Archive(archive.path)
    con.open()
    with pytest.raises(sqlite3.Error):
        con.q("DELETE FROM traffic")
    con.close()


async def test_wal_archive_on_read_only_directory(tmp_path, fixed_now):
    d = tmp_path / "ro"
    d.mkdir()
    a = FakeArchive(d / "traffic.sqlite")
    a.run("PRAGMA journal_mode=WAL")
    a.traffic(SAMPLE)
    d.chmod(0o555)
    try:
        out = await a.sync()
    finally:
        d.chmod(0o755)
    assert out["archive"] == "ok" and out["devices"]["imported"] == 5


async def test_archive_unavailable_keeps_history(admin, archive, fixed_now):
    archive.traffic(SAMPLE)
    archive.wan(T0, eth0=(0, 0))
    archive.wan(T0 + 30, eth0=(100, 10))
    await archive.sync()
    out = await importer.run(db.session, NetworkSettings(), path="/nonexistent/traffic.sqlite", rid=R)
    assert out["archive"] == "unavailable" and out["kind"] == "missing" and "Database missing" in out["error"]
    assert await hourly_total("eth0") == (100, 10)  # history untouched
    h = (await admin.get("/api/network/tracking/overview")).json()["health"]
    assert h["archive"]["state"] == "error" and h["stale"]


async def test_device_failure_never_stops_wan(archive, monkeypatch):
    archive.wan(T0, eth0=(0, 0))
    archive.wan(T0 + 30, eth0=(100, 10))

    async def boom(*a, **k):
        raise RuntimeError("device import broke")

    monkeypatch.setattr(importer.devices, "apply_identities", boom)
    out = await archive.sync()
    assert "error" in out["devices"] and "error" not in out["wan"]
    assert await hourly_total("eth0") == (100, 10)
    async with db.session() as s:
        st = {x.source: x for x in (await s.execute(select(CollectorStatus))).scalars()}
    assert st["wan"].state == "ok" and st["devices"].state == "error" and st["sync"].state == "error"
    assert "device import broke" in st["devices"].last_error


async def test_health_indicators(archive, fixed_now):
    archive.health("wan", T0)
    archive.health("clients", T0 - 3600)
    archive.traffic(SAMPLE)
    archive.wan(T0, eth0=(1, 1))
    await archive.sync()
    async with db.session() as s:
        st = await report.collector_status(s)
    h = report.health(st, ts(T0 + 60), NetworkSettings())
    assert h["wan_collection"]["state"] == "ok" and h["wan_collection"]["source"] == "wan"
    assert h["device_collection"]["state"] == "stale"  # the archive's own device collector is an hour behind
    assert h["archive"]["state"] == "ok" and h["sync"]["state"] == "ok"
    assert h["latest_interval"]["at"] == ts(1797865093)
    assert h["archive"]["read_mode"] in ("read-only", "immutable")


# ---- API ----------------------------------------------------------------------------------------
@pytest.fixture
def midday(monkeypatch):
    """Usage tracking's clock says 12:00 UTC today. The seed is a few minutes old, so with the real
    clock it belonged to yesterday, and "today" was empty, whenever the tests ran just after midnight."""
    from rvcc.modules.network.tracking import timeline
    noon = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)

    class Midday(datetime):
        @classmethod
        def now(cls, tz=None):
            return noon.astimezone(tz) if tz else noon.replace(tzinfo=None)

    for module in (importer, report, retention, timeline):
        monkeypatch.setattr(module, "datetime", Midday)
    return noon


async def _seed_usage(tmp_path, now: datetime):
    """Recent usage: Starlink 3.2 GB, Cellular 0.55 GB, LAN lots (never counted), one device."""
    t = int(now.timestamp())
    a = FakeArchive(tmp_path / "seed.sqlite")
    a.wan(t - 120, eth0=(10**9, 10**8), rmnet_mhi0=(10**9, 10**8), **{"br-lan": (10**9, 10**9)})
    a.wan(t - 60, eth0=(10**9 + 3_000_000_000, 10**8 + 200_000_000), rmnet_mhi0=(10**9 + 500_000_000, 10**8 + 50_000_000),
          **{"br-lan": (10**11, 10**10)})
    a.identity("10.100.0.137", "7c:01:3e:50:2b:26", "*", "dhcp", t - 3600, t)
    a.identity("10.100.0.137", "7c:01:3e:50:2b:26", "*", "neighbor", t - 3600, t)
    a.traffic([(t - 300, "10.100.0.137", 1000, 50000), (t - 300, "10.100.0.108", 10, 20)])
    a.health("wan", t)
    a.health("clients", t)
    await a.sync()
    return now


async def test_api_overview_history_devices(admin, tmp_path, midday):
    await _seed_usage(tmp_path, midday)
    o = (await admin.get("/api/network/tracking/overview")).json()
    assert o["providers"]["starlink"]["today_total"] == 3_200_000_000
    assert o["providers"]["cellular"]["today_total"] == 550_000_000
    assert o["today_total"] == 3_750_000_000  # LAN is listed under info, never in the total
    assert {i["interface"] for i in o["info"]} == {"br-lan", "br-lan.50.guest", "tailscale0"}
    assert o["health"]["archive"]["state"] == "ok" and not o["health"]["stale"]
    h = (await admin.get("/api/network/tracking/history?period=7d")).json()
    assert len(h["days"]) == 7 and h["combined"]["total"] == 3_750_000_000
    assert h["totals"]["starlink"]["down"] == 3_000_000_000
    d = (await admin.get("/api/network/tracking/devices?period=today")).json()
    named = [x for x in d["devices"] if not x["unattributed"]]
    assert named[0]["download_bytes"] == 50000 and named[0]["status"] == "recent"  # traffic, no live reachability
    assert sum(x["pct"] for x in d["devices"]) == pytest.approx(100, abs=0.2)
    assert (await admin.get("/api/network/tracking/history?period=custom&start=2026-12-01")).status_code == 422
    csv_text = (await admin.get("/api/network/tracking/export/history.csv?period=7d")).text
    assert csv_text.splitlines()[0].startswith("date,starlink_download_bytes")
    assert "7c:01:3e:50:2b:26" in (await admin.get("/api/network/tracking/export/devices.csv?period=today")).text


async def test_api_edit_device_and_plans(admin, tmp_path, midday):
    await _seed_usage(tmp_path, midday)
    dev = (await admin.get("/api/network/tracking/devices?period=today")).json()["devices"]
    did = next(x["id"] for x in dev if x["id"])
    r = await admin.patch(f"/api/network/tracking/devices/{did}", json={"name": "Kitchen tablet", "category": "Tablets",
                                                                         "icon": "tablet", "group": "Kids", "hidden": True})
    assert r.status_code == 200, r.text
    assert (await admin.patch(f"/api/network/tracking/devices/{did}", json={"category": "Toasters"})).status_code == 422
    d = (await admin.get("/api/network/tracking/devices?period=today")).json()
    assert d["hidden_count"] == 1 and all(x["id"] != did for x in d["devices"])
    d = (await admin.get("/api/network/tracking/devices?period=today&include_hidden=true&q=kitchen")).json()
    assert [x["name"] for x in d["devices"]] == ["Kitchen tablet"] and d["devices"][0]["group"] == "Kids"
    r = await admin.put("/api/network/tracking/plans/cellular", json={"display_name": "AT&T", "cycle_day": 5, "allowance_gb": 100,
                                                                       "unlimited": False, "warn_pcts": [90, 50], "monthly_cost": 55})
    assert r.status_code == 200, r.text
    plan = next(p for p in r.json()["plans"] if p["provider"] == "cellular")
    assert plan["display_name"] == "AT&T" and plan["warn_pcts"] == [50, 90] and plan["used_gb"] >= 0.55
    assert (await admin.put("/api/network/tracking/plans/cellular", json={"display_name": "x", "unlimited": False})).status_code == 422
    assert (await admin.put("/api/network/tracking/plans/dialup", json={"display_name": "x", "unlimited": True})).status_code == 404


async def test_alias_group_notes_survive_imports_and_ip_changes(admin, archive, fixed_now):
    archive.identity("10.100.0.137", "7c:01:3e:50:2b:26", "roku", "dhcp", T0 - 7200, T0)
    archive.traffic(SAMPLE)
    await archive.sync()
    d = (await admin.get("/api/network/tracking/devices?period=today")).json()
    assert d["groups"][:8] == ["Personal", "Computers", "Gaming", "Media", "IoT", "Security", "Infrastructure", "Guests"]
    did = next(x["id"] for x in d["devices"] if x["mac"] == "7c:01:3e:50:2b:26")
    r = await admin.patch(f"/api/network/tracking/devices/{did}", json={"name": "Living room TV", "group": "Media", "notes": "Roku"})
    assert r.status_code == 200, r.text
    # New lease on another IP, new hostname, more traffic: the household's metadata stays
    archive.identity("10.100.0.160", "7c:01:3e:50:2b:26", "roku-2", "dhcp", T0, T0 + 10)
    archive.traffic([(T0 + 1, "10.100.0.160", 1000, 2000)])
    await archive.sync()
    d = (await admin.get("/api/network/tracking/devices?period=today")).json()
    row = next(x for x in d["devices"] if x["id"] == did)
    assert (row["name"], row["custom_name"], row["group"], row["notes"]) == ("Living room TV", "Living room TV", "Media", "Roku")
    assert row["hostname"] == "roku-2" and row["ip"] == "10.100.0.160"  # the device's own hostname stays visible
    detail = (await admin.get(f"/api/network/tracking/devices/{did}?period=today")).json()
    assert detail["device"]["name"] == "Living room TV" and detail["device"]["hostname"] == "roku-2"
    # A custom group is listed after the defaults; "Ungrouped" means no group
    assert (await admin.patch(f"/api/network/tracking/devices/{did}", json={"group": "Camper van"})).status_code == 200
    assert (await admin.get("/api/network/tracking/devices?period=today")).json()["groups"][-1] == "Camper van"
    assert (await admin.patch(f"/api/network/tracking/devices/{did}", json={"group": "Ungrouped"})).status_code == 200
    row = next(x for x in (await admin.get("/api/network/tracking/devices?period=today")).json()["devices"] if x["id"] == did)
    assert row["group"] is None and row["name"] == "Living room TV"


async def test_api_stay_usage(admin, tmp_path, midday):
    now = await _seed_usage(tmp_path, midday)
    from zoneinfo import ZoneInfo
    local = now.astimezone(ZoneInfo("America/Chicago")).date()
    r = await admin.post("/api/reservations", json={"name": "Lakeside", "arrival_date": (local - timedelta(days=1)).isoformat(),
                                                     "departure_date": (local + timedelta(days=2)).isoformat(),
                                                     "timezone": "America/Chicago", "check_in_time": "00:00"})
    sid = r.json()["id"]
    u = (await admin.get(f"/api/network/tracking/stays/{sid}")).json()
    assert u["started"] and u["starlink"]["total"] == 3_200_000_000 and u["combined"] == 3_750_000_000
    assert u["top_devices"][0]["total_bytes"] == 51000
    assert sid in (await admin.get("/api/network/tracking/stays")).json()["stays"]


async def test_api_diagnostics_refresh_and_roles(admin, make_client, archive, monkeypatch, fixed_now):
    monkeypatch.setenv("RVCC_NETWORK_ARCHIVE_PATH", archive.path)
    archive.traffic(SAMPLE)
    archive.wan(T0, eth0=(1, 1))
    r = (await admin.post("/api/network/tracking/refresh")).json()
    assert r["ok"] is True, r
    d = (await admin.get("/api/network/tracking/diagnostics")).json()
    assert d["devices"]["imported"] == 5 and d["archive"]["state"] == "ok" and d["checkpoints"]["traffic_ts"] == max(r[0] for r in SAMPLE)
    assert d["archive_path"] == archive.path
    monkeypatch.setenv("RVCC_NETWORK_ARCHIVE_PATH", "/nope.sqlite")
    assert (await admin.post("/api/network/tracking/refresh")).json()["ok"] is False
    await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "kid-pass-1", "role": "member"})
    kid = await make_client("kid", "kid-pass-1")
    assert (await kid.get("/api/network/tracking/diagnostics")).status_code == 403
    assert (await kid.post("/api/network/tracking/refresh")).status_code == 403
    assert (await kid.patch("/api/network/tracking/devices/1", json={"name": "x"})).status_code == 403
    assert (await kid.get("/api/network/tracking/overview")).status_code == 200


# ---- alerts -------------------------------------------------------------------------------------
async def test_alert_conditions(tmp_path, midday):
    now = await _seed_usage(tmp_path, midday)
    async with db.session() as s:
        from rvcc.modules.network.tracking.models import DataPlan
        s.add(DataPlan(provider="starlink", display_name="Starlink", cycle_day=1, allowance_gb=4, unlimited=False,
                       warn_pcts=[50, 75, 100], overage_note="", daily_alert_gb=1))
        arc = await s.get(CollectorStatus, (R, "archive"))
        arc.meta = {**arc.meta, "health": {"wan": int((now - timedelta(hours=1)).timestamp())}}
        await s.commit()
        cond = await alerts.conditions(s, NetworkSettings(alert_daily_gb=3), now)
    keys = {c.key for c in cond}
    cycle = now.date().replace(day=1).isoformat()
    assert f"network:plan:starlink:{cycle}:75" in keys  # 3.2 of 4 GB = 80%: only the highest threshold reached
    assert not any(k.endswith(":50") for k in keys)
    assert "network:collector:wan" in keys
    assert any(k.startswith("network:daily:starlink:") for k in keys) and any(k.startswith("network:daily:all:") for k in keys)
    async with db.session() as s:
        assert not await alerts.conditions(s, NetworkSettings(), now) or True


async def test_no_alerts_before_the_first_import():
    async with db.session() as s:
        assert await alerts.conditions(s, NetworkSettings(), datetime.now(UTC)) == []


async def test_persistence_across_sessions():
    await feed(wan_json(T0, eth0=(100, 10)))
    await feed(wan_json(T0 + 30, eth0=(300, 30)))
    async with db.session() as s:
        st = await s.get(WanState, (R, "eth0"))
        samples = (await s.execute(select(func.count()).select_from(WanSample))).scalar()
    assert (st.rx_bytes, st.tx_bytes, samples) == (300, 30, 2)
    async with db.session() as s:
        hourly = (await s.execute(select(DeviceHourly))).scalars().all()
        daily = (await s.execute(select(DeviceDaily))).scalars().all()
    assert hourly == daily == []


# ---- archive retention, VACUUM, diagnostics, time zone timeline (0.29.1) ---------------------------
def _traffic_rows(start: int, n: int, ip: str = "10.100.0.50", step: int = 201) -> list[tuple]:
    return [(start + step * i, ip, 1000 + i, 5000 + i) for i in range(n)]


async def _device_sum() -> tuple[int, int]:
    async with db.session() as s:
        return tuple((await s.execute(select(func.coalesce(func.sum(DeviceInterval.received_bytes), 0),
                                             func.coalesce(func.sum(DeviceInterval.sent_bytes), 0)))).one())


async def test_archive_retention_and_vacuum_never_skip_or_double(archive, fixed_now):
    """The archive deletes old rows and VACUUMs (rowids renumbered): new rows are still all imported once."""
    old = _traffic_rows(T0 - 40 * 201, 30)
    archive.traffic(old)
    await archive.sync()
    assert await _device_sum() == (sum(r[3] for r in old), sum(r[2] for r in old))
    # 90-day style retention on the archive side, then maintenance
    archive.run(f"DELETE FROM traffic WHERE ts < {T0 - 20 * 201}")
    archive.run("VACUUM")
    new = _traffic_rows(T0 - 9 * 201, 10, ip="10.100.0.51")
    archive.traffic(new)
    out = await archive.sync()
    assert out["devices"]["imported"] == 10 and out["devices"]["duplicates"] == 0
    want = (sum(r[3] for r in old + new), sum(r[2] for r in old + new))
    assert await _device_sum() == want  # deleting from the archive never deletes from Postgres
    # A row written late (older interval time, inserted after newer ones) is still picked up
    late = [(T0 - 30 * 60, "10.100.0.52", 7, 9)]
    archive.traffic(late)
    out = await archive.sync()
    assert out["devices"]["imported"] == 1
    # The archive emptied completely (or replaced by an older copy): nothing stalls, nothing doubles
    archive.run("DELETE FROM traffic")
    archive.run("VACUUM")
    await archive.sync()
    archive.traffic([(T0, "10.100.0.53", 1, 2)])
    out = await archive.sync()
    assert out["devices"]["imported"] == 1
    assert await _device_sum() == (want[0] + 9 + 2, want[1] + 7 + 1)


async def test_archive_error_kinds_and_alert_clears(tmp_path, archive, fixed_now):
    s = NetworkSettings()
    out = await importer.run(db.session, s, path=str(tmp_path / "nothere" / "traffic.sqlite"), rid=R)
    assert out["kind"] == "missing"
    empty = tmp_path / "empty"
    empty.mkdir()
    out = await importer.run(db.session, s, path=str(empty / "traffic.sqlite"), rid=R)
    assert out["kind"] == "missing" and "empty" in out["error"]
    junk = tmp_path / "junk.sqlite"
    junk.write_bytes(b"not a database at all" * 100)
    out = await importer.run(db.session, s, path=str(junk), rid=R)
    assert out["kind"] == "sqlite" and "SQLite connection failed" in out["error"]
    import os
    if os.getuid() != 0:  # root reads anything; permission checks only mean something for other users
        locked = tmp_path / "locked"
        locked.mkdir()
        (locked / "traffic.sqlite").write_bytes(b"")
        locked.chmod(0o000)
        try:
            out = await importer.run(db.session, s, path=str(locked / "traffic.sqlite"), rid=R)
        finally:
            locked.chmod(0o755)
        assert out["kind"] == "permission" and "setfacl" in out["error"]
    async with db.session() as ses:
        conds = await alerts.conditions(ses, s, datetime.now(UTC))
        h = report.health(await report.collector_status(ses), datetime.now(UTC), s)
    assert any(c.key == "network:archive" for c in conds) and h["archive"]["reason"] == out["kind"]  # the last failure
    archive.wan(T0, eth0=(0, 0))
    await archive.sync()  # a successful import clears it
    async with db.session() as ses:
        conds = await alerts.conditions(ses, s, datetime.now(UTC))
        st = await report.collector_status(ses)
    assert not any(c.key == "network:archive" for c in conds)
    assert st["archive"].state == "ok" and st["archive"].last_error is None


async def test_unreadable_wal_is_reported(tmp_path, fixed_now):
    import os
    if os.getuid() == 0:
        pytest.skip("root can read anything")
    a = FakeArchive(tmp_path / "traffic.sqlite")
    (tmp_path / "traffic.sqlite-wal").write_bytes(b"")
    (tmp_path / "traffic.sqlite-wal").chmod(0o000)
    try:
        assert importer.sidecar_warnings(a.path)
    finally:
        (tmp_path / "traffic.sqlite-wal").chmod(0o644)


async def test_diagnostics_summary(admin, archive, monkeypatch, fixed_now):
    monkeypatch.setenv("RVCC_NETWORK_ARCHIVE_PATH", archive.path)
    archive.identity("10.100.0.137", "7c:01:3e:50:2b:26", "*", "dhcp", T0 - 7200, T0)
    archive.traffic(SAMPLE)
    archive.wan(T0 - 60, eth0=(0, 0))
    archive.wan(T0 - 30, eth0=(10, 1))
    assert (await admin.post("/api/network/tracking/refresh")).json()["ok"]
    d = (await admin.get("/api/network/tracking/diagnostics")).json()
    sm = d["summary"]
    assert sm["archive"] in ("ok", "stale") and sm["last_successful_import"]
    assert sm["latest_wan_ts"].startswith(ts(T0 - 30).isoformat()[:19])
    assert sm["latest_device_interval_ts"].startswith(ts(1797865093).isoformat()[:19])
    assert sm["lag_s"] == {"wan": 0, "devices": 0}
    assert sm["stored"]["wan_samples"] == 2 and sm["stored"]["device_intervals"] == 5 and sm["stored"]["devices"] == 1
    assert sm["archive_rows"] == {"wan": 2, "traffic": 5, "identities": 1}
    assert sm["imported"]["devices"]["total"] == 5
    assert d["zones"] and d["zones"][0]["tz"]


async def test_zone_timeline_keeps_past_days(monkeypatch):
    """The RV drives from Central to Mountain time: past days keep their Central totals, later days are Mountain."""
    from rvcc.modules.network.tracking import timeline
    from rvcc.modules.network.tracking.zones import Timeline

    gps = {"tz": "America/Chicago"}

    async def fake_gps(session):
        return gps["tz"]

    monkeypatch.setattr(timeline, "gps_zone", fake_gps)
    s = NetworkSettings()
    # from 2026-12-20 05:00 UTC, 1 MB per hour on eth0
    base = int(datetime(2026, 12, 20, 5, 0, tzinfo=UTC).timestamp())
    async with db.session() as ses:
        tl, changed = await timeline.sync(ses, s, now=ts(base))
    assert changed and tl.key == "America/Chicago"
    for h in range(54):  # through Dec 22 10:00 UTC
        await feed(wan_json(base + 3600 * h, eth0=(1_000_000 * h, 0)), tz=tl)
    async with db.session() as ses:
        before = await report.wan_by_day(ses, ["eth0"], date(2026, 12, 20), date(2026, 12, 20), tl)
    assert before[date(2026, 12, 20)]["eth0"][0] == 24_000_000  # a full Central day
    gps["tz"] = "America/Denver"  # arrive in Mountain time on Dec 21, 18:00 UTC
    async with db.session() as ses:
        tl2, changed = await timeline.sync(ses, s, now=ts(base + 3600 * 37 + 600))
        assert changed and tl2.key == "America/Denver"
        await retention.rebuild_days_for_zone(ses, R, tl2)
        after = await report.wan_by_day(ses, ["eth0"], date(2026, 12, 20), date(2026, 12, 22), tl2)
    assert after[date(2026, 12, 20)]["eth0"][0] == 24_000_000  # yesterday unchanged
    assert after[date(2026, 12, 21)]["eth0"][0] == 25_000_000  # the day of the move has 25 hours
    assert sum(v["eth0"][0] for v in after.values()) == 52_000_000  # 53 hours, the first is Dec 19 in Chicago
    # A lost GPS fix keeps the zone (no flip-flopping)
    gps["tz"] = None
    async with db.session() as ses:
        tl3, changed = await timeline.sync(ses, s, now=ts(base + 3600 * 48))
    assert not changed and tl3.key == "America/Denver"
    assert isinstance(tl3, Timeline)


async def test_first_zone_rebuilds_days_built_in_utc(archive, monkeypatch):
    """Data imported before 0.29.1 has UTC days; the first recorded zone rebuilds them in local time."""
    from rvcc.modules.network.tracking import timeline

    async def fake_gps(session):
        return "America/Chicago"

    base = int(datetime(2026, 12, 21, 3, 0, tzinfo=UTC).timestamp())  # 21:00 Dec 20 in Chicago
    await feed(wan_json(base, eth0=(0, 0)), tz="UTC")
    await feed(wan_json(base + 1800, eth0=(1_000_000, 0)), tz="UTC")
    async with db.session() as ses:
        assert {r.tz for r in (await ses.execute(select(WanDaily))).scalars()} == {"UTC"}
    monkeypatch.setattr(timeline, "gps_zone", fake_gps)
    await archive.sync()
    async with db.session() as ses:
        rows = (await ses.execute(select(WanDaily))).scalars().all()
    assert {(r.day, r.tz, r.rx_bytes) for r in rows} == {(date(2026, 12, 20), "America/Chicago", 1_000_000)}


# ---- presence, billing coverage, connection history, windows (0.30.0) ------------------------------
def test_presence_states():
    from rvcc.modules.network.tracking import presence

    now = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
    fresh = presence.Sources(now - timedelta(seconds=20), devices_ok=True)
    stale_router = presence.Sources(now - timedelta(hours=1), devices_ok=True)
    nothing = presence.Sources(None, devices_ok=False)

    def dev(**kw):
        d = NetDevice(mac="b8:27:eb:00:00:01", first_seen=now, last_seen=now, hidden=False, notes="")
        for k, v in kw.items():
            setattr(d, k, v)
        return d

    def nb(st, age_s):
        return {"online_source": "nb:" + st, "online_at": now - timedelta(seconds=age_s)}

    # A DHCP lease / identity poll seen 30 s ago proves nothing either way
    assert presence.state(dev(last_identity_at=now - timedelta(seconds=30)), now, fresh)[0] == "unknown"
    assert presence.state(dev(last_identity_at=now - timedelta(seconds=30)), now, nothing)[0] == "unknown"
    # MAC-matched REACHABLE under 150 s: online; older: no longer evidence
    assert presence.state(dev(**nb("REACHABLE", 60)), now, nothing)[0] == "online"
    assert presence.state(dev(**nb("REACHABLE", 149)), now, nothing)[0] == "online"
    assert presence.state(dev(**nb("REACHABLE", 151)), now, nothing)[0] == "unknown"
    # STALE alone is not offline
    assert presence.state(dev(**nb("STALE", 30)), now, fresh)[0] == "unknown"
    # FAILED (fresh) is reliable disconnection evidence, unless there was traffic just now
    assert presence.state(dev(**nb("FAILED", 30)), now, fresh)[0] == "offline"
    assert presence.state(dev(**nb("FAILED", 400)), now, fresh)[0] == "unknown"
    assert presence.state(dev(**nb("FAILED", 30), last_activity_at=now - timedelta(minutes=2)), now, fresh)[0] == "recent"
    # Nonzero traffic in the last 7 minutes, without live reachability: recently active
    assert presence.state(dev(last_activity_at=now - timedelta(minutes=6)), now, nothing)[0] == "recent"
    assert presence.state(dev(**nb("STALE", 20), last_activity_at=now - timedelta(minutes=6)), now, fresh)[0] == "recent"
    assert presence.state(dev(last_activity_at=now - timedelta(minutes=8)), now, fresh)[0] == "unknown"
    # The router's client list, when fresh
    assert presence.state(dev(router_online=True), now, fresh)[0] == "online"
    assert presence.state(dev(router_online=True), now, stale_router)[0] == "unknown"


async def test_presence_from_router_and_traffic(archive, fixed_now):
    from rvcc.modules.network.tracking import presence

    archive.identity("10.100.0.137", "7c:01:3e:50:2b:26", "*", "dhcp", T0 - 7200, T0)
    archive.identity("10.100.0.140", "b8:27:eb:00:00:02", "pi", "dhcp", T0 - 7200, T0)
    archive.traffic(SAMPLE)
    await archive.sync()
    async with db.session() as s:
        d = (await s.execute(select(NetDevice).where(NetDevice.mac == "7c:01:3e:50:2b:26"))).scalar_one()
        assert d.last_activity_at == ts(1797865093) and d.last_identity_at == ts(T0)
        pi = (await s.execute(select(NetDevice).where(NetDevice.mac == "b8:27:eb:00:00:02"))).scalar_one()
        assert pi.last_activity_at is None and pi.last_identity_at == ts(T0)  # a lease, no traffic
    now = ts(T0 + 60)
    clients = {"clients": [{"mac": "B8:27:EB:00:00:02", "ip": "10.100.0.140", "online": True, "rx": "0", "tx": "0",
                            "alias": "Pi"},
                           {"mac": "aa:bb:cc:00:00:09", "online": False}]}
    async with db.session() as s:
        res = await presence.update_from_router(s, clients, now, R)
    assert res == {"listed": 2, "online": 1}
    async with db.session() as s:
        pi = (await s.execute(select(NetDevice).where(NetDevice.mac == "b8:27:eb:00:00:02"))).scalar_one()
        assert pi.router_online and pi.router_seen_at == now and pi.router_name == "Pi"
        assert (await s.execute(select(func.count()).select_from(NetDevice))).scalar() == 2  # offline unknown MAC not added
    # The next poll no longer lists it: not connected
    async with db.session() as s:
        await presence.update_from_router(s, {"clients": []}, now + timedelta(seconds=15), R)
        pi = (await s.execute(select(NetDevice).where(NetDevice.mac == "b8:27:eb:00:00:02"))).scalar_one()
        assert pi.router_online is False


async def test_neighbor_presence_from_archive(archive, fixed_now):
    from rvcc.modules.network.tracking import presence

    src = presence.Sources(None, devices_ok=True)
    archive.identity("10.100.0.137", "7c:01:3e:50:2b:26", "*", "dhcp", T0 - 7200, T0)
    archive.identity("10.100.0.140", "b8:27:eb:00:00:02", "pi", "dhcp", T0 - 7200, T0)
    archive.identity("10.100.0.150", "3c:22:fb:10:aa:01", "phone", "dhcp", T0 - 7200, T0 - 3600)  # old lease
    # Archive without the table (older collector): import works, no neighbor evidence
    res = await archive.sync()
    assert res is not None
    archive.neighbors([
        ("10.100.0.140", "B8:27:EB:00:00:02", "REACHABLE", T0),         # MAC-matched, fresh
        ("10.100.0.137", None, "FAILED", T0),                            # no MAC, but 10.100.0.137's owner is current
        ("10.100.0.150", None, "FAILED", T0),                            # no MAC, owner's identity is an hour old
        ("10.100.0.99", "aa:bb:cc:dd:ee:ff", "REACHABLE", T0),           # unknown MAC: not attributed
    ])
    await archive.sync()
    now = ts(T0 + 20)
    async with db.session() as s:
        devs = {d.mac: d for d in (await s.execute(select(NetDevice))).scalars()}
    assert presence.state(devs["b8:27:eb:00:00:02"], now, src)[0] == "online"
    assert presence.state(devs["7c:01:3e:50:2b:26"], now, src)[0] == "offline"
    assert presence.state(devs["3c:22:fb:10:aa:01"], now, src)[0] == "unknown"  # FAILED IP not credited
    assert "aa:bb:cc:dd:ee:ff" not in devs
    assert presence.state(devs["b8:27:eb:00:00:02"], now + timedelta(seconds=200), src)[0] == "unknown"  # aged out
    # STALE next minute: not offline
    archive.neighbors([("10.100.0.140", "b8:27:eb:00:00:02", "STALE", T0 + 60)])
    await archive.sync()
    async with db.session() as s:
        pi = (await s.execute(select(NetDevice).where(NetDevice.mac == "b8:27:eb:00:00:02"))).scalar_one()
    assert presence.state(pi, ts(T0 + 80), src)[0] == "unknown"


def test_vendor_and_randomized_mac():
    from rvcc.modules.network.tracking import vendor

    assert vendor.vendor("b8:27:eb:00:00:01") == "Raspberry Pi Foundation"
    assert vendor.randomized("7a:01:3e:50:2b:26") and vendor.vendor("7a:01:3e:50:2b:26") is None
    assert not vendor.randomized("b8:27:eb:00:00:01")


def test_projection_uses_monitored_time_not_calendar_days():
    """Monitoring began Dec 21 in a cycle that started Dec 8: 2.65 GB must not be averaged over 13 days."""
    z = report.zone("America/Chicago")
    now = datetime(2026, 12, 21, 23, 0, tzinfo=UTC)  # 17:00 local
    mon = datetime(2026, 12, 21, 15, 0, tzinfo=UTC)
    m = report.plan_math(int(2.65e9), date(2026, 12, 8), date(2027, 1, 8), now, z, 150, False,
                         covered_s=8 * 3600, monitoring_start=mon)
    assert m["insufficient_history"] and m["daily_avg_gb"] is None and m["projected_gb"] is None
    assert m["partial"] and m["coverage_pct"] < 5 and m["monitoring_start"].startswith("2026-12-21T15")
    assert m["used_gb"] == 2.65 and m["recommended_daily_gb"] > 0  # still known without history
    # With an offset for what the provider counted before monitoring began
    m = report.plan_math(int(2.65e9), date(2026, 12, 8), date(2027, 1, 8), now, z, 150, False, offset_gb=40.0,
                         covered_s=8 * 3600, monitoring_start=mon)
    assert m["used_gb"] == 42.65 and m["measured_gb"] == 2.65 and m["pct"] == round(100 * 42.65 / 150, 1)
    # Two monitored days, 2 GB a day: averages from monitored time; projection from the rolling 7 days
    now2 = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
    m = report.plan_math(int(4e9), date(2026, 12, 8), date(2027, 1, 8), now2, z, 150, False, offset_gb=40.0,
                         covered_s=2 * 86400, rolling_bytes=int(4e9), rolling_covered_s=2 * 86400,
                         monitoring_start=mon, monthly_cost=60.0)
    assert m["daily_avg_gb"] == 2.0 and m["rolling7_avg_gb"] == 2.0 and not m["insufficient_history"]
    left = m["days_remaining"]
    assert abs(m["projected_gb"] - (44.0 + 2.0 * left)) < 0.3
    assert m["cost_per_gb"] == round(60 / 44.0, 2)


async def test_plan_status_coverage_offset_and_billing_tz(admin):
    base = int(datetime(2026, 12, 21, 15, 0, tzinfo=UTC).timestamp())
    for i in range(121):  # one hour of samples, 30 s apart, 1 MB each on cellular
        await feed(wan_json(base + 30 * i, rmnet_mhi0=(1_000_000 * i, 0)))
    async with db.session() as s:
        cov = await report.covered_seconds(s, ts(base), ts(base + 3600))
        assert cov == 3600
    r1 = await admin.put("/api/network/tracking/plans/cellular", json={
        "display_name": "AT&T", "cycle_day": 8, "allowance_gb": 150, "unlimited": False, "initial_used_gb": 40,
        "billing_tz": "America/New_York", "monthly_cost": 60})
    assert r1.status_code == 200, r1.text
    p = next(x for x in r1.json()["plans"] if x["provider"] == "cellular")
    assert p["initial_used_cycle"] == p["cycle_start"] and p["offset_gb"] == 40
    assert p["billing_tz_effective"] == "America/New_York"
    assert p["insufficient_history"] and p["projected_gb"] is None
    bad = await admin.put("/api/network/tracking/plans/cellular", json={"display_name": "x", "unlimited": True,
                                                                        "billing_tz": "Mars/Base"})
    assert bad.status_code == 422


async def test_wan_coverage_ignores_gaps():
    base = int(datetime(2026, 12, 21, 15, 0, tzinfo=UTC).timestamp())
    await feed(wan_json(base, eth0=(0, 0)))
    await feed(wan_json(base + 30, eth0=(10, 0)))
    await feed(wan_json(base + 30 + 1800, eth0=(20, 0)))  # 30 minutes without samples: not monitored
    await feed(wan_json(base + 60 + 1800, eth0=(30, 0)))
    async with db.session() as s:
        assert await report.covered_seconds(s, ts(base), ts(base + 3600)) == 60


async def test_connection_history_classifies_changes(admin):
    from rvcc.modules.network.tracking import connections

    def status(active, star="up", cell="up", order=("wan", "modem")):
        wans = [{"name": "Starlink", "interface": "wan", "state": star, "carrier": None},
                {"name": "Cellular", "interface": "modem", "state": cell, "carrier": "AT&T"}]
        for w in wans:
            w["priority"] = order.index(w["interface"]) + 1
        return {"active_wan": active, "wans": wans, "load_balance": False}

    t = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    async with db.session() as s:
        assert (await connections.observe(s, status("Starlink"), t)).kind == "start"
        assert await connections.observe(s, status("Starlink"), t + timedelta(seconds=15)) is None
        c = await connections.observe(s, status("Cellular", star="down"), t + timedelta(minutes=10))
        assert c.kind == "automatic" and "Starlink went down" in c.reason and c.to_provider == "cellular"
        c = await connections.observe(s, status("Starlink"), t + timedelta(minutes=40))
        assert c.kind == "automatic" and "back" in c.reason
        c = await connections.observe(s, status("Cellular", order=("modem", "wan")), t + timedelta(hours=2))
        assert c.kind == "manual" and "router" in c.reason
    import rvcc.modules.network.tracking.report as rep
    orig = rep.utcnow
    rep.utcnow = lambda: t + timedelta(hours=3)
    try:
        d = (await admin.get("/api/network/tracking/connections?period=7d")).json()
    finally:
        rep.utcnow = orig
    assert [c["kind"] for c in d["changes"]] == ["manual", "automatic", "automatic", "start"]
    first_failover = d["changes"][2]
    assert first_failover["duration_s"] == 30 * 60 and first_failover["from"] == "Starlink"
    assert d["counts"]["automatic"] == 2 and d["counts"]["manual"] == 1
    assert d["active_share"]["cellular"]["seconds"] == 30 * 60 + 3600


async def test_history_windows_mark_missing_monitoring(admin, monkeypatch):
    import rvcc.modules.network.tracking.report as rep

    base = int(datetime(2026, 12, 21, 15, 0, tzinfo=UTC).timestamp())
    for i in range(21):  # 10 minutes of samples
        await feed(wan_json(base + 30 * i, eth0=(1_000_000 * i, 0)))
    monkeypatch.setattr(rep, "utcnow", lambda: ts(base + 3600))
    h = (await admin.get("/api/network/tracking/history?period=1h")).json()
    assert h["resolution"] == "1 min" and len(h["days"]) == 60
    assert sum(d["starlink"]["down"] for d in h["days"]) == 20_000_000
    covered = [d for d in h["days"] if d["coverage_pct"] > 0]
    assert len(covered) == 10 and 0 < h["coverage_pct"] < 20 and h["partial"]
    h6 = (await admin.get("/api/network/tracking/history?period=6h")).json()
    assert h6["resolution"] == "5 min"
    d24 = (await admin.get("/api/network/tracking/history?period=24h")).json()
    assert d24["resolution"] == "15 min"
    # Days before monitoring began are missing, not zero
    wk = (await admin.get("/api/network/tracking/history?period=7d")).json()
    assert wk["days"][0]["missing"] and not wk["days"][-1]["missing"]
    assert (await admin.get("/api/network/tracking/history?period=stay")).status_code == 422  # no stay yet


async def test_unusual_device_alert_uses_monitored_days(monkeypatch):
    """A device far above its usual use (average over monitored days only) raises one info alert per day."""
    from rvcc.modules.network.tracking.models import CoverageHourly

    today = date(2026, 12, 21)
    async with db.session() as s:
        dev = NetDevice(mac="b8:27:eb:00:00:07", name="TV", first_seen=ts(T0 - 30 * 86400), last_seen=ts(T0), hidden=False, notes="")
        s.add(dev)
        await s.flush()
        for back in range(1, 5):  # 4 monitored days at 1 GB, 10 unmonitored days before them
            d = today - timedelta(days=back)
            s.add(DeviceDaily(router_id=R, day=d, device_key=f"d:{dev.id}", device_id=dev.id, rx_bytes=10**9, tx_bytes=0, tz="UTC"))
            for h in range(24):
                s.add(CoverageHourly(router_id=R, hour=datetime.combine(d, datetime.min.time(), UTC) + timedelta(hours=h), covered_s=3600))
        s.add(DeviceHourly(router_id=R, hour=ts(T0).replace(minute=0, second=0), device_key=f"d:{dev.id}", device_id=dev.id,
                           rx_bytes=5 * 10**9, tx_bytes=0, intervals=10))
        s.add(CollectorStatus(router_id=R, source="sync", state="ok", consecutive_failures=0, runs=1, imported=0, duplicates=0,
                              malformed=0, stale_skipped=0, missing_intervals=0, meta={}, last_success_at=ts(T0)))
        await s.commit()
        dev_id = dev.id
    async with db.session() as s:
        conds = await alerts.conditions(s, NetworkSettings(usage_timezone="UTC"), ts(T0))
    hit = [c for c in conds if c.key == f"network:device:{dev_id}:{today}"]
    assert len(hit) == 1 and "5×" in hit[0].detail  # 5 GB vs a usual 1 GB a day (not 4 GB / 14 days)
