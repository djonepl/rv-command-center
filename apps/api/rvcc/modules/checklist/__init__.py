"""Application 2: RV Checklist. Works with every Control Center module disabled.

Configurable templates (versioned on publish), travel cycles that pin a template version,
family task assignments, dependencies, safety-critical adult confirmation, live sync and history.
"""

from rvcc.core.contract import CardSpec, ModuleManifest, NavEntry

from . import models  # noqa: F401  (register tables)
from .routes import router

manifest = ModuleManifest(
    id="checklist",
    name="Checklist",
    version="0.2.0",
    description="Setup and breakdown procedures, family task assignments, travel stages and history.",
    is_app=True,
    nav=[NavEntry(id="checklist.today", label="Checklist", path="/checklist", icon="checklist")],
    cards=[CardSpec(id="checklist.progress", title="Checklist progress", default_order=90)],
    router=router,
)
