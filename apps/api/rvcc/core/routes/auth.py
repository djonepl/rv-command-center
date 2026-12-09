from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.config import get_settings
from rvcc.core import audit
from rvcc.core.deps import any_users, current_user
from rvcc.core.models import Role, User, UserSession
from rvcc.core.schemas import LoginIn, PasswordChangeIn, SetupIn, UserOut
from rvcc.core.security import SESSION_COOKIE, hash_password, hash_token, new_session_token, verify_password
from rvcc.db import get_db

router = APIRouter(prefix="/api/auth", tags=["auth"])


def cookie_secure(request: Request) -> bool:
    setting = get_settings().cookie_secure
    if setting == "auto":
        return request.url.scheme == "https"
    return bool(setting)


async def _start_session(db: AsyncSession, user: User, request: Request, response: Response) -> None:
    settings = get_settings()
    token, token_hash = new_session_token()
    expires = datetime.now(UTC) + timedelta(days=settings.session_ttl_days)
    db.add(
        UserSession(
            token_hash=token_hash,
            user_id=user.id,
            expires_at=expires,
            user_agent=(request.headers.get("user-agent") or "")[:300],
        )
    )
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_ttl_days * 86400,
        httponly=True,
        samesite="lax",
        secure=cookie_secure(request),
        path="/",
    )


@router.get("/setup-status")
async def setup_status(db: AsyncSession = Depends(get_db)) -> dict:
    return {"needs_setup": not await any_users(db)}


@router.post("/setup", response_model=UserOut, status_code=201)
async def setup(body: SetupIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    """Create the first admin. Only allowed while there are no users."""
    if await any_users(db):
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "already_set_up"})
    user = User(
        username=body.username.lower(),
        display_name=body.display_name,
        role=Role.admin.value,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    await db.flush()
    audit.record(db, "auth.setup", actor_id=user.id, target=f"user:{user.id}")
    await _start_session(db, user, request, response)
    await db.commit()
    return user


@router.post("/login", response_model=UserOut)
async def login(body: LoginIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    user = (await db.execute(select(User).where(User.username == body.username.lower()))).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(user.password_hash, body.password):
        audit.record(db, "auth.login_failed", detail={"username": body.username[:64]})
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail={"code": "invalid_credentials"})
    audit.record(db, "auth.login", actor_id=user.id)
    await _start_session(db, user, request, response)
    await db.commit()
    return user


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        await db.execute(delete(UserSession).where(UserSession.token_hash == hash_token(token)))
        await db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(current_user)):
    return user


@router.post("/password", status_code=204)
async def change_password(
    body: PasswordChangeIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    if not verify_password(user.password_hash, body.current_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail={"code": "invalid_current_password"})
    user.password_hash = hash_password(body.new_password)
    audit.record(db, "auth.password_changed", actor_id=user.id, target=f"user:{user.id}")
    await db.commit()
