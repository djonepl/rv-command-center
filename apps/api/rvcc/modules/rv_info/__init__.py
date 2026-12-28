"""RV info: the RV's size, weights and capacities, with height and length on the dashboards.

The numbers are module settings, so an admin can change every one of them in the app. They start
as Grand Design's published figures for the 2027 Influence 3904BH. Lengths are stored in inches,
weights in pounds and volumes in US gallons, as on the RV's own labels; screens convert for metric.
"""

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from rvcc.core.contract import ModuleManifest, NavEntry
from rvcc.core.deps import current_user
from rvcc.core.models import User


def _size(default: float | None, title: str):
    return Field(default, gt=0, le=2400, title=f"{title} (inches)")


def _weight(default: float | None, title: str):
    return Field(default, ge=0, le=100_000, title=f"{title} (lb)")


def _volume(default: float | None, title: str):
    return Field(default, ge=0, le=1000, title=f"{title} (gal)")


class RvInfoSettings(BaseModel):
    name: str = Field("2027 Grand Design Influence 3904BH", max_length=120, title="RV")
    show_on_dashboard: bool = Field(True, title="Show height and length on the dashboard and wall display")
    height_in: float | None = _size(161, "Exterior height")
    height_measured: bool = Field(False, title="The height was measured on the RV (not the published figure)")
    length_in: float | None = _size(512, "Exterior length")
    width_in: float | None = _size(101, "Exterior width")
    interior_height_in: float | None = _size(101, "Interior height")
    dry_weight_lb: float | None = _weight(16_000, "Dry weight (UVW)")
    pin_weight_lb: float | None = _weight(2_700, "Hitch / pin weight")
    gvwr_lb: float | None = _weight(19_000, "GVWR")
    fresh_gal: float | None = _volume(83, "Fresh water")
    gray_gal: float | None = _volume(106, "Gray water")
    black_gal: float | None = _volume(106, "Black water")
    propane: str = Field("2 × 30 lb", max_length=60, title="Propane")
    slideouts: int | None = Field(4, ge=0, le=20, title="Slideouts")
    sleeps: int | None = Field(9, ge=0, le=50, title="Sleeps up to")
    notes: str = Field("", max_length=2000, title="Notes")


router = APIRouter(prefix="/api/rv-info", tags=["rv-info"])


@router.get("", response_model=RvInfoSettings)
async def rv_info(request: Request, _: User = Depends(current_user)):
    """The RV's specs. Admins change them through the module settings."""
    return RvInfoSettings.model_validate(request.app.state.registry.settings_for("rv_info"))


manifest = ModuleManifest(
    id="rv_info",
    name="RV info",
    version="0.1.0",
    description="The RV's height, length, weights and tank sizes. Height and length show at the top of the dashboard and wall display.",
    depends_on=("control_center",),
    settings_model=RvInfoSettings,
    nav=[NavEntry(id="rv_info.page", label="RV info", path="/rv-info", icon="trailer")],
    router=router,
)
