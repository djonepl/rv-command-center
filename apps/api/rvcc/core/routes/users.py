import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from rvcc.core import audit
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import emit
from rvcc.core.models import Role, User, UserSession
from rvcc.core.schemas import UserCreateIn, UserOut, UserUpdateIn
from rvcc.core.security import hash_password
from rvcc.db import get_db

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=list[UserOut])
async def list_users(_: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """All signed-in users can see the household list (needed for task assignment)."""
    return (await db.execute(select(User).order_by(User.display_name))).scalars().all()


@router.post("", response_model=UserOut, status_code=201)
async def create_user(
    body: UserCreateIn, admin: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)
):
    user = User(
        username=body.username.lower(),
        display_name=body.display_name,
        role=body.role.value,
        color=body.color,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "username_taken"}) from exc
    audit.record(db, "user.created", actor_id=admin.id, target=f"user:{user.id}", detail={"role": user.role})
    emit(db, "user.updated", {"user_id": str(user.id)})
    await db.commit()
    return user


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID,
    body: UserUpdateIn,
    admin: User = Depends(require_role(Role.admin)),
    db: AsyncSession = Depends(get_db),
):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "not_found"})
    if user.version != body.version:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "version_conflict", "current": user.version})
    changes = body.model_dump(exclude_unset=True, exclude={"version", "password"})
    demoting = "role" in changes and changes["role"] != Role.admin and user.role == Role.admin
    deactivating = changes.get("is_active") is False and user.role == Role.admin
    if demoting or deactivating:
        admins = await db.scalar(
            select(func.count()).select_from(User).where(User.role == Role.admin.value, User.is_active.is_(True))
        )
        if admins <= 1:
            raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "last_admin"})
    for key, value in changes.items():
        setattr(user, key, value.value if isinstance(value, Role) else value)
    if body.password:
        user.password_hash = hash_password(body.password)
    if body.password or changes.get("is_active") is False:
        await db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    audit.record(
        db, "user.updated", actor_id=admin.id, target=f"user:{user.id}",
        detail={"fields": sorted(changes) + (["password"] if body.password else [])},
    )
    emit(db, "user.updated", {"user_id": str(user.id)})
    try:
        await db.commit()
    except StaleDataError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "version_conflict"}) from exc
    await db.refresh(user)
    return user
