"""GL.iNet firmware 4.x JSON-RPC client (tested shape: GL-X3000 "Spitz AX").

Login is challenge/response: the router sends a salt, crypt algorithm and nonce; we
crypt the password with that salt, then send hash(username:crypted:nonce). The password
itself is never sent. Only read methods are called.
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
            "signal_dbm": _signal(modem) if key.startswith("modem") else None,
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
        "cellular": _cellular(modem),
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


def _first_sim(modem: Any) -> dict:
    if not isinstance(modem, dict):
        return {}
    for m in modem.get("modems") or [modem]:
        for sim in (m or {}).get("simcard") or []:
            if isinstance(sim, dict) and sim.get("slot") == (m or {}).get("current_sim_slot", sim.get("slot")):
                return {**sim, **{k: v for k, v in (m or {}).items() if k in ("signal", "network_type")}}
    return modem.get("signal") if isinstance(modem.get("signal"), dict) else {}


def _signal(modem: Any) -> float | None:
    sim = _first_sim(modem)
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


def _cellular(modem: Any) -> dict | None:
    sim = _first_sim(modem)
    if not sim:
        return None
    tech = sim.get("technology")
    return {
        "carrier": sim.get("name") or sim.get("carrier") or sim.get("operator"),
        "technology": _TECH.get(tech, str(tech)) if isinstance(tech, int) else tech,
        "bars": sim.get("strength") if isinstance(sim.get("strength"), int) else None,
        "signal_dbm": _signal(modem),
        "traffic_bytes": sim.get("traffic_total"),
    }
