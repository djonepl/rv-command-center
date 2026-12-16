from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request, Response, WebSocket, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.config import get_settings
from rvcc.core.models import Role, User, UserSession, role_at_least
from rvcc.core.security import SESSION_COOKIE, hash_token
from rvcc.db import get_db

_TOUCH_INTERVAL = timedelta(minutes=5)


def cookie_secure(request: Request) -> bool:
    setting = get_settings().cookie_secure
    if setting == "auto":
        return request.url.scheme == "https"
    return bool(setting)


def set_session_cookie(response: Response, request: Request, token: str) -> None:
    ttl = get_settings().session_ttl_days
    response.set_cookie(SESSION_COOKIE, token, max_age=ttl * 86400, httponly=True, samesite="lax",
                        secure=cookie_secure(request), path="/")


async def user_from_token(db: AsyncSession, token: str | None, refreshed: list | None = None) -> User | None:
    """Look up the session. Sessions slide: any use extends them, so a wall tablet stays signed in."""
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
        session.expires_at = now + timedelta(days=get_settings().session_ttl_days)
        await db.commit()
        if refreshed is not None:
            refreshed.append(True)
    return user


async def current_user(request: Request, response: Response, db: AsyncSession = Depends(get_db)) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    refreshed: list = []
    user = await user_from_token(db, token, refreshed)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail={"code": "not_authenticated"})
    if refreshed and token:
        set_session_cookie(response, request, token)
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


def require_demo_mode() -> None:
    """Sample data (demo stays, demo places, demo equipment) only exists in demo mode."""
    if not get_settings().demo_mode:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={
            "code": "demo_mode_off", "message": "Demo data is turned off (RVCC_DEMO_MODE is false)."})
