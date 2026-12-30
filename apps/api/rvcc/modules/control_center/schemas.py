from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

EquipmentKind = Literal["tank", "battery", "power", "voltage", "temperature", "humidity", "leak", "door", "status"]

# Which provider module reads each kind of equipment.
KIND_MODULE: dict[str, str] = {
    "battery": "power", "power": "power", "voltage": "power",
    "tank": "rv_sensors", "temperature": "rv_sensors", "humidity": "rv_sensors",
    "leak": "rv_sensors", "door": "rv_sensors", "status": "rv_sensors",
}
# Canonical stored units. The web app converts for display.
KIND_UNIT: dict[str, str | None] = {
    "tank": "%", "battery": "%", "power": "W", "voltage": "V", "temperature": "°C", "humidity": "%",
    "leak": None, "door": None, "status": None,
}


class EquipmentConfig(BaseModel):
    """Kind-specific options. Unknown options are kept so later adapters can add their own."""

    model_config = ConfigDict(extra="allow")

    tank_type: Literal["fresh", "gray", "black", "propane", "other"] | None = None
    capacity: float | None = Field(default=None, ge=0)
    capacity_unit: str | None = Field(default=None, max_length=8)
    role: Literal["solar", "load", "shore", "generator", "inverter", "charger", "dc_load", "other"] | None = None
    place: str | None = Field(default=None, max_length=60)  # e.g. Indoor, Fridge, Bay
    warn_above: float | None = None
    warn_below: float | None = None
    critical_above: float | None = None
    critical_below: float | None = None
    alert_when: bool | None = None  # binary sensors: which state raises an alert


class EquipmentIn(BaseModel):
    id: str | None = Field(default=None, min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9_.-]*$")
    name: str = Field(min_length=1, max_length=120)
    kind: EquipmentKind
    config: EquipmentConfig = Field(default_factory=EquipmentConfig)
    source_key: str | None = Field(default=None, max_length=200)
    enabled: bool = True
    # Only for kind "status": which provider reads it (e.g. an inverter state belongs to power).
    module: Literal["power", "rv_sensors"] | None = None

    @model_validator(mode="after")
    def check(self):
        if self.kind == "tank" and self.config.tank_type is None:
            self.config.tank_type = "other"
        if self.kind == "power" and self.config.role is None:
            self.config.role = "other"
        return self

    def owner(self) -> str:
        return self.module if self.kind == "status" and self.module else KIND_MODULE[self.kind]


class EquipmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    kind: str
    module: str
    config: dict[str, Any]
    source_key: str | None
    position: int
    enabled: bool


class ReadingOut(BaseModel):
    entity_id: str
    value: Any
    unit: str | None
    status: str
    observed_at: datetime | None
    source: str | None


class EquipmentReadingOut(EquipmentOut):
    reading: ReadingOut


class LayoutIn(BaseModel):
    order: list[str] = Field(default_factory=list, max_length=100)
    hidden: list[str] = Field(default_factory=list, max_length=100)
    # None keeps the default full-width cards (the floorplan); a list replaces them.
    wide: list[str] | None = Field(None, max_length=100)
    # Half-width cards: two side by side. A card is never both (full width wins).
    half: list[str] | None = Field(None, max_length=100)


class LayoutOut(LayoutIn):
    pass


class MobilePrefs(BaseModel):
    """What one person picked on their phone. Separate from the dashboard layout, which all screens share."""

    # Compass light keys in order. Empty = the first lights of the dashboard.
    favorite_lights: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(default_factory=list, max_length=5)
    # Floor plan layers that are switched off. New layers are therefore visible.
    hidden_layers: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(default_factory=list, max_length=40)
