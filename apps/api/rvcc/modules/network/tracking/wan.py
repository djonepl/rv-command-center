"""WAN accounting: cumulative interface byte counters -> bytes used, without double counting.

The router reports cumulative rx/tx counters per interface. Usage is the growth between two accepted
samples. The last accepted sample per interface is kept in net_wan_state, and every sample is applied
in ONE transaction together with the hourly totals it adds to, so a crash or restart at any point can
neither lose nor repeat a delta.

Rules (pure, in `account`):
  first sample ever                   baseline: nothing counted (old counters are not today's usage)
  same router timestamp               duplicate: ignored
  older router timestamp, same boot   out of order: ignored
  counter grew                        counted: the difference
  counter went down, same boot        interface reset (reconnect) or wrap: the new value is what
                                      was carried since the reset, so it is counted (never negative)
  different boot_id                   router reboot: counters restarted at 0, so the current values
                                      are the traffic since boot, spread over the time since boot
  faster than max_bps                 counter glitch: nothing counted, the sample becomes the baseline
Deltas that span several hours (collector was down, outage) are spread over those hours in proportion
to time, so a long gap does not show up as a spike in one hour.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import CoverageHourly, WanDaily, WanHourly, WanSample, WanState
from .parse import WanPayload
from .zones import Timeline, as_zone, day_bounds, day_label, local_day

WRAP32 = 2**32


@dataclass
class Prev:
    boot_id: str
    ts: datetime
    rx: int
    tx: int


@dataclass
class Outcome:
    kind: str  # baseline | normal | reset | reboot | glitch
    rx: int = 0
    tx: int = 0
    span_start: datetime | None = None  # the bytes were carried between span_start and the sample time
    elapsed: float | None = None  # seconds since the previous accepted sample (throughput)
    rx_bps: float | None = None
    tx_bps: float | None = None


def _grow(before: int, now: int, seconds: float, max_bytes_per_s: float) -> tuple[int, bool]:
    """(bytes carried, reset?) for one counter of the same boot."""
    if now >= before:
        return now - before, False
    # Went down. A 32-bit counter that wrapped near the top: count across the wrap if plausible.
    if WRAP32 * 3 // 4 <= before < WRAP32 and now < WRAP32 // 4:
        wrapped = WRAP32 - before + now
        if wrapped <= max_bytes_per_s * max(seconds, 1):
            return wrapped, False
    return now, True  # reset: what it shows now was carried since the reset


def account(prev: Prev | None, boot_id: str, ts: datetime, uptime: float | None, rx: int, tx: int,
            max_bps: float) -> Outcome | None:
    """What one new sample means. None = ignore it (duplicate or out of order)."""
    if prev is None:
        return Outcome("baseline")
    max_Bps = max_bps / 8
    if boot_id != prev.boot_id:
        if ts <= prev.ts:  # clock not trustworthy right after boot: start again from here
            return Outcome("baseline")
        start = prev.ts
        if uptime is not None:
            start = max(prev.ts, ts - timedelta(seconds=uptime))
        seconds = max(1.0, (ts - start).total_seconds())
        if (rx + tx) > max_Bps * seconds:
            return Outcome("glitch")
        return Outcome("reboot", rx, tx, start, (ts - prev.ts).total_seconds(), rx * 8 / seconds, tx * 8 / seconds)
    if ts <= prev.ts:
        return None
    seconds = (ts - prev.ts).total_seconds()
    drx, rrx = _grow(prev.rx, rx, seconds, max_Bps)
    dtx, rtx = _grow(prev.tx, tx, seconds, max_Bps)
    if drx + dtx > max_Bps * max(seconds, 1):
        return Outcome("glitch", elapsed=seconds)
    return Outcome("reset" if rrx or rtx else "normal", drx, dtx, prev.ts, seconds, drx * 8 / seconds, dtx * 8 / seconds)


def spread(start: datetime, end: datetime, rx: int, tx: int) -> list[tuple[datetime, int, int, float]]:
    """Split bytes carried between start and end over the UTC hours they cover, by time.
    Integer split; the remainder goes to the last hour, so the parts always add up exactly."""
    if end <= start:
        hour = end.replace(minute=0, second=0, microsecond=0)
        return [(hour, rx, tx, 0.0)]
    total = (end - start).total_seconds()
    out: list[tuple[datetime, int, int, float]] = []
    cur = start
    left_rx, left_tx = rx, tx
    while cur < end:
        hour = cur.replace(minute=0, second=0, microsecond=0)
        nxt = min(end, hour + timedelta(hours=1))
        secs = (nxt - cur).total_seconds()
        if nxt >= end:
            part_rx, part_tx = left_rx, left_tx
        else:
            part_rx, part_tx = int(rx * secs / total), int(tx * secs / total)
        left_rx -= part_rx
        left_tx -= part_tx
        out.append((hour, part_rx, part_tx, secs))
        cur = nxt
    return out


@dataclass
class WanResult:
    counted: dict[str, tuple[int, int]]
    kinds: dict[str, str]
    duplicates: int
    days: set[date]


COVER_GAP_S = 600  # a longer gap between WAN samples is unmonitored time


def split_hours(start: datetime, end: datetime) -> list[tuple[datetime, float]]:
    """[(UTC hour, seconds of start..end in it)]."""
    out = []
    t = start
    while t < end:
        hour = t.replace(minute=0, second=0, microsecond=0)
        nxt = min(end, hour + timedelta(hours=1))
        out.append((hour, (nxt - t).total_seconds()))
        t = nxt
    return out


async def ingest(session: AsyncSession, router_id: str, p: WanPayload, *, max_bps: float, tz: "str | Timeline",
                 commit: bool = True, rebuild: bool = True) -> WanResult:
    """Apply one router sample (see ingest_batch)."""
    return await ingest_batch(session, router_id, [p], max_bps=max_bps, tz=tz, commit=commit, rebuild=rebuild)


async def ingest_batch(session: AsyncSession, router_id: str, payloads: list[WanPayload], *, max_bps: float, tz: "str | Timeline",
                       commit: bool = True, rebuild: bool = True) -> WanResult:
    """Apply router samples in order, in ONE transaction: the counter state rows are locked, every
    sample is judged against the state left by the one before, and the raw samples, the hourly totals
    and the new state are written together. rebuild=False leaves daily rows to the caller."""
    counted: dict[str, tuple[int, int]] = {}
    kinds: dict[str, str] = {}
    duplicates = 0
    days: set[date] = set()
    z = as_zone(tz)
    states = {st.interface: st for st in (await session.execute(
        select(WanState).where(WanState.router_id == router_id).with_for_update())).scalars()}
    samples: list[dict] = []
    hours: dict[tuple[str, datetime], list[float]] = {}
    coverage: dict[datetime, float] = {}
    last_ts = max((st.sample_ts for st in states.values()), default=None)

    def add_hour(iface: str, hour: datetime, rx: int, tx: int, secs: float, o: Outcome) -> None:
        h = hours.setdefault((iface, hour), [0, 0, 0.0, 0.0, 0.0])
        h[0] += rx
        h[1] += tx
        h[2] += secs
        h[3] = max(h[3], o.rx_bps or 0.0)
        h[4] = max(h[4], o.tx_bps or 0.0)

    for p in payloads:
        if last_ts is None or p.ts > last_ts:  # monitored time: consecutive samples up to COVER_GAP_S apart
            if last_ts is not None and (p.ts - last_ts).total_seconds() <= COVER_GAP_S:
                for hour, secs in split_hours(last_ts, p.ts):
                    coverage[hour] = coverage.get(hour, 0.0) + secs
            last_ts = p.ts
        for name, s in sorted(p.interfaces.items()):
            state = states.get(name)
            prev = Prev(state.boot_id, state.sample_ts, state.rx_bytes, state.tx_bytes) if state else None
            o = account(prev, p.boot_id, p.ts, p.uptime, s.rx_bytes, s.tx_bytes, max_bps)
            if o is None:
                duplicates += 1
                continue
            samples.append(dict(router_id=router_id, interface=name, sample_ts=p.ts, boot_id=p.boot_id, rx_bytes=s.rx_bytes,
                                tx_bytes=s.tx_bytes, delta_rx=o.rx, delta_tx=o.tx, elapsed_s=o.elapsed, rx_bps=o.rx_bps,
                                tx_bps=o.tx_bps, state=s.state, kind=o.kind))
            if o.rx or o.tx:
                for hour, hrx, htx, secs in spread(o.span_start or p.ts, p.ts, o.rx, o.tx):
                    add_hour(name, hour, hrx, htx, secs, o)
                    days.add(local_day(hour, z))
            elif o.elapsed:
                add_hour(name, p.ts.replace(minute=0, second=0, microsecond=0), 0, 0, o.elapsed, o)
            values = dict(boot_id=p.boot_id, sample_ts=p.ts, rx_bytes=s.rx_bytes, tx_bytes=s.tx_bytes,
                          rx_errors=s.rx_errors, tx_errors=s.tx_errors, state=s.state, rx_bps=o.rx_bps, tx_bps=o.tx_bps)
            if state is None:
                state = WanState(router_id=router_id, interface=name, **values)
                session.add(state)
                states[name] = state
            else:
                for k, v in values.items():
                    setattr(state, k, v)
            c = counted.get(name, (0, 0))
            counted[name] = (c[0] + o.rx, c[1] + o.tx)
            kinds[name] = o.kind
    for i in range(0, len(samples), 1000):
        await session.execute(insert(WanSample).values(samples[i:i + 1000]).on_conflict_do_nothing())
    rows = [dict(router_id=router_id, interface=iface, hour=hour, rx_bytes=int(v[0]), tx_bytes=int(v[1]), seconds=v[2],
                 max_rx_bps=v[3], max_tx_bps=v[4]) for (iface, hour), v in hours.items()]
    for i in range(0, len(rows), 1000):
        stmt = insert(WanHourly).values(rows[i:i + 1000])
        ex = stmt.excluded
        await session.execute(stmt.on_conflict_do_update(
            index_elements=[WanHourly.router_id, WanHourly.interface, WanHourly.hour],
            set_={"rx_bytes": WanHourly.rx_bytes + ex.rx_bytes, "tx_bytes": WanHourly.tx_bytes + ex.tx_bytes,
                  "seconds": WanHourly.seconds + ex.seconds,
                  "max_rx_bps": func.greatest(WanHourly.max_rx_bps, ex.max_rx_bps),
                  "max_tx_bps": func.greatest(WanHourly.max_tx_bps, ex.max_tx_bps)}))
    if coverage:
        stmt = insert(CoverageHourly).values([dict(router_id=router_id, hour=h, covered_s=v) for h, v in coverage.items()])
        await session.execute(stmt.on_conflict_do_update(
            index_elements=[CoverageHourly.router_id, CoverageHourly.hour],
            set_={"covered_s": func.least(3600.0, CoverageHourly.covered_s + stmt.excluded.covered_s)}))
    await session.flush()
    if rebuild:
        for d in sorted(days):
            await rebuild_daily(session, router_id, d, tz)
    if commit:
        await session.commit()
    return WanResult(counted, kinds, duplicates, days)


async def rebuild_daily(session: AsyncSession, router_id: str, day: date, tz: "str | Timeline") -> None:
    """Daily totals are always a sum of the hourly rows (idempotent: rebuilt, never incremented)."""
    start, end = day_bounds(day, as_zone(tz))
    await session.execute(text(
        "DELETE FROM net_wan_daily WHERE router_id = :r AND day = :d"), {"r": router_id, "d": day})
    await session.execute(text(
        "INSERT INTO net_wan_daily (router_id, interface, day, rx_bytes, tx_bytes, tz) "
        "SELECT router_id, interface, :d, SUM(rx_bytes), SUM(tx_bytes), :tz FROM net_wan_hourly "
        "WHERE router_id = :r AND hour >= :s AND hour < :e GROUP BY router_id, interface"),
        {"r": router_id, "d": day, "tz": day_label(day, tz), "s": start, "e": end})


__all__ = ["account", "spread", "ingest", "ingest_batch", "rebuild_daily", "Prev", "Outcome", "WanDaily"]
