"""Module registry: which modules exist, which are enabled, their settings and health.

Enable/disable is runtime configuration. Disabling never touches a module's tables;
it stops jobs, hides navigation and cards, and makes the module's API answer 403.
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status
from pydantic import SecretStr, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core import audit
from rvcc.core.contract import JobContext, ModuleManifest
from rvcc.core.events import emit
from rvcc.core.models import ModuleState

log = logging.getLogger("rvcc.registry")


class RegistryError(HTTPException):
    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(status.HTTP_409_CONFLICT, detail={"code": code, "message": message, **extra})


def secret_fields(manifest: ModuleManifest) -> set[str]:
    model = manifest.settings_model
    if model is None:
        return set()
    return {name for name, f in model.model_fields.items() if f.annotation in (SecretStr, SecretStr | None)}


class Registry:
    def __init__(self) -> None:
        self.manifests: dict[str, ModuleManifest] = {}
        self._enabled: set[str] = set()
        self._settings: dict[str, dict[str, Any]] = {}
        self._jobs: dict[str, list[asyncio.Task]] = {}
        self.jobs_active = False

    # ---- registration -------------------------------------------------
    def register(self, manifest: ModuleManifest) -> None:
        if manifest.id in self.manifests:
            raise ValueError(f"Duplicate module id {manifest.id}")
        self.manifests[manifest.id] = manifest

    def get(self, module_id: str) -> ModuleManifest:
        manifest = self.manifests.get(module_id)
        if manifest is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "unknown_module", "module": module_id})
        return manifest

    def is_enabled(self, module_id: str) -> bool:
        return module_id in self._enabled

    @property
    def enabled_ids(self) -> set[str]:
        return set(self._enabled)

    def settings_for(self, module_id: str) -> dict[str, Any]:
        return dict(self._settings.get(module_id, {}))

    def dependents_of(self, module_id: str) -> list[str]:
        return [m.id for m in self.manifests.values() if module_id in m.depends_on]

    # ---- persistence --------------------------------------------------
    async def sync(self, db: AsyncSession) -> None:
        """Create registry rows for new modules and load enabled state into memory."""
        rows = {r.id: r for r in (await db.execute(select(ModuleState))).scalars()}
        for manifest in self.manifests.values():
            row = rows.get(manifest.id)
            if row is None:
                deps_ok = all(
                    (rows[d].enabled if d in rows else self.manifests.get(d, manifest).default_enabled)
                    for d in manifest.depends_on
                )
                row = ModuleState(
                    id=manifest.id,
                    installed_version=manifest.version,
                    enabled=manifest.default_enabled and deps_ok,
                    settings=self._defaults(manifest),
                    secrets={},
                )
                db.add(row)
                rows[manifest.id] = row
                log.info("registered new module %s (enabled=%s)", manifest.id, row.enabled)
            elif row.installed_version != manifest.version:
                log.info("module %s upgraded %s -> %s", manifest.id, row.installed_version, manifest.version)
                row.installed_version = manifest.version
        await db.commit()
        # A row whose code is gone stays in the database (data preserved) but is inactive.
        self._enabled = {i for i, r in rows.items() if r.enabled and i in self.manifests}
        self._settings = {i: dict(r.settings or {}) for i, r in rows.items()}

    def _defaults(self, manifest: ModuleManifest) -> dict[str, Any]:
        if manifest.settings_model is None:
            return {}
        try:
            values = manifest.settings_model().model_dump(mode="json")
        except ValidationError:
            return {}
        return {k: v for k, v in values.items() if k not in secret_fields(manifest)}

    async def _row(self, db: AsyncSession, module_id: str) -> ModuleState:
        row = await db.get(ModuleState, module_id, with_for_update=True)
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "unknown_module", "module": module_id})
        return row

    # ---- enable / disable --------------------------------------------
    async def enable(self, db: AsyncSession, module_id: str, actor_id: uuid.UUID | None) -> list[str]:
        manifest = self.get(module_id)
        missing = [d for d in manifest.depends_on if not self.is_enabled(d)]
        if missing:
            raise RegistryError(
                "dependencies_disabled",
                f"Enable {', '.join(missing)} first.",
                missing=missing,
            )
        row = await self._row(db, module_id)
        if row.enabled:
            return []
        row.enabled = True
        audit.record(db, "module.enabled", actor_id=actor_id, target=module_id)
        emit(db, "module.enabled", {"module": module_id})
        await db.commit()
        self._enabled.add(module_id)
        self._start_jobs(manifest)
        return [module_id]

    async def disable(
        self, db: AsyncSession, module_id: str, actor_id: uuid.UUID | None, cascade: bool = False
    ) -> list[str]:
        self.get(module_id)
        order = self._disable_order(module_id)
        blocking = [m for m in order if m != module_id]
        if blocking and not cascade:
            raise RegistryError(
                "required_by_enabled_modules",
                f"{', '.join(blocking)} depend on this module. Disable them too?",
                dependents=blocking,
            )
        changed: list[str] = []
        for mid in order:
            row = await self._row(db, mid)
            if not row.enabled:
                continue
            row.enabled = False
            audit.record(
                db, "module.disabled", actor_id=actor_id, target=mid,
                detail={"cascade_from": module_id} if mid != module_id else {},
            )
            emit(db, "module.disabled", {"module": mid})
            changed.append(mid)
        await db.commit()
        for mid in changed:
            self._enabled.discard(mid)
            await self._stop_jobs(mid)
        return changed

    def _disable_order(self, module_id: str) -> list[str]:
        """Enabled dependents first (deepest first), then the module itself."""
        seen: list[str] = []

        def visit(mid: str) -> None:
            for dep in self.dependents_of(mid):
                if self.is_enabled(dep) and dep not in seen:
                    visit(dep)
            if mid not in seen:
                seen.append(mid)

        visit(module_id)
        return seen

    # ---- settings -----------------------------------------------------
    async def update_settings(
        self, db: AsyncSession, module_id: str, values: dict[str, Any], actor_id: uuid.UUID | None
    ) -> dict[str, Any]:
        manifest = self.get(module_id)
        if manifest.settings_model is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail={"code": "no_settings"})
        row = await self._row(db, module_id)
        secrets = secret_fields(manifest)
        merged = {**(row.settings or {}), **(row.secrets or {}), **values}
        # The UI sends the mask back for unchanged secrets; keep the stored value.
        for key in secrets:
            if values.get(key) == "********":
                merged[key] = (row.secrets or {}).get(key)
        try:
            parsed = manifest.settings_model.model_validate(merged)
        except ValidationError as exc:
            raise HTTPException(
                422,
                detail={"code": "invalid_settings", "errors": exc.errors(include_url=False, include_context=False)},
            ) from exc
        dumped = parsed.model_dump(mode="python")
        row.settings = {k: _jsonable(v) for k, v in dumped.items() if k not in secrets}
        row.secrets = {
            k: (v.get_secret_value() if isinstance(v, SecretStr) else v) for k, v in dumped.items() if k in secrets
        }
        audit.record(
            db, "module.settings_updated", actor_id=actor_id, target=module_id,
            detail={"changed": sorted(k for k in values if k not in secrets)
                    + [f"{k} (secret)" for k in values if k in secrets]},
        )
        emit(db, "module.settings_updated", {"module": module_id})
        await db.commit()
        self._settings[module_id] = dict(row.settings)
        if self.is_enabled(module_id):
            await self._stop_jobs(module_id)
            self._start_jobs(manifest)
        return row.settings

    async def full_settings(self, db: AsyncSession, module_id: str) -> dict[str, Any]:
        """Settings including secrets. For providers only; never return this from the API."""
        row = await db.get(ModuleState, module_id)
        if row is None:
            return {}
        return {**(row.settings or {}), **(row.secrets or {})}

    def current_values(self, manifest: ModuleManifest, stored: dict[str, Any]) -> dict[str, Any]:
        """Stored settings plus those that a newer version added since they were last saved, for the settings pages."""
        if manifest.settings_model is None:
            return stored
        try:
            dumped = manifest.settings_model.model_validate(stored).model_dump(mode="python")
        except ValidationError:  # still shown as stored, so that an admin can correct them
            return {**self._defaults(manifest), **stored}
        secrets = secret_fields(manifest)
        return {**stored, **{k: _jsonable(v) for k, v in dumped.items() if k not in secrets}}

    async def set_health(self, db: AsyncSession, module_id: str, health: str, detail: str | None) -> None:
        row = await db.get(ModuleState, module_id)
        if row is None:
            return
        row.health, row.health_detail, row.health_checked_at = health, detail, datetime.now(UTC)
        await db.commit()

    # ---- jobs ---------------------------------------------------------
    def start_all_jobs(self) -> None:
        self.jobs_active = True
        for mid in self._enabled:
            self._start_jobs(self.manifests[mid])

    async def stop_all_jobs(self) -> None:
        self.jobs_active = False
        for mid in list(self._jobs):
            await self._stop_jobs(mid)

    def _start_jobs(self, manifest: ModuleManifest) -> None:
        if not self.jobs_active or not manifest.jobs:
            return
        ctx = JobContext(module_id=manifest.id, settings=self.settings_for(manifest.id), registry=self)
        self._jobs[manifest.id] = [
            asyncio.create_task(_job_loop(job, ctx), name=f"job:{manifest.id}:{job.name}") for job in manifest.jobs
        ]

    async def _stop_jobs(self, module_id: str) -> None:
        for task in self._jobs.pop(module_id, []):
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass


async def _job_loop(job, ctx: JobContext) -> None:
    while True:
        try:
            await job.run(ctx)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("job %s:%s failed", ctx.module_id, job.name)
        interval = ctx.settings.get(job.interval_setting) if job.interval_setting else None
        await asyncio.sleep(max(1.0, float(interval or job.interval_seconds)))


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    return value
