from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


def _hidden(default, title: str, **kw):
    return Field(default, title=title, json_schema_extra={"ui_hidden": True}, **kw)  # shown on Settings > Presence


class PresenceSettings(BaseModel):
    # ---- detection
    grace_minutes: int = _hidden(10, "Away after (minutes)", ge=3, le=240)
    router_grace_minutes: int = _hidden(20, "Away after, when only the router can tell (minutes)", ge=3, le=240)
    arrival_seconds: int = _hidden(30, "Home after (seconds)", ge=0, le=600)
    evaluate_seconds: int = _hidden(30, "Look every (seconds)", ge=15, le=300)
    override_hours: int = _hidden(4, "A manual choice ends after (hours)", ge=1, le=168)
    history_days: int = _hidden(90, "Keep the history (days)", ge=7, le=730)
    # ---- where Atlas speaks
    routing: bool = _hidden(True, "Quiet speakers while nobody is home")
    away_info: bool = _hidden(True, "While away, phones also get information")
    # ---- leaving
    departure_check: bool = _hidden(True, "Check the RV when everyone has left")
    departure_summary: bool = _hidden(False, "Also say so when all is well")
    address_name: str = _hidden("", "Atlas may address (name, empty = nobody)", max_length=40)
    inside_low_f: int = _hidden(45, "Too cold inside (°F)", ge=-20, le=75)
    inside_high_f: int = _hidden(88, "Too warm inside (°F)", ge=60, le=130)
    # ---- coming home
    welcome: bool = _hidden(False, "Welcome home on the speakers")
    welcome_quiet: bool = _hidden(True, "Also when nothing happened")
    welcome_min_minutes: int = _hidden(60, "Only after at least (minutes) away", ge=10, le=1440)
    welcome_wait_seconds: int = _hidden(60, "Wait for the others (seconds)", ge=0, le=600)
    # ---- Pet Mode
    pet_names: str = _hidden("the dog", "Who stays in the RV", max_length=60)
    pet_high_f: int = _hidden(80, "Too warm (°F)", ge=60, le=110)
    pet_danger_high_f: int = _hidden(85, "Dangerously warm (°F)", ge=65, le=120)
    pet_low_f: int = _hidden(50, "Too cold (°F)", ge=0, le=70)
    pet_danger_low_f: int = _hidden(40, "Dangerously cold (°F)", ge=-20, le=65)
    pet_sensors: list[str] = _hidden([], "Temperature sensors (empty = all rooms)", max_length=20)
    pet_ac_entity: str = _hidden("", "Air conditioner in Home Assistant (only read)", max_length=255)
    pet_battery_v: float = _hidden(12.0, "Battery low below (volts, 0 = don't check)", ge=0, le=60)
    pet_blind_minutes: int = _hidden(5, "Warn when the temperature is missing for (minutes)", ge=2, le=60)
    pet_stale_minutes: int = _hidden(90, "A reading is too old after (minutes)", ge=10, le=720)
    pet_repeat_minutes: int = _hidden(5, "Repeat urgent alerts every (minutes)", ge=1, le=60)
    pet_critical_repeat_minutes: int = _hidden(2, "Repeat critical alerts every (minutes)", ge=1, le=60)
    pet_escalate_minutes: int = _hidden(15, "Urgent becomes critical when nobody reacts for (minutes)", ge=5, le=120)

    @field_validator("pet_ac_entity")
    @classmethod
    def _entity(cls, v: str) -> str:
        v = v.strip()
        if v and v.split(".")[0] not in ("climate", "switch", "binary_sensor", "sensor"):
            raise ValueError("Choose a climate, switch, binary_sensor or sensor entity.")
        return v

    @field_validator("address_name", "pet_names")
    @classmethod
    def _strip(cls, v: str) -> str:
        return " ".join(v.split())

    @model_validator(mode="after")
    def _order(self):
        if not self.pet_danger_low_f < self.pet_low_f < self.pet_high_f < self.pet_danger_high_f:
            raise ValueError("The Pet Mode limits must go up from dangerously cold, too cold, too warm to dangerously warm.")
        if self.inside_low_f >= self.inside_high_f:
            raise ValueError("Too cold inside must be lower than too warm inside.")
        return self


Mode = Literal["enabled", "optional", "off"]


def settings_from(registry) -> PresenceSettings:
    return PresenceSettings.model_validate(registry.settings_for("presence") if registry is not None else {})
