"""Data usage per connection: turning router counters into hourly buckets, and summing them.

Two counters, best first:
- the router's per-SIM traffic counter (modem.get_traffic_config), the same number its own data
  limit uses, so a SIM's usage is counted even while it is not the RV's main link;
- every connected device's byte totals (clients.get_list), whose growth is credited to the link in
  use at the time. This misses traffic of the router itself (updates, health checks) and can
  undercount when hardware acceleration bypasses the router's counters.

Counters are compared between polls in memory. After a restart the first poll only takes a
baseline, so nothing is counted twice. A counter that goes backwards (router reboot, monthly reset,
device forgotten) counts from zero.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import UsageHour

# Anything faster than this between two polls is a counter glitch, not traffic.
MAX_BITS_PER_SECOND = 2.5e9


@dataclass
class Delta:
    rx: int = 0
    tx: int = 0

    @property
    def total(self) -> int:
        return self.rx + self.tx


@dataclass
class Meter:
    clients: dict[str, tuple[int, int]] | None = None
    sims: dict[int, int] = field(default_factory=dict)
    at: datetime | None = None

    def step(self, now: datetime, clients: dict[str, tuple[int, int]] | None,
             sims: dict[int, int]) -> tuple[Delta, dict[int, int]]:
        """New counter readings -> (device traffic since the last poll, {slot: SIM bytes since then})."""
        first = self.at is None
        cap = max(1.0, (now - self.at).total_seconds() if self.at else 1.0) * MAX_BITS_PER_SECOND / 8
        dev = Delta()
        if clients is not None and self.clients is not None:
            for key, (rx, tx) in clients.items():
                before = self.clients.get(key)
                if before is None:
                    continue  # a device seen for the first time: its old total is not this poll's traffic
                drx, dtx = _grow(before[0], rx), _grow(before[1], tx)
                if drx + dtx <= cap:
                    dev.rx += drx
                    dev.tx += dtx
        sim_delta: dict[int, int] = {}
        if not first:
            for slot, total in sims.items():
                if slot in self.sims:
                    d = _grow(self.sims[slot], total)
                    if 0 < d <= cap:
                        sim_delta[slot] = d
        if clients is not None:
            self.clients = clients
        self.sims = {**self.sims, **sims}
        self.at = now
        return dev, sim_delta


def _grow(before: int, now: int) -> int:
    return now - before if now >= before else now


@dataclass
class Credit:
    key: str
    name: str
    rx: int
    tx: int
    source: str

    @property
    def total(self) -> int:
        return self.rx + self.tx


def sim_line(slot: int, labels: list[tuple[str, str]], carriers: dict[int, str]) -> tuple[str, str]:
    """The usage line for one SIM: its own configured line (modem_0001_s2=T-Mobile), or the carrier name."""
    for key, label in labels:
        if key.startswith("modem") and key.endswith(f"_s{slot}"):
            return key, label
    return f"modem:s{slot}", carriers.get(slot) or f"SIM {slot}"


def attribute(value: dict, labels: list[tuple[str, str]], dev: Delta, sim_delta: dict[int, int],
              have_sim_counters: bool, carriers: dict[int, str], source: str = "clients") -> list[Credit]:
    """Who used what since the last poll."""
    out: list[Credit] = []
    for slot, n in sim_delta.items():
        key, name = sim_line(slot, labels, carriers)
        out.append(Credit(key, name, n, 0, "sim"))  # the SIM counter has no down/up split
    if dev.total <= 0:
        return out
    in_use = [w for w in value.get("wans", []) if w.get("in_use")]
    if not in_use:
        return out
    if len(in_use) > 1:
        out.append(Credit("balanced", "Load balanced (split unknown)", dev.rx, dev.tx, source))
        return out
    w = in_use[0]
    key = str(w.get("interface") or w.get("name"))
    if key.startswith("modem") and have_sim_counters:
        return out  # the SIM counter already has it, router traffic included
    out.append(Credit(key, str(w.get("name") or key), dev.rx, dev.tx, source))
    return out


async def record(db: AsyncSession, now: datetime, credits: list[Credit]) -> None:
    hour = now.replace(minute=0, second=0, microsecond=0)
    for c in credits:
        if c.total <= 0:
            continue
        stmt = insert(UsageHour).values(hour=hour, conn_key=c.key[:64], name=c.name[:80], rx_bytes=c.rx,
                                        tx_bytes=c.tx, total_bytes=c.total, source=c.source)
        await db.execute(stmt.on_conflict_do_update(
            index_elements=[UsageHour.hour, UsageHour.conn_key],
            set_={"rx_bytes": UsageHour.rx_bytes + c.rx, "tx_bytes": UsageHour.tx_bytes + c.tx,
                  "total_bytes": UsageHour.total_bytes + c.total, "name": c.name[:80], "source": c.source}))


def zone(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def cycle_start(today: date, day: int) -> date:
    """First day of the billing cycle that contains today (cycles start on `day` of each month)."""
    if today.day >= day:
        return today.replace(day=day)
    prev = today.replace(day=1) - timedelta(days=1)
    return prev.replace(day=min(day, 28))


def parse_limits(spec: str) -> dict[str, float]:
    """"AT&T=100, T-Mobile=50" -> {"at&t": 100.0, "t-mobile": 50.0} (GB per billing cycle)."""
    out = {}
    for part in spec.split(","):
        name, _, gb = part.rpartition("=")
        try:
            if name.strip():
                out[name.strip().lower()] = float(gb)
        except ValueError:
            continue
    return out


GB = 1e9


async def summary(db: AsyncSession, *, tz: str, days: int, cycle_day: int, limits: dict[str, float],
                  router_limits: dict[str, float], now: datetime, order: list[str]) -> dict:
    z = zone(tz)
    today = now.astimezone(z).date()
    start_cycle = cycle_start(today, cycle_day)
    first_day = min(start_cycle, today - timedelta(days=days - 1), today - timedelta(days=6))
    since = datetime.combine(first_day, datetime.min.time(), z)
    rows = (await db.execute(select(UsageHour).where(UsageHour.hour >= since).order_by(UsageHour.hour))).scalars().all()

    conns: dict[str, dict] = {}
    daily: dict[date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in rows:
        d = r.hour.astimezone(z).date()
        c = conns.setdefault(r.conn_key, {"key": r.conn_key, "today": 0, "week": 0, "cycle": 0, "range": 0,
                                          "rx": 0, "tx": 0})
        c["name"], c["source"] = r.name, r.source  # latest wins
        daily[d][r.conn_key] += r.total_bytes
        if d == today:
            c["today"] += r.total_bytes
        if d > today - timedelta(days=7):
            c["week"] += r.total_bytes
        if d >= start_cycle:
            c["cycle"] += r.total_bytes
            c["rx"] += r.rx_bytes
            c["tx"] += r.tx_bytes
        if d > today - timedelta(days=days):
            c["range"] += r.total_bytes

    def rank(c: dict) -> tuple[int, str]:
        pos = next((i for i, k in enumerate(order) if c["key"] == k or c["key"].startswith(k + ":")), len(order))
        return pos, c["key"]

    out = []
    for c in sorted(conns.values(), key=rank):
        limit = limits.get(c["name"].lower(), router_limits.get(c["key"]))
        gb = round(c["cycle"] / GB, 2)
        out.append({
            "key": c["key"], "name": c["name"], "source": c["source"],
            "today_gb": round(c["today"] / GB, 2), "week_gb": round(c["week"] / GB, 2), "cycle_gb": gb,
            "range_gb": round(c["range"] / GB, 2),
            "cycle_down_gb": round(c["rx"] / GB, 2) if c["source"] != "sim" else None,
            "cycle_up_gb": round(c["tx"] / GB, 2) if c["source"] != "sim" else None,
            "limit_gb": limit, "limit_pct": round(100 * gb / limit) if limit else None,
        })
    total = {k: round(sum(c[k] for c in out), 2) for k in ("today_gb", "week_gb", "cycle_gb", "range_gb")}
    days_out = []
    for i in range(days - 1, -1, -1):
        d = today - timedelta(days=i)
        by = daily.get(d, {})
        days_out.append({"date": d.isoformat(), "total_gb": round(sum(by.values()) / GB, 3),
                         "by": {k: round(v / GB, 3) for k, v in by.items()}})
    return {"connections": out, "total": total, "daily": days_out, "days": days,
            "cycle_start": start_cycle.isoformat(), "cycle_day": cycle_day, "today": today.isoformat(),
            "tracking_since": rows[0].hour.isoformat() if rows else None}
