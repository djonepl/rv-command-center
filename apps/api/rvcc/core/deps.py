from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request, WebSocket, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.models import Role, User, UserSession, role_at_least
from rvcc.core.security import SESSION_COOKIE, hash_token
from rvcc.db import get_db

_TOUCH_INTERVAL = timedelta(minutes=5)


async def user_from_token(db: AsyncSession, token: str | None) -> User | None:
    if not token:
        return None
    now = datetime.now(UTC)
    session = await db.get(UserSession, hash_token(token))
    if session is None or session.expires_at <= now:
        return None
    user = await db.get(User, session.user_id)
    if user is None or not user.is_active:
        return None
    if now - session.last_seen_at > _TOUCH_INTERVAL:
        session.last_seen_at = now
        await db.commit()
    return user


async def current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    user = await user_from_token(db, request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail={"code": "not_authenticated"})
    return user


async def websocket_user(websocket: WebSocket) -> User | None:
    from rvcc.db import db as database

    async with database.session() as session:
        return await user_from_token(session, websocket.cookies.get(SESSION_COOKIE))


def require_role(minimum: Role):
    async def dependency(user: User = Depends(current_user)) -> User:
        if not role_at_least(user.role, minimum):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, detail={"code": "forbidden", "required_role": minimum.value}
            )
        return user

    return dependency


async def any_users(db: AsyncSession) -> bool:
    return (await db.execute(select(User.id).limit(1))).first() is not None
