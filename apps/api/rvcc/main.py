import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, status

from rvcc import __version__
from rvcc.config import get_settings
from rvcc.core.contract import ModuleManifest
from rvcc.core.events import dispatcher
from rvcc.core.realtime import hub
from rvcc.core.registry import Registry
from rvcc.core.routes import auth, modules, system, users
from rvcc.db import db
from rvcc.modules import builtin_manifests


def require_module(module_id: str):
    async def dependency(request: Request) -> None:
        if not request.app.state.registry.is_enabled(module_id):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, detail={"code": "module_disabled", "module": module_id}
            )

    return dependency


def create_app(manifests: list[ModuleManifest] | None = None, *, run_background: bool = True) -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    registry = Registry()
    for manifest in manifests if manifests is not None else builtin_manifests():
        registry.register(manifest)

    def resolve_handlers(event_type: str):
        return [
            m.event_handlers[event_type]
            for m in registry.manifests.values()
            if event_type in m.event_handlers and registry.is_enabled(m.id)
        ]

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if db.engine is None:
            db.init(settings.database_url)
        async with db.session() as session:
            await registry.sync(session)
        dispatcher.resolve_handlers = resolve_handlers
        dispatcher.broadcast = hub.broadcast
        if run_background:
            dispatcher.start(db.sessionmaker, settings.outbox_poll_seconds)
            registry.start_all_jobs()
        yield
        if run_background:
            await registry.stop_all_jobs()
            await dispatcher.stop()

    app = FastAPI(title="RV Command Center API", version=__version__, lifespan=lifespan)
    app.state.registry = registry

    for router in (auth.router, users.router, modules.router, system.router):
        app.include_router(router)
    for manifest in registry.manifests.values():
        if manifest.router is not None:
            app.include_router(manifest.router, dependencies=[Depends(require_module(manifest.id))])
    return app
