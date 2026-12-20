"""What an automation is made of: triggers (when), conditions (only if), actions (do) and what happens afterwards.

Nothing names a brand or a particular device. Triggers and conditions watch any Home Assistant entity
(a Matter hatch sensor, a Zigbee door, a Wi-Fi plug...), lights come from the lighting registry by their
short id (Compass, SONOFF, IKEA, any other light), and "switch" takes any light or switch entity.
"""

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
Operator = Literal["above", "below", "equals", "not_equals", "unavailable"]
Severity = Literal["info", "warning", "critical"]


def _days(v: list[int]) -> list[int]:
    out = sorted(set(v))
    if any(d < 0 or d > 6 for d in out):
        raise ValueError("Days are 0 (Monday) to 6 (Sunday).")
    return out


def _entity_check(entity_id: str, operator: str, value: str, what: str) -> None:
    if not entity_id or "." not in entity_id or " " in entity_id:
        raise ValueError(f"{what}: choose the Home Assistant entity to watch.")
    if operator in ("above", "below"):
        try:
            float(value)
        except ValueError:
            raise ValueError(f"{what}: above and below need a number.") from None
    elif operator in ("equals", "not_equals") and not value:
        raise ValueError(f"{what}: enter the state to compare with (for example on, off or open).")


class Trigger(BaseModel):
    """entity: an entity starts meeting a condition (a hatch opens). sun: at sunset/sunrise (+ offset).
    time: at a local time. alert: when an alert is raised."""

    type: Literal["entity", "sun", "time", "alert"] = "entity"
    entity_id: str = Field("", max_length=255)
    operator: Operator = "equals"
    value: str = Field("on", max_length=120)
    for_seconds: int = Field(0, ge=0, le=24 * 3600)
    event: Literal["sunset", "sunrise"] = "sunset"
    offset_minutes: int = Field(0, ge=-240, le=240)
    at: str = "19:00"
    days: list[int] = Field(default_factory=list, max_length=7)  # empty = every day
    severity: Severity = "warning"
    modules: list[str] = Field(default_factory=list, max_length=40)

    @field_validator("days")
    @classmethod
    def _d(cls, v: list[int]) -> list[int]:
        return _days(v)

    @model_validator(mode="after")
    def _check(self) -> "Trigger":
        self.entity_id, self.value = self.entity_id.strip(), self.value.strip()
        if self.type == "entity":
            _entity_check(self.entity_id, self.operator, self.value, "When")
        if self.type == "time" and not HHMM.match(self.at):
            raise ValueError("When: the time is HH:MM, for example 19:30.")
        return self


class Condition(BaseModel):
    """dark: between sunset (+ offset) and sunrise (+ offset); light: the opposite. time: between two local
    times (may cross midnight). entity: an entity meets a condition right now."""

    type: Literal["dark", "light", "time", "entity"] = "dark"
    sunset_offset_minutes: int = Field(0, ge=-240, le=240)
    sunrise_offset_minutes: int = Field(0, ge=-240, le=240)
    start: str = "22:00"
    end: str = "07:00"
    days: list[int] = Field(default_factory=list, max_length=7)
    entity_id: str = Field("", max_length=255)
    operator: Operator = "equals"
    value: str = Field("", max_length=120)

    @field_validator("days")
    @classmethod
    def _d(cls, v: list[int]) -> list[int]:
        return _days(v)

    @model_validator(mode="after")
    def _check(self) -> "Condition":
        self.entity_id, self.value = self.entity_id.strip(), self.value.strip()
        if self.type == "time" and not (HHMM.match(self.start) and HHMM.match(self.end)):
            raise ValueError("Only if: times are HH:MM, for example 22:00.")
        if self.type == "entity":
            _entity_check(self.entity_id, self.operator, self.value, "Only if")
        return self


class Action(BaseModel):
    """light: a registry light on/off, with brightness and color. flash: blink a registry light (optionally in a
    color), then put it back. scene: run a lighting scene. switch: any light or switch entity on/off.
    announce: say a message on the speakers. script: start a Home Assistant script. delay: wait."""

    type: Literal["light", "flash", "scene", "switch", "announce", "script", "delay"]
    device: str = Field("", max_length=32)  # light, flash
    on: bool = True  # light, switch
    brightness_pct: int | None = Field(None, ge=1, le=100)  # light, flash
    hs_color: tuple[float, float] | None = None  # light, flash (color lights)
    color_temp_kelvin: int | None = Field(None, ge=1000, le=10000)  # light (color lights)
    times: int = Field(3, ge=1, le=30)  # flash
    seconds: float = Field(1.0, ge=0.5, le=10)  # flash: time each way
    until_end: bool = False  # flash: keep flashing until the automation ends (at most 30 minutes)
    scene: str = Field("", max_length=32)
    entity_id: str = Field("", max_length=255)  # switch, script
    message: str = Field("", max_length=300)  # announce
    destinations: list[str] = Field(default_factory=list, max_length=20)  # announce; empty = every enabled speaker
    delay_seconds: int = Field(10, ge=1, le=3600)

    @model_validator(mode="after")
    def _check(self) -> "Action":
        t = self.type
        if self.hs_color is not None and self.color_temp_kelvin is not None:
            raise ValueError("A light takes a color or a white temperature, not both.")
        if self.hs_color is not None:
            h, sat = self.hs_color
            if not (0 <= h <= 360 and 0 <= sat <= 100):
                raise ValueError("Color is hue 0-360 and saturation 0-100.")
            self.hs_color = (round(h, 1), round(sat, 1))
        if t in ("light", "flash") and not self.device:
            raise ValueError("Choose the light.")
        if t == "light" and not self.on:
            self.brightness_pct = self.hs_color = self.color_temp_kelvin = None
        if t == "flash":
            self.color_temp_kelvin = None
        if t == "scene" and not self.scene:
            raise ValueError("Choose the scene.")
        if t in ("switch", "script"):
            self.entity_id = self.entity_id.strip()
            ok = ("light", "switch") if t == "switch" else ("script",)
            if self.entity_id.split(".", 1)[0] not in ok or "." not in self.entity_id:
                raise ValueError(f"{'Switch' if t == 'switch' else 'Script'}: needs a {' or '.join(ok)} entity, "
                                 f"not {self.entity_id!r}.")
        if t == "announce":
            self.message = self.message.strip()
            self.destinations = list(dict.fromkeys(d.strip() for d in self.destinations if d.strip()))
            if not self.message:
                raise ValueError("Say: enter the message.")
        return self

    def changes_lights(self) -> bool:
        return self.type in ("light", "flash", "scene", "switch")


class AutomationIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    enabled: bool = True
    triggers: list[Trigger] = Field(..., min_length=1, max_length=6)
    conditions: list[Condition] = Field(default_factory=list, max_length=6)
    actions: list[Action] = Field(..., min_length=1, max_length=12)
    # Afterwards: when an "entity" trigger stops being true (the hatch closes), or after end_after_minutes.
    end: Literal["nothing", "restore", "actions"] = "restore"
    end_actions: list[Action] = Field(default_factory=list, max_length=12)
    end_after_minutes: int | None = Field(None, ge=1, le=24 * 60)
    cooldown_seconds: int = Field(0, ge=0, le=24 * 3600)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Give the automation a name.")
        return v

    @model_validator(mode="after")
    def _check(self) -> "AutomationIn":
        if self.end == "actions" and not self.end_actions:
            raise ValueError("Afterwards: add at least one action, or choose another option.")
        if self.end != "actions":
            self.end_actions = []
        if any(a.type == "flash" and a.until_end for a in self.actions) and not self.has_end():
            raise ValueError("Flash until it ends needs an end: a sensor trigger or 'End after' minutes.")
        return self

    def has_end(self) -> bool:
        return self.end_after_minutes is not None or any(t.type == "entity" for t in self.triggers)


class AutomationOut(AutomationIn):
    id: uuid.UUID
    position: int
    active: bool
    active_since: datetime | None
    ends_at: datetime | None
    last_fired_at: datetime | None
    last_ended_at: datetime | None
    last_result: str | None
