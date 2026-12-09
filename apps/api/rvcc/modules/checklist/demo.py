"""Editable demonstration templates. These are EXAMPLES, not approved equipment procedures.

They are only created when an adult asks for them (or by the demo seed), and can be
edited, duplicated or archived like any other template.
"""

EXAMPLE = "Example task. Replace with your own approved procedure."


def _t(id, title, *, group=None, required=True, safety=False, deps=(), role=None, instructions=EXAMPLE):
    return {
        "id": id, "title": title, "instructions": instructions, "group": group, "required": required,
        "safety_critical": safety, "completion_policy": "manual", "depends_on": list(deps), "assign_role": role,
        "assign_user_id": None,
    }


def _departure(utilities: bool) -> list[dict]:
    breakdown = [
        _t("secure-interior", "Secure interior", group="Interior"),
        _t("stow-loose-items", "Stow loose items and close cabinets", group="Interior"),
        _t("confirm-slide-clearance", "Confirm slide clearance", group="Exterior", safety=True, role="adult"),
        _t("retract-slides", "Follow approved slide-in procedure", group="Exterior", safety=True, role="adult",
           deps=["secure-interior", "confirm-slide-clearance"]),
    ]
    if utilities:
        breakdown.insert(2, _t("prepare-utilities", "Prepare and disconnect utilities", group="Exterior"))
    return [
        {"id": "t-24", "name": "T-24 preparation", "description": "About a day before departure.", "groups": [],
         "tasks": [_t("review-route", "Review route and reservation", role="adult"),
                   _t("travel-supplies", "Prepare travel supplies")]},
        {"id": "t-12", "name": "T-12 preparation", "description": "The evening before.", "groups": [],
         "tasks": [_t("pack-belongings", "Pack loose belongings"),
                   _t("school-office", "Prepare school and office equipment", required=False)]},
        {"id": "breakdown", "name": "Breakdown", "description": "", "groups": ["Interior", "Exterior"],
         "tasks": breakdown},
        {"id": "hitch", "name": "Hitch and final inspection", "description": "", "groups": [],
         "tasks": [_t("hitch-procedure", "Follow approved hitch procedure", safety=True, role="adult",
                      deps=["retract-slides"]),
                   _t("adult-verification", "Adult verification of hitch", safety=True, role="adult",
                      deps=["hitch-procedure"]),
                   _t("walkaround-1", "Independent walkaround #1", safety=True, role="adult", deps=["hitch-procedure"]),
                   _t("walkaround-2", "Independent walkaround #2", safety=True, role="adult", deps=["hitch-procedure"])]},
        {"id": "travel", "name": "Travel", "description": "", "groups": [],
         "tasks": [_t("confirm-arrival", "Confirm arrival time and site assignment")]},
    ]


def _arrival(utilities: bool) -> list[dict]:
    exterior = [
        _t("positioning", "Follow approved positioning procedure", group="Exterior", safety=True, role="adult"),
        _t("chocks", "Follow approved chocking procedure", group="Exterior", safety=True, role="adult",
           deps=["positioning"]),
        _t("leveling", "Follow approved leveling procedure", group="Exterior", safety=True, role="adult",
           deps=["chocks"]),
    ]
    if utilities:
        exterior.append(_t("utilities", "Follow approved utility connection procedure", group="Exterior",
                           deps=["leveling"]))
    return [
        {"id": "arrival", "name": "Arrival and exterior setup", "description": "", "groups": ["Exterior"],
         "tasks": exterior},
        {"id": "interior", "name": "Interior setup", "description": "", "groups": ["Interior"],
         "tasks": [_t("restore-living", "Restore living areas", group="Interior", deps=["leveling"]),
                   _t("final-inspection", "Final inspection", group="Interior", role="adult",
                      deps=["restore-living"])]},
    ]


def demo_templates() -> list[dict]:
    full = _departure(True) + _arrival(True)
    overnight = [s for s in _departure(False) if s["id"] not in ("t-24", "t-12")] + _arrival(False)
    boondocking = _departure(False) + _arrival(False)
    boondocking[0]["tasks"].append(_t("tank-levels", "Check fresh water and holding tank plan", required=False))
    storage = _departure(True)[:3] + [
        {"id": "storage", "name": "Storage preparation", "description": "", "groups": [],
         "tasks": [_t("storage-prep", "Follow approved storage procedure", role="adult"),
                   _t("storage-check", "Final storage inspection", safety=True, role="adult",
                      deps=["storage-prep"])]}]
    return [
        {"name": "Full hookup (example)", "kind": "full_hookup",
         "description": "Demonstration template for sites with water, sewer and power.", "stages": full},
        {"name": "Overnight stop (example)", "kind": "overnight",
         "description": "Demonstration template for a quick overnight with minimal setup.", "stages": overnight},
        {"name": "Boondocking (example)", "kind": "boondocking",
         "description": "Demonstration template for stays without hookups.", "stages": boondocking},
        {"name": "Storage (example)", "kind": "storage",
         "description": "Demonstration template for putting the RV into storage.", "stages": storage},
    ]
