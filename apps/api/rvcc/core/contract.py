"""The module contract.

Every module (including the two top-level apps) describes itself with a ModuleManifest.
The core reads manifests at startup; it never imports a module's internals.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter
from pydantic import BaseModel

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from rvcc.core.events import Event


@dataclass(frozen=True)
class NavEntry:
    id: str
    label: str
    path: str
    icon: str = "square"
    min_role: str = "viewer"


@dataclass(frozen=True)
class CardSpec:
    """A dashboard card the module offers. The web app renders it by id."""

    id: str
    title: str
    default_order: int = 100


@dataclass(frozen=True)
class JobSpec:
    """A background job that runs only while its module is enabled."""

    name: str
    interval_seconds: float
    run: Callable[["JobContext"], Awaitable[None]]
    # Optional settings key that overrides interval_seconds (e.g. "poll_seconds").
    interval_setting: str | None = None


@dataclass
class JobContext:
    module_id: str
    settings: dict[str, Any]
    registry: Any = None  # the module registry, for jobs that look at other modules


EventHandler = Callable[["Event", "AsyncSession"], Awaitable[None]]


@dataclass(frozen=True)
class AlertCondition:
    """A condition a module currently sees. The alerts module raises, updates and clears alerts from these.

    The key identifies the condition: while it keeps being reported the alert stays (no repeat
    notification); a change to a more severe level re-notifies; when it is no longer reported it clears.
    """

    key: str
    severity: str  # info, warning, critical
    title: str
    detail: str
    module: str
    entity_id: str | None = None


AlertSource = Callable[["AsyncSession", Any], Awaitable[list[AlertCondition]]]


@dataclass(frozen=True)
class TestResult:
    ok: bool
    detail: str


@dataclass
class ModuleManifest:
    id: str
    name: str
    version: str
    description: str = ""
    # Top-level applications get their own section in navigation.
    is_app: bool = False
    depends_on: tuple[str, ...] = ()
    default_enabled: bool = True
    # Settings are validated with this model. SecretStr fields are stored apart and redacted.
    settings_model: type[BaseModel] | None = None
    nav: list[NavEntry] = field(default_factory=list)
    cards: list[CardSpec] = field(default_factory=list)
    router: APIRouter | None = None
    jobs: list[JobSpec] = field(default_factory=list)
    # event type -> handler. Handlers must be idempotent (events can be redelivered).
    event_handlers: dict[str, EventHandler] = field(default_factory=dict)
    test_connection: Callable[[dict[str, Any]], Awaitable[TestResult]] | None = None
    # Optional: called by the alerts module on each check while this module is enabled.
    alert_conditions: AlertSource | None = None
    # Group in the module manager (built-in modules get theirs from rvcc.modules.CATEGORIES).
    category: str = "Other"

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "is_app": self.is_app,
            "category": self.category,
            "depends_on": list(self.depends_on),
            "nav": [vars(n) for n in self.nav],
            "cards": [vars(c) for c in self.cards],
            "has_settings": self.settings_model is not None,
            "can_test_connection": self.test_connection is not None,
        }
