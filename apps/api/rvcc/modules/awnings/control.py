"""What allows an awning to be moved, and why nothing is allowed today.

Real motors are off. That does not rest on this constant alone: there is no code in RVCC that could send an awning command to
Home Assistant. The only motors that exist are the simulated ones in supervise.py, and the Home Assistant module refuses every
cover and everything that looks like an awning motor, slide-out, leveling, landing gear or stabilizer (homeassistant/motion_guard.py).

Turning real control on takes a new release, after the owner's separate approval and after the GATES were shown at the RV
(docs/AWNINGS.md). It must bring its own narrow path for exactly the two entities below, never a general cover or motor call.
"""

CONTROLS_ENABLED = False  # a constant, not a setting

# The only motors that may ever be asked for. Slide-outs, leveling, landing gear, hydraulics and stabilizers can never be added.
APPROVED = {"front": "gd_compass_front_awning", "rear": "gd_compass_rear_awning"}

# What has to be shown at the RV first. Constants as well: nobody can tick them in the app.
GATES = (
    ("isolation", "Only the two awnings can be commanded, and nothing else on the gateway", False),
    ("failsafe", "The motor stops by itself when the connection or the controller fails", False),
    ("approval", "The owner has approved real operation", False),
)


def allowed() -> bool:
    return CONTROLS_ENABLED and all(ok for _, _, ok in GATES)


def describe() -> dict:
    return {"enabled": allowed(), "phase": 1,
            "text": "Monitoring only. RVCC cannot move the awnings. Use the factory controls and watch the awning while it moves."}
