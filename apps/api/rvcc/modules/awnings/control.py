"""Phase 2 is not here. This file says so in code.

There is no endpoint, no service call and no Atlas tool that moves an awning. The Home Assistant module refuses every cover and
every entity that looks like an awning motor, slide-out, leveling, landing gear or stabilizer (homeassistant/motion_guard.py).

What Phase 2 will have to bring, after a separate approval by the owner (docs/AWNINGS.md has the whole list):
- proof that a lost connection or a failed controller cannot leave a motor running, tested at the RV. A software timer is no proof;
- its own narrow path for exactly the two entities below, never a general cover or motor call;
- commands that expire by themselves within a second or so while a finger holds the button, and a stop that always goes first;
- an entry in awning_commands for every command, allowed or refused.
"""

CONTROLS_ENABLED = False  # a constant, not a setting

# The only motors Phase 2 may ever ask for. Slide-outs, leveling, landing gear and stabilizers can never be added.
APPROVED = {"front": "gd_compass_front_awning", "rear": "gd_compass_rear_awning"}


def describe() -> dict:
    return {"enabled": CONTROLS_ENABLED, "phase": 1,
            "text": "Monitoring only. RVCC cannot move the awnings. Use the factory controls and watch the awning while it moves."}
