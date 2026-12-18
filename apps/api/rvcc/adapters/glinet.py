"""GL.iNet firmware 4.x JSON-RPC client (tested shape: GL-X3000 "Spitz AX").

Login is challenge/response: the router sends a salt, crypt algorithm and nonce; we
crypt the password with that salt, then send hash(username:crypted:nonce). The password
itself is never sent. Read methods only, except kmwan.set_config, which the network module
calls when an admin changes the connection priority (see failover_payload).
"""

import hashlib
import logging
from typing import Any

import httpx
from passlib.hash import md5_crypt, sha256_crypt, sha512_crypt

from . import AdapterError

log = logging.getLogger("rvcc.adapters.glinet")


def crypt_password(password: str, salt: str, alg: int) -> str:
    """Unix crypt() as the router computes it: 1 = MD5, 5 = SHA-256, 6 = SHA-512 (5000 rounds)."""
    if alg == 1:
        return md5_crypt.using(salt=salt).hash(password)
    if alg == 5:
        return sha256_crypt.using(salt=salt, rounds=5000).hash(password)
    if alg == 6:
        return sha512_crypt.using(salt=salt, rounds=5000).hash(password)
    raise AdapterError(f"Router asked for an unknown password algorithm ({alg}).")


def login_hash(username: str, crypted: str, nonce: str, method: str = "md5") -> str:
    method = (method or "md5").lower()
    if method not in ("md5", "sha256", "sha512"):
        method = "md5"
    return hashlib.new(method, f"{username}:{crypted}:{nonce}".encode()).hexdigest()


class GlinetClient:
    def __init__(self, base_url: str, username: str, password: str, *, verify_tls: bool = False,
                 timeout: float = 8.0, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.url = base_url.rstrip("/") + "/rpc"
        self.username = username
        self.password = password
        self.sid: str | None = None
        self._http = httpx.AsyncClient(verify=verify_tls, timeout=timeout, transport=transport)
        self._id = 0

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _rpc(self, method: str, params: Any) -> Any:
        self._id += 1
        try:
            r = await self._http.post(self.url, json={"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        except httpx.HTTPError as exc:
            raise AdapterError(f"Router not reachable at {self.url}: {exc.__class__.__name__}") from exc
        if r.status_code != 200:
            raise AdapterError(f"Router answered HTTP {r.status_code}.")
        body = r.json()
        if "error" in body and body["error"]:
            err = body["error"]
            code = err.get("code") if isinstance(err, dict) else None
            msg = err.get("message") if isinstance(err, dict) else str(err)
            raise _RpcError(code, msg or "error")
        return body.get("result")

    async def login(self) -> None:
        ch = await self._rpc("challenge", {"username": self.username})
        if not isinstance(ch, dict) or "nonce" not in ch:
            raise AdapterError("Unexpected login challenge from the router. Is this GL.iNet firmware 4.x?")
        crypted = crypt_password(self.password, ch.get("salt", ""), int(ch.get("alg", 1)))
        try:
            res = await self._rpc("login", {"username": self.username,
                                            "hash": login_hash(self.username, crypted, ch["nonce"], ch.get("hash-method", "md5"))})
        except _RpcError as exc:
            raise AdapterError("Router rejected the username or password." if exc.code in (-32000, -32001, -32002)
                               else f"Router login failed: {exc}") from exc
        self.sid = (res or {}).get("sid")
        if not self.sid:
            raise AdapterError("Router login returned no session.")

    async def call(self, module: str, method: str, params: dict | None = None) -> Any:
        if not self.sid:
            await self.login()
        try:
            return await self._rpc("call", [self.sid, module, method, params or {}])
        except _RpcError as exc:
            if exc.code == -32000:  # access denied: session expired; log in again once
                await self.login()
                return await self._rpc("call", [self.sid, module, method, params or {}])
            raise AdapterError(f"{module}.{method}: {exc}") from exc

    async def try_call(self, module: str, method: str, params: dict | None = None) -> Any:
        """Like call(), but returns None for methods this firmware does not have."""
        try:
            return await self.call(module, method, params)
        except AdapterError as exc:
            if isinstance(exc.__cause__, _RpcError):
                log.debug("glinet %s.%s unavailable: %s", module, method, exc)
                return None
            raise


class _RpcError(Exception):
    def __init__(self, code: int | None, message: str) -> None:
        super().__init__(f"{message} ({code})" if code is not None else message)
        self.code = code


# ---- interpretation -------------------------------------------------------------------
def parse_label_map(spec: str) -> list[tuple[str, str]]:
    """"wan=Starlink, modem=Cellular" -> [("wan", "Starlink"), ("modem", "Cellular")], in priority order."""
    out = []
    for part in spec.split(","):
        if "=" in part:
            iface, label = part.split("=", 1)
            if iface.strip():
                out.append((iface.strip(), label.strip() or iface.strip()))
    return out


def _matches(interface: str, key: str) -> bool:
    # "modem" matches modem_0001_s1; never the IPv6 twins (wan6, modem_..._6).
    if interface.endswith("6") and not key.endswith("6"):
        return False
    return interface == key or interface.startswith(key + "_")


def interfaces_from_status(status: dict | None) -> dict[str, dict]:
    """system.get_status -> {"wan": {"up": True, "online": True}, ...} (IPv4 interfaces only)."""
    nets = (status or {}).get("network") or []
    return {n["interface"]: n for n in nets if isinstance(n, dict) and "interface" in n}


def summarize(status: dict | None, labels: list[tuple[str, str]], kmwan: Any = None, modem: Any = None,
              kmwan_config: Any = None) -> dict:
    """Build the network.status value from router answers.

    The router's own multi-WAN settings (kmwan.get_config) decide the priority order when it
    answers, so changing the order in the router's admin page moves "In use" here too. The
    configured label order is the fallback.
    """
    ifaces = interfaces_from_status(status)
    slot = _active_slot(ifaces)
    cellular = _cellular(modem, slot)
    health = _kmwan_health(kmwan)
    mode, router_order = _kmwan_order(kmwan_config)
    wans = []
    for prio, (key, label) in enumerate(labels, start=1):
        matched = [v for k, v in ifaces.items() if _matches(k, key)]
        up = any(bool(m.get("up")) for m in matched)
        online = any(bool(m.get("online")) and bool(m.get("up")) for m in matched)
        healthy = [ok for k, ok in health.items() if _related(k, key)]
        if online and healthy and not any(healthy):
            online = False  # the router's own health check says this link has no internet
        wans.append({
            "name": label, "interface": key, "priority": prio,
            "state": "up" if online else ("no_internet" if up else "down") if matched else "unknown",
            "latency_ms": None, "loss_pct": None, "down_mbps": None, "up_mbps": None,
            "signal_dbm": (cellular or {}).get("signal_dbm") if key.startswith("modem") else None,
            "carrier": _carrier_for(key, modem, slot, cellular),
            "technology": (cellular or {}).get("technology") if key.startswith("modem") else None,
        })
    if router_order:
        def rank(w: dict) -> tuple[int, int]:
            pos = next((i for i, k in enumerate(router_order) if _related(k, w["interface"])), len(router_order))
            return (pos, w["priority"])
        wans.sort(key=rank)
        for i, w in enumerate(wans, start=1):
            w["priority"] = i
    load_balance = mode == "balance"
    explicit = _kmwan_active(kmwan)
    if explicit:
        active = next((w["name"] for w in wans if _related(explicit, w["interface"])), None)
    else:
        active = next((w["name"] for w in wans if w["state"] == "up"), None)
    for w in wans:
        w["in_use"] = w["state"] == "up" if load_balance else w["name"] == active
    return {
        "active_wan": active,
        "failover_active": not load_balance and active is not None and bool(wans) and active != wans[0]["name"],
        "load_balance": load_balance,
        "priority_source": "router" if router_order else "settings",
        "wans": wans,
        "cellular": cellular,
    }


def _related(a: str, b: str) -> bool:
    """Router names and configured keys can be more or less specific (modem vs modem_0001_s1)."""
    return _matches(a, b) or _matches(b, a)


def _int(v: Any) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _kmwan_order(cfg: Any) -> tuple[str | None, list[str]]:
    """kmwan.get_config -> ("failover" | "balance" | None, interfaces by priority, best first).

    Seen shapes: {"mode": 0, "interfaces"|"members": [{"interface": "wan", "metric": 3}, ...]}
    (GL-X3000, mode 0 = failover) and UCI-style {"values": {"global": {"mode": ...}, "wan": {"metric": "3"}}}.
    Lower metric = higher priority. Without metrics the list order is used.
    """
    if not isinstance(cfg, dict):
        return None, []
    values = cfg.get("values") if isinstance(cfg.get("values"), dict) else None
    raw_mode = cfg.get("mode", ((values or {}).get("global") or {}).get("mode") if values else None)
    if isinstance(raw_mode, str) and not raw_mode.strip().isdigit():
        m = raw_mode.lower().replace("_", "").replace("-", "").replace(" ", "")
        mode = "balance" if "balanc" in m else ("failover" if "failover" in m or "backup" in m else None)
    else:
        mode = {0: "failover", 1: "balance"}.get(_int(raw_mode)) if raw_mode is not None else None
    items: list[tuple[str, int | None, bool]] = []
    members = cfg.get("interfaces") or cfg.get("members") or []
    if isinstance(members, dict):
        members = [{"interface": k, **v} for k, v in members.items() if isinstance(v, dict)]
    if values:
        members = [{"interface": k, **v} for k, v in values.items() if isinstance(v, dict) and k != "global"]
    for m in members if isinstance(members, list) else []:
        if not isinstance(m, dict):
            continue
        name = m.get("interface") or m.get("name")
        if not isinstance(name, str):
            continue
        enabled = str(m.get("enable", m.get("enabled", "1"))).lower() not in ("0", "false")
        metric = _int(m.get("metric", m.get("priority")))
        items.append((name, metric, enabled))
    order = [i for i in items if i[2]]
    if any(i[1] is not None for i in order):
        order.sort(key=lambda i: (i[1] is None, i[1] or 0))
    return mode, [i[0] for i in order]


def _kmwan_health(status: Any) -> dict[str, bool]:
    """kmwan.get_status -> {"wan": True, ...}. status_v4 0 = online, anything else = offline."""
    if not isinstance(status, dict):
        return {}
    items = status.get("interfaces")
    if items is None:
        items = [{"interface": k, **v} for k, v in status.items() if isinstance(v, dict)]
    out = {}
    for it in items if isinstance(items, list) else []:
        if isinstance(it, dict) and isinstance(it.get("interface"), str) and isinstance(it.get("status_v4"), int):
            out[it["interface"]] = it["status_v4"] == 0
    return out


def _kmwan_active(kmwan: Any) -> str | None:
    """An interface multi-WAN explicitly names as in use, if this firmware reports one."""
    if not isinstance(kmwan, dict):
        return None
    for key in ("current_interface", "active_interface", "active_wan", "active_v4"):
        if isinstance(kmwan.get(key), str):
            return kmwan[key]
    for item in kmwan.get("interfaces") or kmwan.get("list") or []:
        if isinstance(item, dict) and (item.get("active") is True or item.get("in_use") is True or item.get("status") == "active"):
            return item.get("interface") or item.get("name")
    return None


def _active_slot(ifaces: dict[str, dict]) -> int | None:
    """modem_0001_s2 up and online -> 2 (firmware 4.9+ names one interface per SIM slot)."""
    best = None
    for name, n in ifaces.items():
        if name.startswith("modem") and not name.endswith("6") and "_s" in name and n.get("up"):
            try:
                slot = int(name.rsplit("_s", 1)[1])
            except ValueError:
                continue
            if n.get("online") or best is None:
                best = slot
    return best


def _modems(modem: Any) -> list[dict]:
    if not isinstance(modem, dict):
        return []
    ms = modem.get("modems")
    if isinstance(ms, dict):
        ms = [ms]
    return [m for m in (ms if isinstance(ms, list) else [modem]) if isinstance(m, dict)]


def _sims(m: dict) -> list[dict]:
    sims = m.get("simcard") or m.get("simcards") or m.get("sims") or []
    if isinstance(sims, dict):
        sims = [{"slot": int(k) if str(k).isdigit() else k, **v} for k, v in sims.items() if isinstance(v, dict)] \
            if all(isinstance(v, dict) for v in sims.values()) else [sims]
    return [x for x in sims if isinstance(x, dict)] if isinstance(sims, list) else []


def _same_slot(a: Any, b: Any) -> bool:
    return a is not None and b is not None and str(a).strip() == str(b).strip()


def _first_sim(modem: Any, slot: int | None = None) -> dict:
    """The SIM in use: the slot the router reports (current_sim_slot, or the online modem_..._sN
    interface), else the only SIM with a carrier name."""
    for m in _modems(modem):
        sims = _sims(m)
        want = m.get("current_sim_slot", m.get("current_sim", slot))
        if want is None:
            want = slot
        pick = next((x for x in sims if _same_slot(x.get("slot", x.get("sim_slot")), want)), None)
        if pick is None:
            named = [x for x in sims if x.get("name") or x.get("carrier") or x.get("operator") or x.get("isp")]
            pick = named[0] if len(named) == 1 else (sims[0] if len(sims) == 1 else None)
        if pick is not None:
            return {**{k: v for k, v in m.items() if k in ("signal", "network_type", "technology", "strength")}, **pick}
    for m in _modems(modem):
        if isinstance(m.get("signal"), dict):
            return m["signal"]
    return {}


def _carrier_name(sim: dict) -> str | None:
    for k in ("name", "carrier", "operator", "isp", "network_name"):
        v = sim.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _carrier_for(key: str, modem: Any, slot: int | None, cellular: dict | None) -> str | None:
    """Carrier for one configured cellular line. A per-slot key (modem_0001_s2) names that SIM."""
    if not key.startswith("modem"):
        return None
    if "_s" in key:
        try:
            want = int(key.rsplit("_s", 1)[1])
        except ValueError:
            want = None
        for m in _modems(modem):
            sim = next((x for x in _sims(m) if _same_slot(x.get("slot", x.get("sim_slot")), want)), None)
            if sim:
                return _carrier_name(sim)
        return None
    return (cellular or {}).get("carrier")


def _signal(modem: Any, slot: int | None = None) -> float | None:
    sim = _first_sim(modem, slot)
    sig = sim.get("signal") if isinstance(sim.get("signal"), dict) else sim
    for key in ("rsrp", "rssi", "RSRP", "RSSI"):
        v = sig.get(key) if isinstance(sig, dict) else None
        try:
            if v is not None:
                return float(v)
        except (TypeError, ValueError):
            pass
    return None


_TECH = {0: "No service", 1: "2G", 2: "3G", 3: "3G", 4: "4G", 5: "5G", 6: "5G"}


def _cellular(modem: Any, slot: int | None = None) -> dict | None:
    sim = _first_sim(modem, slot)
    if not sim:
        return None
    tech = sim.get("technology", sim.get("network_type"))
    bars = sim.get("strength")
    return {
        "carrier": _carrier_name(sim),
        "slot": sim.get("slot", sim.get("sim_slot", slot)),
        "technology": _TECH.get(tech, str(tech)) if isinstance(tech, int) else tech,
        "bars": bars if isinstance(bars, int) else (int(bars) if isinstance(bars, str) and bars.isdigit() else None),
        "signal_dbm": _signal(modem, slot),
        "traffic_bytes": sim.get("traffic_total"),
    }


def _num(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def throughput(clients: Any) -> tuple[float, float] | None:
    """clients.get_list -> (down, up) in Mbps right now: the sum of every online client's rate.

    Client "rx"/"tx" are bytes per second (strings on newer firmware). This is what the RV is
    using at the moment, not what the link could do.
    """
    items = (clients or {}).get("clients") if isinstance(clients, dict) else clients
    if not isinstance(items, list):
        return None
    rows = [c for c in items if isinstance(c, dict) and str(c.get("online", True)).lower() not in ("false", "0")]
    if not any("rx" in c or "tx" in c for c in rows):
        return None
    down = sum(_num(c.get("rx")) for c in rows) * 8 / 1e6
    up = sum(_num(c.get("tx")) for c in rows) * 8 / 1e6
    return round(down, 1), round(up, 1)


# ---- data usage -----------------------------------------------------------------------
def client_totals(clients: Any) -> dict[str, tuple[int, int]] | None:
    """clients.get_list -> {mac: (total_rx, total_tx)}: bytes each device moved since it first joined.

    Offline clients are kept: their counters stay put, so they add nothing, and dropping them
    would look like a reset when they come back. None when this firmware has no totals.
    """
    items = (clients or {}).get("clients") if isinstance(clients, dict) else clients
    if not isinstance(items, list):
        return None
    out = {}
    for i, c in enumerate(items):
        if not isinstance(c, dict) or ("total_rx" not in c and "total_tx" not in c):
            continue
        key = str(c.get("mac") or c.get("ip") or i).lower()
        out[key] = (int(_num(c.get("total_rx"))), int(_num(c.get("total_tx"))))
    return out or None


def modem_buses(status: dict | None, modem: Any) -> list[str]:
    """Bus ids for modem.get_traffic_config: "0001" from modem_0001_s1 (4.9+), the PCI bus (4.8)."""
    out: list[str] = []
    for name in interfaces_from_status(status):
        if name.startswith("modem_") and not name.endswith("6"):
            bus = name.split("_")[1]
            if bus and bus not in out:
                out.append(bus)
    for m in _modems(modem):
        bus = m.get("bus")
        if isinstance(bus, str) and bus and bus not in out:
            out.append(bus)
    return out


def sim_traffic(traffic_cfg: Any, modem: Any = None) -> dict[int, int]:
    """Per-SIM cumulative bytes: {slot: bytes}. The counter the router's own data limit uses.

    modem.get_traffic_config answers {"traffic": [{"slot": 1, "traffic_total": n}]} on 4.9+ and
    flat {"sim1_traffic_total": n} on 4.8. modem.get_status SIM entries with traffic_total fill
    in slots the config call did not give.
    """
    out: dict[int, int] = {}
    if isinstance(traffic_cfg, dict):
        for t in traffic_cfg.get("traffic") or []:
            if isinstance(t, dict) and _int(t.get("slot")) is not None and t.get("traffic_total") is not None:
                out[_int(t["slot"])] = int(_num(t["traffic_total"]))
        for k, v in traffic_cfg.items():
            if k.startswith("sim") and k.endswith("_traffic_total") and _int(k[3:-14]) is not None:
                out.setdefault(_int(k[3:-14]), int(_num(v)))
    for m in _modems(modem):
        for sim in _sims(m):
            slot = _int(sim.get("slot", sim.get("sim_slot")))
            if slot is not None and sim.get("traffic_total") is not None:
                out.setdefault(slot, int(_num(sim["traffic_total"])))
    return out


def sim_carriers(modem: Any) -> dict[int, str]:
    out = {}
    for m in _modems(modem):
        for sim in _sims(m):
            slot, name = _int(sim.get("slot", sim.get("sim_slot"))), _carrier_name(sim)
            if slot is not None and name:
                out[slot] = name
    return out


def sim_limits(traffic_cfg: Any) -> dict[int, float]:
    """Data limits set on the router, in GB per slot (only enabled ones)."""
    if not isinstance(traffic_cfg, dict):
        return {}
    items = [x for x in traffic_cfg.get("limit") or [] if isinstance(x, dict)]
    for k, v in traffic_cfg.items():
        if k.startswith("sim") and k.endswith("_limit") and isinstance(v, dict) and _int(k[3:-6]) is not None:
            items.append({"slot": _int(k[3:-6]), **v})
    scale = {"KB": 1e-6, "MB": 1e-3, "GB": 1, "TB": 1e3}
    out = {}
    for x in items:
        slot, threshold = _int(x.get("slot")), x.get("threshold")
        if slot is None or str(x.get("enable", "")).lower() not in ("1", "true") or threshold is None:
            continue
        out[slot] = round(_num(threshold) * scale.get(str(x.get("unit", "GB")).upper(), 1), 3)
    return out


# ---- changing the failover priority ---------------------------------------------------
def sim_order_conflict(order: list[str], current: list[str]) -> tuple[str, str] | None:
    """Two SIM lines of one modem (modem_0001_s1, modem_0001_s2) asked in the opposite order to now.

    Multi-WAN sees one cellular interface; which SIM it uses is the modem's own setting, so that
    swap cannot be made through the priority. Returns the (first, second) keys as asked, or None.
    """
    def group(k: str) -> str | None:
        return k.rsplit("_s", 1)[0] if k.startswith("modem") and "_s" in k else None

    for i, a in enumerate(order):
        for b in order[i + 1:]:
            if group(a) and group(a) == group(b) and a in current and b in current \
                    and current.index(a) > current.index(b):
                return a, b
    return None


def failover_payload(cfg: Any, order: list[str]) -> dict:
    """kmwan.set_config params that put the router's multi-WAN in `order` (configured keys, best first).

    The GL.iNet web UI sends {"mode": 0, "interfaces": [{"interface", "metric"}]} for every
    interface of get_config, the first one metric 1, the next 2, and so on. Interfaces not named in
    `order` keep their relative order after the named ones. Two keys that are the same router
    interface (modem_0001_s1 and _s2 are both "modem_0001" to multi-WAN) count once.
    """
    if not isinstance(cfg, dict) or not isinstance(cfg.get("interfaces"), list):
        raise AdapterError("The router did not return its multi-WAN settings, so the priority cannot be changed.")
    mode, _ = _kmwan_order(cfg)
    if mode == "balance":
        raise AdapterError("The router is in load balance mode: every link is used at once, so there is no "
                           "priority to change. Switch Multi-WAN to failover in the router first.")
    members = [m for m in cfg["interfaces"] if isinstance(m, dict) and isinstance(m.get("interface"), str)]
    members.sort(key=lambda m: (_int(m.get("metric")) is None, _int(m.get("metric")) or 0))
    names = [m["interface"] for m in members]
    picked: list[str] = []
    for key in order:
        match = next((n for n in names if n not in picked and _related(n, key)), None)
        if match is None and not any(_related(n, key) for n in picked):
            raise AdapterError(f"The router's multi-WAN has no interface for '{key}'.")
        if match is not None:
            picked.append(match)
    final = picked + [n for n in names if n not in picked]
    return {"mode": 0, "interfaces": [{"interface": n, "metric": i} for i, n in enumerate(final, start=1)]}
