import logging
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.models import AuditEvent

log = logging.getLogger("rvcc.audit")


def record(
    db: AsyncSession,
    action: str,
    *,
    actor_id: uuid.UUID | None = None,
    target: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    """Add an audit row to the current transaction. Never put secrets in detail."""
    db.add(AuditEvent(action=action, actor_id=actor_id, target=target, detail=detail or {}))
    log.info("audit %s target=%s actor=%s", action, target, actor_id)
