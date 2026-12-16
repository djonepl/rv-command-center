import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from rvcc.core.models import Role

USERNAME = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
PASSWORD = Field(min_length=8, max_length=200)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str
    display_name: str
    role: Role
    is_active: bool
    color: str | None
    version: int


class SetupIn(BaseModel):
    username: str = USERNAME
    display_name: str = Field(min_length=1, max_length=120)
    password: str = PASSWORD


class LoginIn(BaseModel):
    username: str
    password: str


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str = PASSWORD


class UserCreateIn(BaseModel):
    username: str = USERNAME
    display_name: str = Field(min_length=1, max_length=120)
    role: Role = Role.member
    password: str = PASSWORD
    color: str | None = Field(default=None, max_length=16)


class UserUpdateIn(BaseModel):
    version: int
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    role: Role | None = None
    is_active: bool | None = None
    color: str | None = Field(default=None, max_length=16)
    password: str | None = Field(default=None, min_length=8, max_length=200)


class ModuleOut(BaseModel):
    id: str
    name: str
    version: str
    description: str
    is_app: bool
    category: str = "Other"
    depends_on: list[str]
    dependents: list[str]
    nav: list[dict[str, Any]]
    cards: list[dict[str, Any]]
    has_settings: bool
    can_test_connection: bool
    enabled: bool
    health: str
    health_detail: str | None
    health_checked_at: datetime | None


class ModuleChangeOut(BaseModel):
    changed: list[str]
    modules: list[ModuleOut]


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    at: datetime
    actor_id: uuid.UUID | None
    action: str
    target: str | None
    detail: dict[str, Any]
