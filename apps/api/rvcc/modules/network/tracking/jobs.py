"""Background jobs of the network module for usage tracking (run in the API process, independent of
whether anyone has RVCC open): import from the archive, and hourly housekeeping."""

import logging
from datetime import UTC, datetime

from rvcc.core.contract import JobContext, JobSpec
from rvcc.db import db

from ..settings import NetworkSettings
from . import importer, retention
from .zones import zone_name

log = logging.getLogger("rvcc.network.archive")
_last_tz: dict[str, str] = {}


def _settings(ctx: JobContext) -> NetworkSettings:
    try:
        return NetworkSettings.model_validate(ctx.settings or {})
    except Exception:
        return NetworkSettings()


async def import_job(ctx: JobContext) -> None:
    s = _settings(ctx)
    if not s.archive_import:
        return
    try:
        await importer.run(db.session, s)
    except Exception:  # recorded in the status rows where possible; never stop the job loop
        log.exception("archive import failed")


async def housekeeping_job(ctx: JobContext) -> None:
    s = _settings(ctx)
    tz = zone_name(s.usage_timezone)
    try:
        async with db.session() as session:
            if _last_tz.get("tz") != tz:
                n = await retention.rebuild_days_for_zone(session, importer.router_id(), tz)
                if n:
                    log.info("rebuilt %d days for time zone %s", n, tz)
                _last_tz["tz"] = tz
            removed = await retention.prune(session, datetime.now(UTC), retention.Keep(
                s.keep_wan_samples_days, s.keep_device_intervals_days, s.keep_hourly_months, s.keep_daily_years))
            if any(removed.values()):
                log.info("retention removed %s", removed)
    except Exception:
        log.exception("usage housekeeping failed")


JOBS = [JobSpec(name="archive_import", interval_seconds=30, run=import_job, interval_setting="archive_import_seconds"),
        JobSpec(name="usage_housekeeping", interval_seconds=3600, run=housekeeping_job)]
