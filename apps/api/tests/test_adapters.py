"""Real-device adapters, tested against recorded/plausible answers (no hardware needed)."""

import hashlib
import json

import httpx
import pytest

from rvcc.adapters import AdapterError, glinet, starlink, unifi


# ---- GL.iNet ----------------------------------------------------------------------------
def test_crypt_matches_openssl():
    # Expected values from `openssl passwd -1/-5/-6 -salt abcdefgh goodpass`, what the router computes.
    assert glinet.crypt_password("goodpass", "abcdefgh", 1) == "$1$abcdefgh$v96u4XSC64dcnJJB5jIsN1"
    assert glinet.crypt_password("goodpass", "abcdefgh", 5) == "$5$abcdefgh$03uhGRLrwSuwpzVaNHKzQEUZTLv1f0tsBMCGSmdTaf."
    assert glinet.crypt_password("goodpass", "abcdefgh", 6).startswith("$6$abcdefgh$D4TJEEDCRrA1cKx2sWEjSxohABdPtJb8")


SYSTEM_STATUS = {"network": [
    {"online": True, "up": False, "interface": "tethering"},
    {"online": True, "up": True, "interface": "wan6"},
    {"online": True, "up": False, "interface": "wwan"},
    {"online": True, "up": True, "interface": "wan"},
    {"online": True, "up": True, "interface": "modem_0001_s1_6"},
    {"online": True, "up": True, "interface": "modem_0001_s1"},
]}
MODEM = {"modems": [{"current_sim_slot": 1, "simcard": [
    {"slot": 1, "strength": 4, "technology": 5, "name": "T-Mobile", "status": 6, "traffic_total": 14788556},
    {"slot": 2, "status": 9}]}]}


def fake_router(password="goodpass", calls=None):
    state = {"nonce": "n0nce", "sid": None}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        m, p = body["method"], body["params"]
        if calls is not None:
            calls.append(m if m != "call" else f"{p[1]}.{p[2]}")
        if m == "challenge":
            return httpx.Response(200, json={"id": body["id"], "result": {"salt": "abcdefgh", "alg": 1, "nonce": state["nonce"], "hash-method": "md5"}})
        if m == "login":
            crypted = glinet.crypt_password(password, "abcdefgh", 1)
            ok = p["hash"] == hashlib.md5(f"root:{crypted}:{state['nonce']}".encode()).hexdigest()
            if not ok:
                return httpx.Response(200, json={"id": body["id"], "error": {"code": -32000, "message": "Access denied"}})
            state["sid"] = "sid-1"
            return httpx.Response(200, json={"id": body["id"], "result": {"sid": "sid-1"}})
        if m == "call":
            if p[0] != state["sid"]:
                return httpx.Response(200, json={"id": body["id"], "error": {"code": -32000, "message": "Access denied"}})
            result = {("system", "get_status"): SYSTEM_STATUS, ("modem", "get_status"): MODEM}.get((p[1], p[2]))
            if result is None:
                return httpx.Response(200, json={"id": body["id"], "error": {"code": -32601, "message": "Method not found"}})
            return httpx.Response(200, json={"id": body["id"], "result": result})
        return httpx.Response(404)

    return httpx.MockTransport(handler), state


async def test_glinet_login_and_read():
    calls: list = []
    transport, state = fake_router(calls=calls)
    c = glinet.GlinetClient("http://router", "root", "goodpass", transport=transport)
    assert await c.call("system", "get_status") == SYSTEM_STATUS
    assert await c.try_call("kmwan", "get_status") is None  # missing on this firmware: tolerated
    state["sid"] = "rotated"  # session expired on the router: logs in again once
    assert await c.call("modem", "get_status") == MODEM
    assert calls.count("login") == 2
    await c.aclose()


async def test_glinet_wrong_password():
    transport, _ = fake_router(password="other")
    c = glinet.GlinetClient("http://router", "root", "goodpass", transport=transport)
    with pytest.raises(AdapterError, match="username or password"):
        await c.call("system", "get_status")
    await c.aclose()


def test_glinet_summary_priority_and_failover():
    labels = glinet.parse_label_map("wan=Starlink, modem=Cellular")
    v = glinet.summarize(SYSTEM_STATUS, labels, None, MODEM)
    assert v["active_wan"] == "Starlink" and not v["failover_active"]
    assert [w["state"] for w in v["wans"]] == ["up", "up"]
    assert v["cellular"]["carrier"] == "T-Mobile" and v["cellular"]["technology"] == "5G" and v["cellular"]["bars"] == 4

    down = {"network": [{"interface": "wan", "up": True, "online": False}, {"interface": "modem_0001_s1", "up": True, "online": True}]}
    v = glinet.summarize(down, labels)
    assert v["active_wan"] == "Cellular" and v["failover_active"] is True
    assert v["wans"][0]["state"] == "no_internet"


def test_glinet_unknown_interface():
    v = glinet.summarize(SYSTEM_STATUS, glinet.parse_label_map("secondwan=Campground Wi-Fi"))
    assert v["wans"][0]["state"] == "unknown" and v["active_wan"] is None


# ---- Starlink ---------------------------------------------------------------------------
RAW_DISH = {
    "status": {"state": "CONNECTED", "pop_ping_latency_ms": 31.24, "pop_ping_drop_rate": 0.002,
               "downlink_throughput_bps": 152_400_000.0, "uplink_throughput_bps": 12_000_000.0,
               "fraction_obstructed": 0.0123, "currently_obstructed": False, "uptime": 3600,
               "software_version": "2026.11.1", "gps_sats": 14, "software_update_reboot_ready": False},
    "obstruction": {"obstruction_interval": float("nan")},
    "alerts": {"alert_motors_stuck": False, "alert_thermal_throttle": True},
    "location": {"latitude": 38.57, "longitude": -109.55, "altitude": 1230.0},
}


def test_starlink_summary():
    v = starlink.summarize(RAW_DISH)
    assert v["connected"] and v["latency_ms"] == 31.2 and v["down_mbps"] == 152.4 and v["up_mbps"] == 12.0
    assert v["obstructed_pct"] == 1.2 and v["alerts"] == ["thermal_throttle"]
    assert v["obstruction_interval_s"] is None  # NaN is dropped
    assert starlink.location_of(RAW_DISH) == {"latitude": 38.57, "longitude": -109.55, "altitude": 1230.0}
    assert starlink.location_of({**RAW_DISH, "location": {"latitude": None, "longitude": None}}) is None


async def test_starlink_unreachable_is_a_clear_error():
    with pytest.raises(AdapterError, match="not reachable|did not answer"):
        await starlink.read("127.0.0.1:1", timeout=10)


# ---- UniFi ------------------------------------------------------------------------------
def fake_controller(classic=True, key="k"):
    prefix = "/integration/v1" if classic else "/proxy/network/integration/v1"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("X-API-KEY") != key:
            return httpx.Response(401)
        path = request.url.path
        if not path.startswith(prefix):
            return httpx.Response(404)
        path = path[len(prefix):]
        if path == "/sites":
            return httpx.Response(200, json={"data": [{"id": "s1", "name": "Default", "internalReference": "default"}]})
        if path == "/sites/s1/devices":
            return httpx.Response(200, json={"data": [
                {"id": "d1", "name": "Front AP", "model": "U6 Lite", "state": "ONLINE", "features": ["accessPoint"]},
                {"id": "d2", "name": "Rear AP", "model": "U6 Lite", "state": "OFFLINE", "features": ["accessPoint"]},
            ]})
        if path == "/sites/s1/clients":
            return httpx.Response(200, json={"data": [
                {"id": "c1", "type": "WIRELESS", "uplinkDeviceId": "d1"},
                {"id": "c2", "type": "WIRELESS", "uplinkDeviceId": "d1"},
                {"id": "c3", "type": "WIRED"},
            ]})
        if path == "/sites/s1/devices/d1/statistics/latest":
            return httpx.Response(200, json={"uptimeSec": 7200, "cpuUtilizationPct": 4.5})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


@pytest.mark.parametrize("classic", [True, False])
async def test_unifi_reads_devices_and_clients(classic):
    c = unifi.UnifiClient("https://ctl", "k", transport=fake_controller(classic))
    site = unifi.pick_site(await c.sites(), "default")
    devices = await c.devices(site["id"])
    clients = await c.clients(site["id"])
    stats = {d["id"]: await c.device_stats(site["id"], d["id"]) for d in devices}
    v = unifi.summarize(devices, clients, stats)
    assert v["aps_online"] == 1 and v["aps_total"] == 2 and v["clients_total"] == 3 and v["clients_wireless"] == 2
    front = v["devices"][0]
    assert (front["name"], front["clients"], front["uptime_s"], front["state"]) == ("Front AP", 2, 7200, "online")
    await c.aclose()


async def test_unifi_bad_key():
    c = unifi.UnifiClient("https://ctl", "wrong", transport=fake_controller())
    with pytest.raises(AdapterError, match="API key"):
        await c.sites()
    await c.aclose()


def test_unifi_site_choice():
    sites = [{"id": "a", "name": "Default"}, {"id": "b", "name": "RV"}]
    assert unifi.pick_site(sites, "rv")["id"] == "b"
    assert unifi.pick_site(sites, "default")["id"] == "a"
    with pytest.raises(AdapterError, match="No site"):
        unifi.pick_site(sites, "cabin")
