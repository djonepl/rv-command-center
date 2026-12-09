"""Application 2: RV Checklist. Works with every Control Center module disabled.

Phase 1 registers the module and its navigation. The checklist engine arrives in phase 2.
"""

from fastapi import APIRouter, Depends

from rvcc.core.contract import CardSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user

router = APIRouter(prefix="/api/checklist", tags=["checklist"])


@router.get("/status")
async def status(_=Depends(current_user)) -> dict:
    return {"module": "checklist", "phase": 1, "active_cycle": None}


manifest = ModuleManifest(
    id="checklist",
    name="Checklist",
    version="0.1.0",
    description="Setup and breakdown procedures, family task assignments, travel stages and history.",
    is_app=True,
    nav=[
        NavEntry(id="checklist.today", label="Checklist", path="/checklist", icon="checklist"),
    ],
    cards=[CardSpec(id="checklist.progress", title="Checklist progress", default_order=90)],
    router=router,
)
