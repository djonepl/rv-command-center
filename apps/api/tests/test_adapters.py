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
    assert v["download_mb"] is None and v["power_w"] is None  # no history on this read
    h = starlink.summarize({**RAW_DISH, "history": {"mean_power": 52.34, "download_bytes": 2_500_000, "upload_bytes": 0}})
    assert h["power_w"] == 52.3 and h["download_mb"] == 2.5 and h["upload_mb"] == 0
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


# ---- gpsd -------------------------------------------------------------------------------
import asyncio  # noqa: E402

from rvcc.adapters import gpsd  # noqa: E402

TPV_NOFIX = {"class": "TPV", "mode": 1}
TPV_FIX = {"class": "TPV", "mode": 3, "lat": 44.4280, "lon": -110.5885, "altMSL": 2240.0, "speed": 25.0,
           "track": 92.5, "epx": 3.0, "epy": 4.0, "time": "2026-12-09T20:00:00.000Z"}


async def fake_gpsd(lines):
    async def handle(reader, writer):
        await reader.readline()  # ?WATCH
        for line in lines:
            writer.write((json.dumps(line) + "\n").encode())
            await writer.drain()
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.2)
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, f"127.0.0.1:{server.sockets[0].getsockname()[1]}"


async def test_gpsd_fix():
    server, target = await fake_gpsd([{"class": "VERSION"}, TPV_NOFIX, TPV_FIX])
    async with server:
        fix = await gpsd.read_fix(target, timeout=3)
    assert (fix["latitude"], fix["longitude"], fix["mode"]) == (44.428, -110.5885, 3)
    assert fix["speed_kph"] == 90.0 and fix["accuracy_m"] == 5.0 and fix["heading"] == 92.5


async def test_gpsd_no_fix_and_unreachable():
    server, target = await fake_gpsd([TPV_NOFIX, TPV_NOFIX])
    async with server:
        with pytest.raises(AdapterError, match="no position fix"):
            await gpsd.read_fix(target, timeout=1)
    with pytest.raises(AdapterError, match="not reachable"):
        await gpsd.read_fix("127.0.0.1:1", timeout=1)


def test_gpsd_target_parsing():
    assert gpsd.parse_target("10.100.0.254") == ("10.100.0.254", 2947)
    assert gpsd.parse_target("10.100.0.254:5555") == ("10.100.0.254", 5555)


# ---- UniFi classic (username/password) --------------------------------------------------
def fake_classic_controller():
    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        if p == "/api/login":
            ok = json.loads(request.content) == {"username": "viewer", "password": "pw", "remember": False}
            return httpx.Response(200 if ok else 400, json={"meta": {"rc": "ok" if ok else "error"}, "data": []},
                                  headers={"set-cookie": "unifises=abc; Path=/"} if ok else {})
        if p == "/api/logout":
            return httpx.Response(200, json={"data": []})
        if request.headers.get("cookie") != "unifises=abc":
            return httpx.Response(401)
        if p == "/api/s/default/stat/device":
            return httpx.Response(200, json={"meta": {"rc": "ok"}, "data": [
                {"_id": "a1", "mac": "aa", "name": "Front AP", "model": "U6IW", "type": "uap", "state": 1, "uptime": 99, "num_sta": 2},
                {"_id": "a2", "mac": "bb", "name": "Rear AP", "model": "U6IW", "type": "uap", "state": 0},
            ]})
        if p == "/api/s/default/stat/sta":
            return httpx.Response(200, json={"meta": {"rc": "ok"}, "data": [
                {"mac": "c1", "ap_mac": "aa", "is_wired": False}, {"mac": "c2", "ap_mac": "aa", "is_wired": False},
                {"mac": "c3", "is_wired": True},
            ]})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def test_unifi_classic_login():
    c = unifi.LegacyUnifiClient("https://ctl:8443", "viewer", "pw", transport=fake_classic_controller())
    await c.login()
    v = unifi.summarize_legacy(await c.devices("default"), await c.clients("default"))
    await c.aclose()
    assert (v["aps_online"], v["aps_total"], v["clients_total"], v["clients_wireless"]) == (1, 2, 3, 2)
    assert v["devices"][0]["clients"] == 2 and v["devices"][1]["state"] == "offline"


async def test_unifi_classic_bad_password():
    c = unifi.LegacyUnifiClient("https://ctl:8443", "viewer", "nope", transport=fake_classic_controller())
    with pytest.raises(AdapterError, match="username or password"):
        await c.login()
    await c.aclose()


# GL-X3000 (Spitz AX) multi-WAN shapes: get_config mode 0 = failover, lower metric = higher
# priority; get_status status_v4 0 = online.
def test_glinet_router_priority_moves_in_use():
    labels = glinet.parse_label_map("wan=Starlink, modem=Cellular, wwan=Wi-Fi repeater")
    cfg = {"mode": 0, "interfaces": [{"interface": "wan", "metric": 2}, {"interface": "modem_0001", "metric": 1},
                                     {"interface": "wwan", "metric": 3}]}
    health = {"interfaces": [{"interface": "wan", "status_v4": 0}, {"interface": "modem_0001_s1", "status_v4": 0},
                             {"interface": "wwan", "status_v4": 1}]}
    v = glinet.summarize(SYSTEM_STATUS, labels, health, MODEM, cfg)
    assert v["active_wan"] == "Cellular" and not v["failover_active"] and v["priority_source"] == "router"
    assert [w["name"] for w in v["wans"]] == ["Cellular", "Starlink", "Wi-Fi repeater"]
    assert [w["in_use"] for w in v["wans"]] == [True, False, False]
    assert [w["priority"] for w in v["wans"]] == [1, 2, 3]

    # Cellular top priority but the router's health check says it has no internet: Starlink takes over.
    sick = {"interfaces": [{"interface": "wan", "status_v4": 0}, {"interface": "modem_0001_s1", "status_v4": 1}]}
    v = glinet.summarize(SYSTEM_STATUS, labels, sick, MODEM, cfg)
    assert v["active_wan"] == "Starlink" and v["failover_active"] is True
    assert v["wans"][0]["state"] == "no_internet"


def test_glinet_router_priority_other_shapes():
    labels = glinet.parse_label_map("wan=Starlink, modem=Cellular")
    uci = {"values": {"global": {"mode": "failover"}, "wan": {"metric": "5"}, "modem_0001": {"metric": "1"}}}
    assert glinet.summarize(SYSTEM_STATUS, labels, None, MODEM, uci)["active_wan"] == "Cellular"
    members = {"mode": 0, "members": [{"interface": "modem_0001", "metric": 9}, {"interface": "wan", "metric": 1}]}
    assert glinet.summarize(SYSTEM_STATUS, labels, None, MODEM, members)["active_wan"] == "Starlink"
    # No router config: settings order, as before.
    v = glinet.summarize(SYSTEM_STATUS, labels, None, MODEM, None)
    assert v["active_wan"] == "Starlink" and v["priority_source"] == "settings"


def test_glinet_load_balance_marks_every_healthy_link():
    labels = glinet.parse_label_map("wan=Starlink, modem=Cellular")
    cfg = {"mode": 1, "interfaces": [{"interface": "wan", "metric": 1}, {"interface": "modem_0001", "metric": 2}]}
    v = glinet.summarize(SYSTEM_STATUS, labels, None, MODEM, cfg)
    assert v["load_balance"] and not v["failover_active"]
    assert [w["in_use"] for w in v["wans"]] == [True, True]


def test_glinet_carrier_from_active_sim_slot():
    # Firmware 4.9: one interface per SIM slot; slot numbers may be strings.
    status = {"network": [{"interface": "wan", "up": True, "online": True},
                          {"interface": "modem_0001_s1", "up": False, "online": False},
                          {"interface": "modem_0001_s2", "up": True, "online": True}]}
    modem = {"modems": [{"simcard": [{"slot": "1", "name": "AT&T", "technology": 4},
                                      {"slot": "2", "name": "T-Mobile", "technology": 5, "strength": "3"}]}]}
    labels = glinet.parse_label_map("modem=Cellular, wan=Starlink")
    v = glinet.summarize(status, labels, None, modem)
    assert v["active_wan"] == "Cellular"
    assert v["cellular"]["carrier"] == "T-Mobile" and v["cellular"]["technology"] == "5G" and v["cellular"]["bars"] == 3
    assert v["wans"][0]["carrier"] == "T-Mobile" and v["wans"][1]["carrier"] is None

    # A line per SIM names each one's carrier.
    per_sim = glinet.parse_label_map("modem_0001_s1=SIM 1, modem_0001_s2=SIM 2")
    v = glinet.summarize(status, per_sim, None, modem)
    assert [w["carrier"] for w in v["wans"]] == ["AT&T", "T-Mobile"] and v["active_wan"] == "SIM 2"


def test_glinet_throughput_from_clients():
    clients = {"clients": [{"online": True, "rx": "1250000", "tx": 125000},
                           {"online": True, "rx": 250000, "tx": "0"},
                           {"online": False, "rx": 9_000_000, "tx": 9_000_000}]}
    assert glinet.throughput(clients) == (12.0, 1.0)
    assert glinet.throughput({"clients": [{"online": True, "mac": "x"}]}) is None
    assert glinet.throughput(None) is None
