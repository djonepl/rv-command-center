import asyncio
import logging

from fastapi import APIRouter, Depends, Query, Request, WebSocket, WebSocketDisconnect
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc import __version__
from rvcc.config import get_settings
from rvcc.core.deps import require_role, websocket_user
from rvcc.core.models import AuditEvent, Role, User
from rvcc.core.realtime import hub
from rvcc.core.schemas import AuditOut
from rvcc.db import get_db

router = APIRouter(tags=["system"])
log = logging.getLogger("rvcc.system")


@router.get("/api/health")
async def health(request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    """Unauthenticated liveness check used by Docker and the web app's connection indicator."""
    try:
        await db.execute(text("select 1"))
        db_ok = True
    except Exception:
        db_ok = False
    return {"status": "ok" if db_ok else "degraded", "database": db_ok, "version": __version__}


@router.get("/api/system/info")
async def info() -> dict:
    return {"version": __version__, "demo_mode": get_settings().demo_mode}


@router.get("/api/audit", response_model=list[AuditOut])
async def audit_log(
    limit: int = Query(100, le=500),
    before_id: int | None = None,
    _: User = Depends(require_role(Role.admin)),
    db: AsyncSession = Depends(get_db),
):
    q = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
    if before_id is not None:
        q = q.where(AuditEvent.id < before_id)
    return (await db.execute(q)).scalars().all()


@router.websocket("/api/ws")
async def websocket(ws: WebSocket) -> None:
    """Live event stream for signed-in browsers. Clients reply to pings to keep the socket open."""
    user = await websocket_user(ws)
    if user is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    await hub.add(ws)
    await ws.send_json({"kind": "hello", "user_id": str(user.id)})
    try:
        while True:
            try:
                await asyncio.wait_for(ws.receive_text(), timeout=30)
            except TimeoutError:
                await ws.send_json({"kind": "ping"})
    except WebSocketDisconnect:
        pass
    finally:
        await hub.remove(ws)
