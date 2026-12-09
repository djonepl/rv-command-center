"""Application 1: RV Control Center. Equipment, travel and network monitoring (read-only).

Phase 1 registers the app and its dashboard route. Cards and providers arrive in phase 3.
"""

from fastapi import APIRouter, Depends

from rvcc.core.contract import ModuleManifest, NavEntry
from rvcc.core.deps import current_user

router = APIRouter(prefix="/api/control-center", tags=["control-center"])


@router.get("/status")
async def status(_=Depends(current_user)) -> dict:
    return {"module": "control_center", "phase": 1}


manifest = ModuleManifest(
    id="control_center",
    name="Control Center",
    version="0.1.0",
    description="At-a-glance RV status: location, weather, stays, internet, power and sensors.",
    is_app=True,
    nav=[NavEntry(id="control_center.dashboard", label="Control Center", path="/control-center", icon="gauge")],
    router=router,
)
