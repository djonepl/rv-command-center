"""Helpers for provider modules: a polling job that writes readings and records module health."""

import logging
from collections.abc import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.contract import JobContext, JobSpec
from rvcc.core.models import ModuleState
from rvcc.db import db as database

from . import telemetry
from .models import Equipment

log = logging.getLogger("rvcc.providers")

PollFn = Callable[[JobContext, AsyncSession], Awaitable[list[telemetry.Reading]]]


class NotConfigured(Exception):
    """Raised by a poll when the real provider is selected but not set up yet (no address, no key)."""


async def _set_health(session: AsyncSession, module_id: str, health: str, detail: str | None) -> None:
    row = await session.get(ModuleState, module_id)
    if row is not None and (row.health != health or row.health_detail != detail):
        row.health, row.health_detail, row.health_checked_at = health, detail, telemetry.now()
        await session.commit()


def polling_job(module_id: str, poll: PollFn, default_seconds: float = 15) -> JobSpec:
    async def run(ctx: JobContext) -> None:
        async with database.session() as session:
            try:
                if ctx.registry is not None:
                    # Jobs get settings without secrets; providers need passwords and keys.
                    full = await ctx.registry.full_settings(session, module_id)
                    ctx = JobContext(module_id=ctx.module_id, settings={**ctx.settings, **full}, registry=ctx.registry)
                readings = await poll(ctx, session)
                await telemetry.write(session, module_id, readings)
                await _set_health(session, module_id, "ok", f"{len(readings)} readings · {ctx.settings.get('provider', 'simulated')}")
            except NotConfigured as exc:
                await session.rollback()
                await _set_health(session, module_id, "unknown", f"Not set up yet: {exc}")
            except Exception as exc:  # recorded as module health; the card shows stale/offline
                await session.rollback()
                log.exception("provider %s failed", module_id)
                await _set_health(session, module_id, "error", str(exc)[:300])

    return JobSpec(name="poll", interval_seconds=default_seconds, run=run, interval_setting="poll_seconds")


async def equipment_for(session: AsyncSession, module_id: str) -> list[Equipment]:
    return list((await session.execute(select(Equipment).where(
        Equipment.module == module_id, Equipment.enabled.is_(True)))).scalars())
