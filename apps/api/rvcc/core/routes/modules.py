from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.deps import current_user, require_role
from rvcc.core.models import ModuleState, Role, User
from rvcc.core.registry import Registry, secret_fields
from rvcc.core.schemas import ModuleChangeOut, ModuleOut
from rvcc.core.security import redact
from rvcc.db import get_db

router = APIRouter(prefix="/api/modules", tags=["modules"])


def registry_of(request: Request) -> Registry:
    return request.app.state.registry


async def _list(db: AsyncSession, registry: Registry) -> list[ModuleOut]:
    rows = {r.id: r for r in (await db.execute(select(ModuleState))).scalars()}
    out = []
    for manifest in registry.manifests.values():
        row = rows.get(manifest.id)
        out.append(
            ModuleOut(
                **manifest.public(),
                dependents=registry.dependents_of(manifest.id),
                enabled=registry.is_enabled(manifest.id),
                health=row.health if row else "unknown",
                health_detail=row.health_detail if row else None,
                health_checked_at=row.health_checked_at if row else None,
            )
        )
    return out


@router.get("", response_model=list[ModuleOut])
async def list_modules(
    request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    """All modules with enabled state. The web app builds navigation and cards from this."""
    return await _list(db, registry_of(request))


@router.post("/{module_id}/enable", response_model=ModuleChangeOut)
async def enable_module(
    module_id: str,
    request: Request,
    admin: User = Depends(require_role(Role.admin)),
    db: AsyncSession = Depends(get_db),
):
    registry = registry_of(request)
    changed = await registry.enable(db, module_id, admin.id)
    return ModuleChangeOut(changed=changed, modules=await _list(db, registry))


@router.post("/{module_id}/disable", response_model=ModuleChangeOut)
async def disable_module(
    module_id: str,
    request: Request,
    cascade: bool = False,
    admin: User = Depends(require_role(Role.admin)),
    db: AsyncSession = Depends(get_db),
):
    registry = registry_of(request)
    changed = await registry.disable(db, module_id, admin.id, cascade=cascade)
    return ModuleChangeOut(changed=changed, modules=await _list(db, registry))


@router.get("/{module_id}/settings")
async def get_settings(
    module_id: str,
    request: Request,
    _: User = Depends(require_role(Role.admin)),
    db: AsyncSession = Depends(get_db),
):
    registry = registry_of(request)
    manifest = registry.get(module_id)
    row = await db.get(ModuleState, module_id)
    secrets = secret_fields(manifest)
    values = {**(row.settings or {}), **{k: v for k, v in (row.secrets or {}).items()}} if row else {}
    return {
        "values": redact(registry.current_values(manifest, values), secrets),
        "schema": manifest.settings_model.model_json_schema() if manifest.settings_model else None,
        "secret_fields": sorted(secrets),
    }


@router.put("/{module_id}/settings")
async def put_settings(
    module_id: str,
    body: dict,
    request: Request,
    admin: User = Depends(require_role(Role.admin)),
    db: AsyncSession = Depends(get_db),
):
    registry = registry_of(request)
    manifest = registry.get(module_id)
    await registry.update_settings(db, module_id, body, admin.id)
    return await get_settings(module_id, request, admin, db) | {"module": manifest.id}


@router.post("/{module_id}/test")
async def test_connection(
    module_id: str,
    request: Request,
    _: User = Depends(require_role(Role.admin)),
    db: AsyncSession = Depends(get_db),
):
    registry = registry_of(request)
    manifest = registry.get(module_id)
    if manifest.test_connection is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail={"code": "no_test_available"})
    result = await manifest.test_connection(await registry.full_settings(db, module_id))
    await registry.set_health(db, module_id, "ok" if result.ok else "error", result.detail)
    return {"ok": result.ok, "detail": result.detail}
