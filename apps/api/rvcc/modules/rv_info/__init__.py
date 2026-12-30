"""Equipment: the RV's and the truck's specifications, the two hitched together, and scale weighings.

The module keeps its first id, rv_info, so settings, links and the modules that read it (water meter) stay as they were.
The RV's numbers are module settings, so an admin can change every one of them in the app. They start as Grand Design's
published figures for the 2027 Influence 3904BH. Nothing about the truck is assumed.
"""

from fastapi import APIRouter, Depends, Request

from rvcc.core.contract import ModuleManifest, NavEntry
from rvcc.core.deps import current_user
from rvcc.core.models import User

from .routes import router as equipment
from .specs import RvInfoSettings

router = APIRouter(tags=["equipment"])
router.include_router(equipment)


@router.get("/api/rv-info", response_model=RvInfoSettings)
async def rv_info(request: Request, _: User = Depends(current_user)):
    """The RV's specs. Admins change them through the module settings."""
    return RvInfoSettings.model_validate(request.app.state.registry.settings_for("rv_info"))


manifest = ModuleManifest(
    id="rv_info",
    name="Equipment",
    version="0.2.0",
    description="The RV and the truck: sizes, ratings and capacities, the two hitched together, and scale weighings. "
                "The RV's height and length show at the top of the dashboard and wall display.",
    depends_on=("control_center",),
    settings_model=RvInfoSettings,
    nav=[NavEntry(id="rv_info.page", label="Equipment", path="/equipment", icon="trailer")],
    router=router,
)
