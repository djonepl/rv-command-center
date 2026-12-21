"""Import from the network archive: the independent collector's SQLite database, opened read-only.

The archive (container rvcc-archive-archive-1 on the server) talks to the router and keeps history even
while RVCC is stopped or being upgraded. RVCC never talks to the router for this and never sees the
router credentials: it only reads the archive file through a read-only bind mount, and copies new rows
into PostgreSQL, where reports and totals are computed.

Archive tables (epoch seconds):
  wan(ts PRIMARY KEY, boot, payload)        cumulative interface counters (JSON) -> wan.ingest (differences)
  traffic(ts, ip, sent, received)           BandwidthD intervals              -> devices.ingest (sums)
  identities(ip, mac, name, source, first_seen, last_seen)                    -> devices.apply_identities
  health(source, ok_at)                     the collector's own health, shown as is

Incremental and idempotent:
  wan         by ts (its rowid); samples are applied in order, each batch in one transaction with the
              checkpoint, and the counter rules make a repeated sample a no-op anyway.
  traffic     by SQLite rowid, which grows with every inserted row, so rows that arrive late (older ts,
              inserted later) are still picked up. Postgres refuses repeats (unique router + IP + ts).
  identities  by last_seen, re-reading a short overlap; applying a row twice changes nothing.
After a restart or upgrade the checkpoints are where the last committed batch left them: catch-up is
automatic, in batches, a little each run so the API stays responsive.

Never writes to the archive: the connection is opened with mode=ro and query_only. If SQLite can't
open a WAL database read-only on this mount, it falls back to immutable=1 (reads without locking; a
batch read mid-write is simply read again next run, and repeats are harmless).
"""

import asyncio
import logging
import os
import sqlite3
import time
import urllib.parse
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..settings import NetworkSettings
from . import devices, parse, wan
from .models import ArchiveCheckpoint, CollectorStatus
from .zones import zone_name

log = logging.getLogger("rvcc.network.archive")

DEFAULT_PATH = "/archive/traffic.sqlite"
WAN_BATCH = 2000
TRAFFIC_BATCH = 5000
IDENTITY_OVERLAP_S = 300
RUN_BUDGET_S = 20.0  # stop catching up after this long; the next run continues


def archive_path() -> str:
    return os.environ.get("RVCC_NETWORK_ARCHIVE_PATH", "").strip() or DEFAULT_PATH


def router_id() -> str:
    return (os.environ.get("RVCC_NETWORK_ROUTER_ID", "").strip() or "main")[:64]


class ArchiveUnavailable(Exception):
    pass


@dataclass
class Archive:
    """A read-only connection to the archive. Every method is blocking: call through asyncio.to_thread."""

    path: str
    conn: sqlite3.Connection | None = None
    immutable: bool = False
    has_traffic_rowid: bool = True

    def open(self) -> None:
        if not os.path.exists(self.path):
            raise ArchiveUnavailable(f"The archive database is not at {self.path}. Check the read-only mount "
                                     "(RVCC_ARCHIVE_DIR) described in docs/NETWORK-USAGE.md.")
        if not os.access(self.path, os.R_OK):
            raise ArchiveUnavailable(f"The archive database at {self.path} is not readable by the API container "
                                     f"(uid {os.getuid()}). See docs/NETWORK-USAGE.md for permissions and SELinux.")
        quoted = urllib.parse.quote(os.path.abspath(self.path))
        last: Exception | None = None
        for immutable in (False, True):
            uri = f"file:{quoted}?mode=ro" + ("&immutable=1" if immutable else "")
            try:
                conn = sqlite3.connect(uri, uri=True, timeout=5, check_same_thread=False)
                conn.execute("PRAGMA query_only = 1")
                conn.execute("SELECT 1 FROM wan LIMIT 1").fetchall()
                self.conn, self.immutable = conn, immutable
                break
            except sqlite3.Error as exc:
                last = exc
                try:
                    conn.close()
                except Exception:
                    pass
        else:
            raise ArchiveUnavailable(f"Could not open the archive read-only: {last}")
        try:
            self.conn.execute("SELECT rowid FROM traffic LIMIT 1").fetchall()
        except sqlite3.Error:
            self.has_traffic_rowid = False

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def q(self, sql: str, args: tuple = ()) -> list[tuple]:
        assert self.conn is not None
        return self.conn.execute(sql, args).fetchall()

    def info(self) -> dict:
        st = os.stat(self.path)
        out = {"path": self.path, "size_bytes": st.st_size, "modified_at": datetime.fromtimestamp(st.st_mtime, UTC).isoformat(),
               "read_mode": "immutable" if self.immutable else "read-only"}
        try:
            out["journal_mode"] = self.q("PRAGMA journal_mode")[0][0]
        except sqlite3.Error:
            pass
        for table in ("wan", "traffic", "identities"):
            try:
                out[f"{table}_rows"] = self.q(f"SELECT COUNT(*) FROM {table}")[0][0]
            except sqlite3.Error:
                out[f"{table}_rows"] = None
        try:
            out["latest_wan_ts"] = self.q("SELECT MAX(ts) FROM wan")[0][0]
            out["latest_traffic_ts"] = self.q("SELECT MAX(ts) FROM traffic")[0][0]
        except sqlite3.Error:
            pass
        return out

    def health(self) -> dict[str, int]:
        try:
            return {str(s)[:40]: int(t) for s, t in self.q("SELECT source, ok_at FROM health") if t is not None}
        except (sqlite3.Error, ValueError, TypeError):
            return {}

    def wan_after(self, ts: int, limit: int) -> list[tuple]:
        return self.q("SELECT ts, boot, payload FROM wan WHERE ts > ? ORDER BY ts LIMIT ?", (ts, limit))

    def max_wan_ts(self) -> int:
        return self.q("SELECT COALESCE(MAX(ts), 0) FROM wan")[0][0]

    def traffic_after(self, pos: int, limit: int) -> list[tuple]:
        """(position, ts, ip, sent, received). Position = rowid, or ts when the table has no rowid."""
        if self.has_traffic_rowid:
            return self.q("SELECT rowid, ts, ip, sent, received FROM traffic WHERE rowid > ? ORDER BY rowid LIMIT ?", (pos, limit))
        return self.q("SELECT ts, ts, ip, sent, received FROM traffic WHERE ts > ? ORDER BY ts, ip LIMIT ?", (pos, limit))

    def max_traffic_pos(self) -> int:
        col = "rowid" if self.has_traffic_rowid else "ts"
        return self.q(f"SELECT COALESCE(MAX({col}), 0) FROM traffic")[0][0]

    def identities_since(self, last_seen: int) -> list[tuple]:
        return self.q("SELECT ip, mac, name, source, first_seen, last_seen FROM identities WHERE last_seen >= ? "
                      "ORDER BY last_seen LIMIT 20000", (last_seen,))


async def _status(session: AsyncSession, rid: str, source: str) -> CollectorStatus:
    await session.execute(insert(CollectorStatus).values(
        router_id=rid, source=source, state="starting", consecutive_failures=0, runs=0, imported=0,
        duplicates=0, malformed=0, stale_skipped=0, missing_intervals=0, meta={}).on_conflict_do_nothing())
    return (await session.execute(select(CollectorStatus).where(
        CollectorStatus.router_id == rid, CollectorStatus.source == source))).scalar_one()


async def _checkpoint(session: AsyncSession, rid: str, stream: str) -> ArchiveCheckpoint:
    await session.execute(insert(ArchiveCheckpoint).values(router_id=rid, stream=stream, position=0).on_conflict_do_nothing())
    return (await session.execute(select(ArchiveCheckpoint).where(
        ArchiveCheckpoint.router_id == rid, ArchiveCheckpoint.stream == stream).with_for_update())).scalar_one()


def _ok(st: CollectorStatus, now: datetime) -> None:
    st.state, st.last_attempt_at, st.last_success_at, st.heartbeat_at = "ok", now, now, now
    st.consecutive_failures = 0
    st.runs += 1


def _failed(st: CollectorStatus, now: datetime, message: str, state: str = "error") -> None:
    st.state, st.last_attempt_at, st.last_error_at, st.heartbeat_at = state, now, now, now
    st.last_error = message[:1000]
    st.consecutive_failures += 1


_lock = asyncio.Lock()


async def run(session_factory, s: NetworkSettings, *, path: str | None = None, rid: str | None = None,
              budget_s: float = RUN_BUDGET_S) -> dict:
    """One import run. WAN and device imports are independent: one failing never stops the other."""
    async with _lock:
        return await _run(session_factory, s, path or archive_path(), rid or router_id(), budget_s)


async def _run(session_factory, s: NetworkSettings, path: str, rid: str, budget_s: float) -> dict:
    started = time.monotonic()
    now = datetime.now(UTC)
    arc = Archive(path)
    out: dict = {"archive": "ok"}
    async with session_factory() as session:
        try:
            await asyncio.to_thread(arc.open)
            info = await asyncio.to_thread(arc.info)
            health = await asyncio.to_thread(arc.health)
        except (ArchiveUnavailable, sqlite3.Error, OSError) as exc:
            st = await _status(session, rid, "archive")
            _failed(st, now, str(exc), "unavailable")
            await session.commit()
            arc.close()
            return {"archive": "unavailable", "error": str(exc)}
        st = await _status(session, rid, "archive")
        _ok(st, now)
        st.meta = {**info, "health": health}
        await session.commit()
    try:
        for i, (name, fn) in enumerate((("wan", _import_wan), ("devices", _import_devices))):
            deadline = time.monotonic() + budget_s / 2  # each source gets its share, so neither starves
            async with session_factory() as session:
                try:
                    out[name] = await fn(session, arc, s, rid, deadline)
                except Exception as exc:  # recorded per source; the other source still runs
                    log.exception("archive %s import failed", name)
                    await session.rollback()
                    st = await _status(session, rid, name)
                    _failed(st, datetime.now(UTC), f"{type(exc).__name__}: {exc}")
                    await session.commit()
                    out[name] = {"error": str(exc)}
    finally:
        arc.close()
    async with session_factory() as session:
        st = await _status(session, rid, "sync")
        errors = [k for k in ("wan", "devices") if isinstance(out.get(k), dict) and "error" in out[k]]
        if errors:
            _failed(st, datetime.now(UTC), "Import failed for: " + ", ".join(errors))
        else:
            _ok(st, datetime.now(UTC))
        st.last_duration_ms = int((time.monotonic() - started) * 1000)
        st.meta = {"last_run": {k: v for k, v in out.items() if k in ("wan", "devices")},
                   "behind": {k: out[k].get("behind") for k in ("wan", "devices") if isinstance(out.get(k), dict)}}
        await session.commit()
    return out


async def _import_wan(session: AsyncSession, arc: Archive, s: NetworkSettings, rid: str, deadline: float) -> dict:
    tz = zone_name(s.usage_timezone)
    imported = duplicates = malformed = 0
    last_payload: parse.WanPayload | None = None
    last_raw = None
    kinds: dict[str, str] = {}
    while True:
        cp = await _checkpoint(session, rid, "wan")
        rows = await asyncio.to_thread(arc.wan_after, cp.position, WAN_BATCH)
        if not rows:
            await session.commit()
            break
        payloads = []
        for ts, boot, payload in rows:
            try:
                p = parse.parse_wan(payload if isinstance(payload, str) else (payload or b"").decode("utf-8", "replace"))
            except parse.ParseError:
                malformed += 1
                continue
            payloads.append(p)
            last_payload, last_raw = p, payload
        res = await wan.ingest_batch(session, rid, payloads, max_bps=s.wan_max_mbps * 1e6, tz=tz, commit=False, rebuild=False)
        imported += sum(1 for _ in payloads)
        duplicates += res.duplicates
        kinds.update(res.kinds)
        for d in sorted(res.days):
            await wan.rebuild_daily(session, rid, d, tz)
        cp.position = int(rows[-1][0])
        st = await _status(session, rid, "wan")
        st.imported += imported
        st.duplicates += duplicates
        st.malformed += malformed
        await session.commit()  # the samples, their hours and the checkpoint together
        imported = duplicates = malformed = 0
        if len(rows) < WAN_BATCH or time.monotonic() > deadline:
            break
    behind = max(0, int(await asyncio.to_thread(arc.max_wan_ts)) - cp.position)
    st = await _status(session, rid, "wan")
    now = datetime.now(UTC)
    _ok(st, now)
    meta = dict(st.meta or {})
    meta["checkpoint_ts"] = cp.position
    meta["behind_s"] = behind
    if last_payload is not None:
        meta.update({"boot_id": last_payload.boot_id, "uptime": last_payload.uptime, "router_ts": last_payload.ts.isoformat(),
                     "interfaces": sorted(last_payload.interfaces), "kinds": kinds})
        st.latest_interval_ts = last_payload.ts  # newest WAN sample imported
        st.last_raw = parse.sanitize_raw(last_raw if isinstance(last_raw, str) else str(last_raw))
    st.meta = meta
    await session.commit()
    return {"behind": behind}


async def _import_devices(session: AsyncSession, arc: Archive, s: NetworkSettings, rid: str, deadline: float) -> dict:
    now = datetime.now(UTC)
    opt = devices.DeviceOptions(tz=zone_name(s.usage_timezone), backfill=timedelta(minutes=s.device_backfill_minutes),
                                detail_days=s.keep_device_intervals_days, period_s=s.bandwidthd_interval_seconds)
    # 1. identities first, so traffic can be credited to the right device
    cp = await _checkpoint(session, rid, "identities")
    raw_ids = await asyncio.to_thread(arc.identities_since, max(0, cp.position - IDENTITY_OVERLAP_S))
    ids = [i for i in (parse.clean_identity(*r) for r in raw_ids) if i is not None]
    bad_ids = len(raw_ids) - len(ids)
    hours, touched = await devices.apply_identities(session, rid, ids, opt)
    if raw_ids:
        cp.position = max(cp.position, max(int(r[5] or 0) for r in raw_ids))
    if hours:
        await devices.rebuild_hours(session, rid, hours, opt.tz)
    st = await _status(session, rid, "devices")
    st.malformed += bad_ids
    await session.commit()
    # 2. traffic, by rowid (late rows included)
    imported = duplicates = stale = malformed = 0
    sample_raw: list[str] = []
    max_pos = int(await asyncio.to_thread(arc.max_traffic_pos))
    cp = await _checkpoint(session, rid, "traffic")
    if cp.position > max_pos:  # the archive was replaced or rebuilt: read it again (repeats are refused)
        log.warning("archive traffic position %s is past its end (%s); starting over", cp.position, max_pos)
        cp.position = 0
        await session.commit()
    while True:
        cp = await _checkpoint(session, rid, "traffic")
        rows = await asyncio.to_thread(arc.traffic_after, cp.position, TRAFFIC_BATCH)
        if not rows:
            await session.commit()
            break
        good = []
        for pos, ts, ip, sent, received in rows:
            iv = parse.clean_interval(ts, ip, sent, received)
            if iv is None:
                malformed += 1
            else:
                good.append(iv)
        st = await _status(session, rid, "devices")
        res = await devices.ingest(session, rid, good, datetime.now(UTC), opt, previous_latest=st.latest_interval_ts,
                                   commit=False)
        cp.position = int(rows[-1][0])
        st.imported += res.imported
        st.duplicates += res.duplicates
        st.stale_skipped += res.stale
        st.malformed += malformed
        st.missing_intervals += res.missing_intervals
        if res.latest_interval and (st.latest_interval_ts is None or res.latest_interval > st.latest_interval_ts):
            st.latest_interval_ts = res.latest_interval
        if res.history_gap_s:
            st.meta = {**(st.meta or {}), "last_history_gap": {"at": now.isoformat(), "seconds": round(res.history_gap_s)}}
        imported += res.imported
        duplicates += res.duplicates
        stale += res.stale
        sample_raw = [" ".join(str(x) for x in r[1:]) for r in rows[-40:]]
        await session.commit()  # intervals, rebuilt hours and the checkpoint together
        malformed = 0
        if len(rows) < TRAFFIC_BATCH or time.monotonic() > deadline:
            break
    st = await _status(session, rid, "devices")
    _ok(st, datetime.now(UTC))
    behind = max(0, max_pos - cp.position)
    meta = dict(st.meta or {})
    meta.update({"checkpoint_rowid" if arc.has_traffic_rowid else "checkpoint_ts": cp.position, "behind_rows": behind,
                 "last_imported": imported, "last_duplicates": duplicates, "identities_read": len(raw_ids),
                 "devices_touched": touched})
    st.meta = meta
    if sample_raw:
        st.last_raw = parse.sanitize_raw("\n".join(sample_raw))
    await session.commit()
    return {"behind": behind, "imported": imported, "duplicates": duplicates}
