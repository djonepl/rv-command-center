"""Network: data used per connection, and changing the failover priority from RVCC."""

from datetime import date, datetime, timedelta, timezone

import pytest

from rvcc.adapters import AdapterError, glinet
from rvcc.modules.network import usage
from tests.test_integrations import _run

CFG = {"mode": 0, "interfaces": [
    {"interface": "wan", "metric": 10, "enabled": True, "track_ipv4": ["1.1.1.1"]},
    {"interface": "wwan", "metric": 30},
    {"interface": "modem_0001", "metric": 20},
    {"interface": "tethering", "metric": 40},
]}


# ---- priority payload -------------------------------------------------------------------
def test_failover_payload_puts_the_chosen_link_first():
    p = glinet.failover_payload(CFG, ["modem", "wan", "wwan"])
    assert p == {"mode": 0, "interfaces": [{"interface": "modem_0001", "metric": 1}, {"interface": "wan", "metric": 2},
                                           {"interface": "wwan", "metric": 3}, {"interface": "tethering", "metric": 4}]}
    # Unnamed interfaces keep their current order after the named ones.
    p = glinet.failover_payload(CFG, ["wwan"])
    assert [i["interface"] for i in p["interfaces"]] == ["wwan", "wan", "modem_0001", "tethering"]


def test_failover_payload_per_sim_lines_are_one_router_interface():
    p = glinet.failover_payload(CFG, ["modem_0001_s1", "wan", "modem_0001_s2", "wwan"])
    assert [i["interface"] for i in p["interfaces"]] == ["modem_0001", "wan", "wwan", "tethering"]


def test_failover_payload_refuses_what_it_cannot_do():
    with pytest.raises(AdapterError, match="load balance"):
        glinet.failover_payload({**CFG, "mode": 1}, ["wan"])
    with pytest.raises(AdapterError, match="no interface"):
        glinet.failover_payload(CFG, ["secondwan"])
    with pytest.raises(AdapterError, match="multi-WAN settings"):
        glinet.failover_payload({"values": {}}, ["wan"])


# ---- counters ---------------------------------------------------------------------------
def test_sim_traffic_shapes():
    v49 = {"traffic": [{"slot": 1, "type": 0, "traffic_total": 5_000_000_000}, {"slot": 2, "traffic_total": "12"}],
           "limit": [{"slot": 1, "enable": True, "threshold": 100, "unit": "GB"}, {"slot": 2, "enable": False, "threshold": 5}]}
    assert glinet.sim_traffic(v49) == {1: 5_000_000_000, 2: 12}
    assert glinet.sim_limits(v49) == {1: 100.0}
    v48 = {"sim1_traffic_total": 7, "sim1_limit": {"enable": "1", "threshold": 500, "unit": "MB"}}
    assert glinet.sim_traffic(v48) == {1: 7}
    assert glinet.sim_limits(v48) == {1: 0.5}
    from tests.test_adapters import MODEM, SYSTEM_STATUS
    assert glinet.sim_traffic(None, MODEM) == {1: 14788556}
    assert glinet.sim_carriers(MODEM) == {1: "T-Mobile"}
    assert glinet.modem_buses(SYSTEM_STATUS, {"modems": [{"bus": "0001:01:00.0"}]}) == ["0001", "0001:01:00.0"]


def test_client_totals():
    assert glinet.client_totals({"clients": [{"mac": "AA", "total_rx": "100", "total_tx": 5}, {"mac": "bb"}]}) == {"aa": (100, 5)}
    assert glinet.client_totals({"clients": [{"mac": "aa", "rx": 1}]}) is None


T0 = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def test_meter_baselines_then_counts_growth_and_resets():
    m = usage.Meter()
    dev = m.step(T0, {"a": (1000, 100)})
    assert dev.total == 0 and m.method == "device totals"  # first poll after a start: baseline only
    dev = m.step(T0 + timedelta(seconds=15), {"a": (3000, 300), "b": (9_000_000, 1)})
    assert (dev.rx, dev.tx) == (2000, 200)  # new device b: its old total is not counted
    dev = m.step(T0 + timedelta(seconds=30), {"a": (50, 5), "b": (9_000_100, 1)})
    assert (dev.rx, dev.tx) == (150, 5)  # a reset: count from zero
    dev = m.step(T0 + timedelta(seconds=45), {"a": (50 + 10**13, 5), "b": (9_000_100, 1)})
    assert dev.total == 0  # impossible jump: a glitch, not traffic


def test_meter_falls_back_to_rates():
    m = usage.Meter()
    assert m.step(T0, None, (1000.0, 100.0)).total == 0 and m.method == "device rates"
    dev = m.step(T0 + timedelta(seconds=15), None, (1000.0, 100.0))
    assert (dev.rx, dev.tx) == (15000, 1500)
    assert m.step(T0 + timedelta(hours=2), None, (1000.0, 100.0)).total == 0  # long gap: no guess
    m.step(T0 + timedelta(hours=3), None, None)
    assert m.method == "none"


def test_attribute_credits_the_link_in_use():
    labels = [("wan", "Starlink"), ("modem", "Cellular")]
    star = {"wans": [{"name": "Starlink", "interface": "wan", "in_use": True},
                     {"name": "Cellular", "interface": "modem", "in_use": False}]}
    out = usage.attribute(star, labels, usage.Delta(10, 2), {2: "T-Mobile"}, 2)
    assert [(c.key, c.name, c.total, c.source) for c in out] == [("wan", "Starlink", 12, "clients")]
    # One Cellular line: credited to the SIM in use, under its carrier.
    cell = {"wans": [{"name": "Starlink", "interface": "wan"}, {"name": "Cellular", "interface": "modem", "in_use": True}]}
    out = usage.attribute(cell, labels, usage.Delta(10, 2), {1: "AT&T", 2: "T-Mobile"}, 2)
    assert [(c.key, c.name, c.total) for c in out] == [("modem:s2", "T-Mobile", 12)]
    # Slot unknown: the Cellular line itself.
    assert [c.name for c in usage.attribute(cell, labels, usage.Delta(10, 2), {}, None)] == ["Cellular"]
    # Per-SIM lines use their configured names.
    assert usage.sim_line(2, [("modem_0001_s2", "T-Mobile")], {}) == ("modem_0001_s2", "T-Mobile")
    assert usage.attribute(cell, labels, usage.Delta(0, 0), {}, 1) == []


def test_cycle_start():
    assert usage.cycle_start(date(2026, 12, 18), 1) == date(2026, 12, 1)
    assert usage.cycle_start(date(2026, 12, 18), 20) == date(2026, 11, 20)
    assert usage.cycle_start(date(2026, 3, 5), 28) == date(2026, 2, 28)
    assert usage.parse_limits("AT&T=100, T-Mobile = 50, junk") == {"at&t": 100.0, "t-mobile": 50.0}


# ---- end to end -------------------------------------------------------------------------
def _router(step: dict, cfg: dict = CFG):
    status = {"network": [{"interface": "wan", "up": True, "online": True},
                          {"interface": "modem_0001_s1", "up": True, "online": True}]}
    modem = {"modems": [{"current_sim_slot": 1, "simcard": [{"slot": 1, "name": "AT&T"}, {"slot": 2, "name": "T-Mobile"}]}]}

    async def fake(s):
        n = step["n"]
        step["n"] += 1
        return {"status": status, "kmwan": None, "kmwan_config": cfg, "modem": modem,
                "clients": {"clients": [{"mac": "aa", "online": True, "rx": 0, "tx": 0,
                                         "total_rx": 100_000_000 * n, "total_tx": 10_000_000 * n}]},
                "traffic": {"traffic": [{"slot": 1, "traffic_total": 10**9 + 50_000_000 * n}],
                            "limit": [{"slot": 1, "enable": True, "threshold": 50, "unit": "GB"}]}}
    return fake


async def test_usage_per_connection_and_total(admin, app, monkeypatch):
    from rvcc.modules import network

    step = {"n": 0}
    monkeypatch.setattr(network, "read_router", _router(step))
    await admin.put("/api/modules/network/settings", json={
        "provider": "glinet", "glinet_password": "x", "glinet_interfaces": "wan=Starlink, modem=Cellular",
        "usage_limits": "Starlink=1000"})
    for _ in range(3):
        await _run(app, "network")
    net = (await admin.get("/api/network/current")).json()
    assert net["active_wan"] == "Starlink" and net["can_change_priority"] is True
    assert net["usage_meter"] == {"method": "device totals", "devices": 1, "last_poll_bytes": 110_000_000}
    # Cellular takes over (as on Lukas's router): its traffic goes to the SIM in use, AT&T.
    cfg = {"mode": 0, "interfaces": [{"interface": "modem_0001", "metric": 1}, {"interface": "wan", "metric": 2}]}
    monkeypatch.setattr(network, "read_router", _router(step, cfg))
    await _run(app, "network")
    u = (await admin.get("/api/network/usage?tz=America/Denver&days=7")).json()
    by = {c["name"]: c for c in u["connections"]}
    assert by["Starlink"]["today_gb"] == 0.22 and by["Starlink"]["cycle_down_gb"] == 0.2
    assert by["Starlink"]["limit_gb"] == 1000 and by["Starlink"]["limit_pct"] == 0
    assert by["AT&T"]["today_gb"] == 0.11 and by["AT&T"]["source"] == "clients" and by["AT&T"]["limit_gb"] == 50
    assert [c["name"] for c in u["connections"]] == ["AT&T", "Starlink"]  # router priority order
    assert u["total"]["today_gb"] == 0.33 and len(u["daily"]) == 7 and u["daily"][-1]["total_gb"] == 0.33


async def test_demo_usage_and_priority(admin, app):
    await _run(app, "network")
    await _run(app, "network")
    u = (await admin.get("/api/network/usage")).json()
    assert u["connections"][0]["name"] == "Satellite" and u["total"]["today_gb"] > 0
    r = await admin.post("/api/network/priority", json={"order": ["Cellular", "Satellite"]})
    assert r.status_code == 200, r.text
    await _run(app, "network")
    net = (await admin.get("/api/network/current")).json()
    assert net["active_wan"] == "Cellular" and [w["name"] for w in net["wans"]] == ["Cellular", "Satellite"]
    assert (await admin.post("/api/network/priority", json={"order": ["Cellular"]})).status_code == 422


async def test_priority_writes_the_router_order(admin, app, monkeypatch, make_client):
    from rvcc.modules import network

    calls = []

    class FakeClient:
        async def call(self, module, method, params=None):
            calls.append((module, method, params))
            return CFG if method == "get_config" else {}

    monkeypatch.setattr(network, "_client", lambda s: FakeClient())
    monkeypatch.setattr(network, "_refresh", lambda *a, **k: _noop())
    await admin.put("/api/modules/network/settings", json={"provider": "glinet", "glinet_password": "x"})
    r = await admin.post("/api/network/priority", json={"order": ["modem", "wan"]})
    assert r.status_code == 200, r.text
    assert calls[-1] == ("kmwan", "set_config", {"mode": 0, "interfaces": [
        {"interface": "modem_0001", "metric": 1}, {"interface": "wan", "metric": 2},
        {"interface": "wwan", "metric": 3}, {"interface": "tethering", "metric": 4}]})
    audit = (await admin.get("/api/audit")).json()
    assert any(e["action"] == "network.priority_changed" for e in (audit["items"] if isinstance(audit, dict) else audit))

    # Family members cannot change it, and admins can turn the feature off.
    r = await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "family-pass-1", "role": "adult"})
    kid = await make_client("kid", "family-pass-1")
    assert (await kid.post("/api/network/priority", json={"order": ["wan"]})).status_code == 403
    await admin.put("/api/modules/network/settings", json={"allow_priority_change": False})
    r = await admin.post("/api/network/priority", json={"order": ["wan"]})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "priority_locked"


async def _noop():
    return None


def test_sim_order_conflict():
    now = ["wan", "modem_0001_s1", "modem_0001_s2", "wwan"]
    assert glinet.sim_order_conflict(["modem_0001_s1", "modem_0001_s2", "wan", "wwan"], now) is None
    assert glinet.sim_order_conflict(["modem_0001_s2", "wan", "modem_0001_s1"], now) == ("modem_0001_s2", "modem_0001_s1")
    assert glinet.sim_order_conflict(["wwan", "wan"], now) is None
