import os

os.environ.setdefault("RVCC_DATABASE_URL", "postgresql+asyncpg://rvcc:rvcc@localhost:5432/rvcc_test")
os.environ["RVCC_DEMO_MODE"] = "true"

import asyncio
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from pydantic import BaseModel, SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from rvcc.config import get_settings
from rvcc.core.contract import ModuleManifest, NavEntry, TestResult
from rvcc.db import db
from rvcc.main import create_app
from rvcc.modules import builtin_manifests

API_DIR = Path(__file__).resolve().parents[1]
DB_URL = os.environ["RVCC_DATABASE_URL"]


class WidgetSettings(BaseModel):
    refresh_seconds: int = 30
    label: str = "Widget"
    api_key: SecretStr | None = None


async def _widget_test(settings: dict) -> TestResult:
    return TestResult(ok=bool(settings.get("api_key")), detail="api key present" if settings.get("api_key") else "no key")


def fake_manifests() -> list[ModuleManifest]:
    """A small dependency chain used by registry tests: base <- addon."""
    return [
        ModuleManifest(
            id="test_base", name="Test base", version="1.0.0", settings_model=WidgetSettings,
            nav=[NavEntry(id="test_base.page", label="Base", path="/base")], test_connection=_widget_test,
        ),
        ModuleManifest(id="test_addon", name="Test addon", version="1.0.0", depends_on=("test_base",)),
    ]


def all_manifests() -> list[ModuleManifest]:
    return builtin_manifests() + fake_manifests()


@pytest.fixture(scope="session", autouse=True)
async def migrated_database():
    get_settings.cache_clear()
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
    await engine.dispose()
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "migrations"))
    cfg.attributes["database_url"] = DB_URL
    await asyncio.to_thread(command.upgrade, cfg, "head")
    db.init(DB_URL)
    yield
    await db.dispose()


@pytest.fixture(autouse=True)
async def clean_tables():
    async with db.engine.begin() as conn:
        tables = (await conn.execute(text(
            "select tablename from pg_tables where schemaname='public' and tablename <> 'alembic_version'"
        ))).scalars().all()
        await conn.execute(text(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE"))
    from rvcc.modules import network

    network._reset()  # usage counters and demo priority live in memory
    from rvcc.modules import smart_devices

    smart_devices._watched_ids.update(ids=[], at=0.0)  # the fast-watch list is cached in memory
    from rvcc.modules import automations

    automations._watch_cache["ids"] = []  # and so are the entities automations wait for
    yield


@pytest.fixture(autouse=True)
def no_internet_lookups(monkeypatch):
    """Tests never call the internet weather and place services; tests that need them fake them."""
    from rvcc.adapters import AdapterError, geocode, routing, weather
    from rvcc.modules import location

    async def offline(*a, **k):
        raise AdapterError("offline in tests")

    for mod, names in ((geocode, ("reverse", "context")), (weather, ("forecast", "alerts", "along")), (routing, ("route",))):
        for name in names:
            monkeypatch.setattr(mod, name, offline)
    monkeypatch.setattr(location, "_lookup", {"at": -1e9, "failed": False})

    from rvcc.modules.trips import route_weather

    monkeypatch.setattr(route_weather, "_last", {})
    monkeypatch.setattr(route_weather, "NAME_PAUSE", 0)

    from rvcc.modules import network

    async def no_probe(*a, **k):
        return None

    monkeypatch.setattr(network, "probe", no_probe)


@pytest.fixture
async def app():
    application = create_app(all_manifests(), run_background=False)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _login(c: httpx.AsyncClient, username: str, password: str) -> None:
    r = await c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text


@pytest.fixture
async def admin(client):
    r = await client.post("/api/auth/setup", json={"username": "admin", "display_name": "Admin", "password": "admin-pass-1"})
    assert r.status_code == 201, r.text
    return client


@pytest.fixture
async def make_client(app):
    """Factory for extra signed-in clients (other family members on other devices)."""
    clients = []

    async def factory(username: str, password: str) -> httpx.AsyncClient:
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        await _login(c, username, password)
        clients.append(c)
        return c

    yield factory
    for c in clients:
        await c.aclose()
