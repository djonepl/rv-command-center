"""What can be entered about the RV, the truck and the two hitched together.

Inches, pounds, US gallons and psi, as on the vehicles' own labels. Nothing about the truck is assumed: every figure
starts empty, and each one remembers where it came from.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


def size(default: float | None, title: str):
    return Field(default, gt=0, le=2400, title=f"{title} (inches)")


def weight(default: float | None, title: str):
    return Field(default, ge=0, le=100_000, title=f"{title} (lb)")


def volume(default: float | None, title: str):
    return Field(default, ge=0, le=1000, title=f"{title} (gal)")


def rating(title: str):
    return Field(None, gt=0, le=200_000, title=f"{title} (lb)")


def text(title: str, limit: int = 80, default: str = ""):
    return Field(default, max_length=limit, title=title)


class RvInfoSettings(BaseModel):
    name: str = Field("2027 Grand Design Influence 3904BH", max_length=120, title="RV")
    show_on_dashboard: bool = Field(True, title="Show height and length on the dashboard and wall display")
    height_in: float | None = size(161, "Exterior height")
    height_measured: bool = Field(False, title="The height was measured on the RV (not the published figure)")
    length_in: float | None = size(512, "Exterior length")
    width_in: float | None = size(101, "Exterior width")
    interior_height_in: float | None = size(101, "Interior height")
    dry_weight_lb: float | None = weight(16_000, "Dry weight (UVW)")
    pin_weight_lb: float | None = weight(2_700, "Hitch / pin weight")
    gvwr_lb: float | None = weight(19_000, "GVWR")
    axle_rating_lb: float | None = rating("Axle rating, all axles together")
    ratings_from_label: bool = Field(False, title="GVWR and axle rating were read from the RV's own label")
    fresh_gal: float | None = volume(83, "Fresh water")
    gray_gal: float | None = volume(106, "Gray water")
    black_gal: float | None = volume(106, "Black water")
    propane: str = Field("2 × 30 lb", max_length=60, title="Propane")
    slideouts: int | None = Field(4, ge=0, le=20, title="Slideouts")
    sleeps: int | None = Field(9, ge=0, le=50, title="Sleeps up to")
    notes: str = Field("", max_length=2000, title="Notes")

    # The tires on the RV when this was added. Only entered figures: nothing here reads the tire pressure sensors.
    tire_make: str = text("Tire manufacturer", default="Cooper")
    tire_model: str = text("Tire model", default="Work Series RHT 2")
    tire_size: str = text("Tire size", 40, "215/75R17.5")
    tire_load_range: str = text("Tire load range", 20, "H")
    tire_load_index: str = text("Tire load index", 20, "135/133L")
    tire_speed_rating: str = text("Tire speed rating", 40, "L (75 MPH)")
    tire_max_load_lb: float | None = Field(4805, gt=0, le=20_000, title="Maximum load per tire, single (lb)")
    tire_max_psi: float | None = Field(123, gt=0, le=200, title="Maximum cold tire pressure (psi)")
    tire_psi: float | None = Field(123, gt=0, le=200, title="Recommended cold tire pressure (psi)")
    tire_psi_verified: bool = Field(False, title="The recommended cold pressure was verified")
    tire_count: int | None = Field(4, ge=1, le=20, title="Number of tires")
    tire_wheel_in: float | None = Field(17.5, gt=0, le=40, title="Wheel diameter (inches)")


Source = Literal["label", "measured", "published"]


class TruckSpecs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    year: int | None = Field(None, ge=1950, le=2100, title="Year")
    manufacturer: str = text("Manufacturer", default="RAM")
    model: str = text("Model", default="3500")
    trim: str = text("Trim")
    vin: str = text("VIN", 20)
    plate: str = text("License plate", 16)
    plate_state: str = text("Registration state", 40)
    purchased_on: date | None = Field(None, title="Purchase date")

    height_in: float | None = size(None, "Height")
    length_in: float | None = size(None, "Length")
    width_in: float | None = size(None, "Width")
    width_mirrors_in: float | None = size(None, "Width with mirrors")
    wheelbase_in: float | None = size(None, "Wheelbase")
    bed_length_in: float | None = size(None, "Bed length")

    engine: str = text("Engine")
    transmission: str = text("Transmission")
    drivetrain: str = text("Drivetrain", 40)
    axle_ratio: str = text("Axle ratio", 20)
    rear_wheels: Literal["single", "dual"] | None = Field(None, title="Rear wheels")
    fuel_gal: float | None = Field(None, gt=0, le=1000, title="Fuel capacity (gal)")
    def_gal: float | None = Field(None, gt=0, le=1000, title="DEF capacity (gal)")
    tire_front: str = text("Front tire size", 40)
    tire_rear: str = text("Rear tire size", 40)
    tire_front_psi: float | None = Field(None, gt=0, le=200, title="Front tire pressure (psi)")
    tire_rear_psi: float | None = Field(None, gt=0, le=200, title="Rear tire pressure (psi)")

    gvwr_lb: float | None = rating("GVWR")
    gcwr_lb: float | None = rating("GCWR")
    gawr_front_lb: float | None = rating("Front GAWR")
    gawr_rear_lb: float | None = rating("Rear GAWR")
    payload_lb: float | None = rating("Payload on the sticker")
    curb_lb: float | None = rating("Curb weight")
    max_fifth_wheel_lb: float | None = rating("Maximum fifth-wheel towing capacity")
    hitch_make: str = text("Hitch manufacturer")
    hitch_model: str = text("Hitch model")
    hitch_rating_lb: float | None = rating("Hitch weight rating")
    hitch_vertical_lb: float | None = rating("Maximum vertical hitch load")
    hitch_weight_lb: float | None = rating("Hitch installed weight")
    notes: str = text("Notes", 4000)


PRIVATE = ("vin", "plate", "plate_state", "purchased_on")  # adults only
NUMBERS = tuple(k for k in TruckSpecs.model_fields if k.endswith(("_in", "_lb", "_gal", "_psi")))


class RigSpecs(BaseModel):
    """Measured with a tape on the hitched rig. There is nothing published to start from."""

    model_config = ConfigDict(extra="forbid")

    length_in: float | None = size(None, "Combined length, hitched")
    length_on: date | None = Field(None, title="Length measured on")
    height_in: float | None = size(None, "Highest point, hitched")
    height_on: date | None = Field(None, title="Height measured on")
    notes: str = text("Notes", 2000)
