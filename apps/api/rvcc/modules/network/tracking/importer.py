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
  traffic     by interval time (ts), the table's own key. Each run re-reads a window before the checkpoint
              (2 hours; 48 hours once an hour), so rows written late are still picked up; rows Postgres
              already has are skipped (and refused anyway: unique router + IP + ts). Not by rowid: the
              traffic table has no INTEGER PRIMARY KEY, so VACUUM may renumber rowids after the archive
              deletes old rows, which would skip new records.
  identities  by last_seen, re-reading a short overlap; applying a row twice changes nothing.
Archive retention (deleting old rows), VACUUM and other maintenance are safe: no cursor depends on row
numbers or counts, and nothing is ever deleted from Postgres because it left the archive.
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
from . import devices, parse, presence, retention, timeline, wan
from .models import ArchiveCheckpoint, CollectorStatus, DeviceInterval
from .zones import Timeline

log = logging.getLogger("rvcc.network.archive")

DEFAULT_PATH = "/archive/traffic.sqlite"
WAN_BATCH = 2000
TRAFFIC_BATCH = 5000
TRAFFIC_LOOKBACK_S = 2 * 3600  # re-read this much before the checkpoint every run (late rows)
TRAFFIC_DEEP_LOOKBACK_S = 48 * 3600  # ... and this much once an hour
DEEP_EVERY_S = 3600
IDENTITY_OVERLAP_S = 300
RUN_BUDGET_S = 20.0  # stop catching up after this long; the next run continues


def archive_path() -> str:
    return os.environ.get("RVCC_NETWORK_ARCHIVE_PATH", "").strip() or DEFAULT_PATH


def router_id() -> str:
    return (os.environ.get("RVCC_NETWORK_ROUTER_ID", "").strip() or "main")[:64]


class ArchiveUnavailable(Exception):
    """kind: missing | permission | sqlite"""

    def __init__(self, message: str, kind: str = "sqlite"):
        super().__init__(message)
        self.kind = kind


def check_path(path: str) -> None:
    """Tell apart a missing database from one the container may not read (directory or file)."""
    uid = os.getuid() if hasattr(os, "getuid") else "?"
    folder = os.path.dirname(os.path.abspath(path))
    try:
        os.stat(path)
    except PermissionError:
        raise ArchiveUnavailable(
            f"Permission denied: the API container (uid {uid}) can't open the folder {folder}. Give it read and "
            f"search access, for example: setfacl -m u:{uid}:rx <archive data folder> (docs/NETWORK-USAGE.md).",
            "permission") from None
    except FileNotFoundError:
        if not os.path.isdir(folder):
            raise ArchiveUnavailable(
                f"Database missing: the folder {folder} doesn't exist in the API container. Check the read-only "
                "mount (RVCC_ARCHIVE_DIR) in docs/NETWORK-USAGE.md.", "missing") from None
        try:
            names = os.listdir(folder)
        except PermissionError:
            raise ArchiveUnavailable(
                f"Permission denied: the API container (uid {uid}) can't list {folder}, and {os.path.basename(path)} "
                f"wasn't found there. Give it access: setfacl -m u:{uid}:rx <archive data folder>.", "permission") from None
        hint = " The folder is empty: was the mount source wrong when the stack started?" if not names else ""
        raise ArchiveUnavailable(f"Database missing: {path} doesn't exist.{hint} Check RVCC_ARCHIVE_DIR and "
                                 "RVCC_NETWORK_ARCHIVE_PATH (docs/NETWORK-USAGE.md).", "missing") from None
    if not os.access(path, os.R_OK):
        raise ArchiveUnavailable(
            f"Permission denied: {path} exists but the API container (uid {uid}) can't read it. "
            f"For example: setfacl -m u:{uid}:r {path} (docs/NETWORK-USAGE.md; on SELinux also see step 3).",
            "permission")


def sidecar_warnings(path: str) -> list[str]:
    """The -wal and -shm files must be readable too, or SQLite can only read the database "immutable"."""
    uid = os.getuid() if hasattr(os, "getuid") else "?"
    out = []
    for suffix in ("-wal", "-shm"):
        f = path + suffix
        if os.path.exists(f) and not os.access(f, os.R_OK):
            out.append(f"{os.path.basename(f)} isn't readable by uid {uid}: the newest rows only appear after the "
                       f"collector's next checkpoint. Fix: setfacl -m u:{uid}:r {f} and the default ACL in "
                       "docs/NETWORK-USAGE.md.")
    return out


@dataclass
class Archive:
    """A read-only connection to the archive. Every method is blocking: call through asyncio.to_thread."""

    path: str
    conn: sqlite3.Connection | None = None
    immutable: bool = False

    def open(self) -> None:
        check_path(self.path)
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
            if isinstance(last, sqlite3.Error) and "unable to open" in str(last).lower() and not os.access(
                    os.path.dirname(os.path.abspath(self.path)), os.R_OK | os.X_OK):
                raise ArchiveUnavailable(f"Permission denied opening the archive: {last}", "permission")
            raise ArchiveUnavailable(f"SQLite connection failed: {last}. The file exists and is readable, but SQLite "
                                     "could not read it as the archive (damaged, locked or not the collector's database).",
                                     "sqlite")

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
               "read_mode": "immutable" if self.immutable else "read-only", "warnings": sidecar_warnings(self.path)}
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

    def traffic_after(self, ts: int, ip: str, limit: int) -> list[tuple]:
        """(ts, ip, sent, received) after the key (ts, ip), in key order (the table's primary key index)."""
        return self.q("SELECT ts, ip, sent, received FROM traffic WHERE ts > ? OR (ts = ? AND ip > ?) "
                      "ORDER BY ts, ip LIMIT ?", (ts, ts, ip, limit))

    def max_traffic_ts(self) -> int:
        return self.q("SELECT COALESCE(MAX(ts), 0) FROM traffic")[0][0]

    def traffic_count_after(self, ts: int) -> int:
        return self.q("SELECT COUNT(*) FROM traffic WHERE ts > ?", (ts,))[0][0]

    def neighbors(self) -> list[tuple] | None:
        """The collector's neighbor_presence table, or None when this archive has none (older collector)."""
        try:
            return self.q("SELECT ip, mac, state, observed_at FROM neighbor_presence")
        except sqlite3.OperationalError:
            return None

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
              budget_s: float = RUN_BUDGET_S, registry=None) -> dict:
    """One import run. WAN and device imports are independent: one failing never stops the other."""
    async with _lock:
        return await _run(session_factory, s, path or archive_path(), rid or router_id(), budget_s, registry)


async def _run(session_factory, s: NetworkSettings, path: str, rid: str, budget_s: float, registry=None) -> dict:
    started = time.monotonic()
    now = datetime.now(UTC)
    arc = Archive(path)
    out: dict = {"archive": "ok"}
    async with session_factory() as session:
        tl, changed = await timeline.sync(session, s, registry, now)
        if changed:  # first zone recorded, or the fixed zone setting changed: rebuild days in the new zone
            n = await retention.rebuild_days_for_zone(session, rid, tl)
            if n:
                log.info("rebuilt %d days for time zone %s", n, tl.key)
    async with session_factory() as session:
        try:
            await asyncio.to_thread(arc.open)
            info = await asyncio.to_thread(arc.info)
            health = await asyncio.to_thread(arc.health)
        except (ArchiveUnavailable, sqlite3.Error, OSError) as exc:
            kind = exc.kind if isinstance(exc, ArchiveUnavailable) else (
                "permission" if isinstance(exc, PermissionError) else "missing" if isinstance(exc, FileNotFoundError) else "sqlite")
            st = await _status(session, rid, "archive")
            _failed(st, now, str(exc), "unavailable")
            st.meta = {**(st.meta or {}), "error_kind": kind, "path": path}
            await session.commit()
            arc.close()
            return {"archive": "unavailable", "error": str(exc), "kind": kind}
        st = await _status(session, rid, "archive")
        _ok(st, now)
        st.last_error = None
        st.meta = {**info, "health": health}
        await session.commit()
    try:
        for i, (name, fn) in enumerate((("wan", _import_wan), ("devices", _import_devices))):
            deadline = time.monotonic() + budget_s / 2  # each source gets its share, so neither starves
            async with session_factory() as session:
                try:
                    out[name] = await fn(session, arc, s, rid, deadline, tl)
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


async def _import_wan(session: AsyncSession, arc: Archive, s: NetworkSettings, rid: str, deadline: float,
                      tz: Timeline) -> dict:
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


async def _import_devices(session: AsyncSession, arc: Archive, s: NetworkSettings, rid: str, deadline: float,
                          tz: Timeline) -> dict:
    now = datetime.now(UTC)
    opt = devices.DeviceOptions(tz=tz, backfill=timedelta(minutes=s.device_backfill_minutes),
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
    nb = await presence.apply_neighbors(session, await asyncio.to_thread(arc.neighbors))
    # 2. traffic, by interval time, re-reading a window before the checkpoint (late rows included)
    imported = duplicates = stale = malformed = known = 0
    sample_raw: list[str] = []
    max_ts = int(await asyncio.to_thread(arc.max_traffic_ts))
    st = await _status(session, rid, "devices")
    meta = dict(st.meta or {})
    deep_at = meta.get("deep_scan_at")
    deep = not isinstance(deep_at, (int, float)) or time.time() - deep_at >= DEEP_EVERY_S
    cp = await _checkpoint(session, rid, "traffic_ts")
    if cp.position > max_ts:  # the archive was replaced, or its clock went back: continue from its end
        log.warning("archive traffic checkpoint %s is past its newest row (%s)", cp.position, max_ts)
        cp.position = max_ts
    start = max(0, cp.position - (TRAFFIC_DEEP_LOOKBACK_S if deep else TRAFFIC_LOOKBACK_S))
    await session.commit()
    key = (start - 1, "")
    while True:
        rows = await asyncio.to_thread(arc.traffic_after, key[0], key[1], TRAFFIC_BATCH)
        if not rows:
            break
        key = (int(rows[-1][0]), str(rows[-1][1]))
        good = []
        for ts, ip, sent, received in rows:
            iv = parse.clean_interval(ts, ip, sent, received)
            if iv is None:
                malformed += 1
            else:
                good.append(iv)
        if good:  # skip what Postgres already has (the re-read window), so counts stay meaningful
            lo, hi = min(i.ts for i in good), max(i.ts for i in good)
            have = set((await session.execute(select(DeviceInterval.interval_ts, DeviceInterval.ip).where(
                DeviceInterval.router_id == rid, DeviceInterval.interval_ts >= lo, DeviceInterval.interval_ts <= hi))).all())
            fresh = [i for i in good if (i.ts, i.ip) not in have]
            known += len(good) - len(fresh)
            good = fresh
        cp = await _checkpoint(session, rid, "traffic_ts")
        st = await _status(session, rid, "devices")
        res = await devices.ingest(session, rid, good, datetime.now(UTC), opt, previous_latest=st.latest_interval_ts,
                                   commit=False)
        cp.position = max(cp.position, key[0])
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
        sample_raw = [" ".join(str(x) for x in r) for r in rows[-40:]]
        await session.commit()  # intervals, rebuilt hours and the checkpoint together
        malformed = 0
        if len(rows) < TRAFFIC_BATCH or time.monotonic() > deadline:
            break
    cp = await _checkpoint(session, rid, "traffic_ts")
    behind = int(await asyncio.to_thread(arc.traffic_count_after, cp.position))
    st = await _status(session, rid, "devices")
    _ok(st, datetime.now(UTC))
    meta = dict(st.meta or {})
    meta.pop("checkpoint_rowid", None)
    meta.update({"checkpoint_ts": cp.position, "behind_rows": behind, "last_imported": imported,
                 "last_duplicates": duplicates, "last_already_imported": known, "last_window_start": start,
                 "identities_read": len(raw_ids), "devices_touched": touched, "neighbors": nb})
    if deep and behind == 0:
        meta["deep_scan_at"] = time.time()
    st.meta = meta
    if sample_raw:
        st.last_raw = parse.sanitize_raw("\n".join(sample_raw))
    await session.commit()
    return {"behind": behind, "imported": imported, "duplicates": duplicates}
