"""Built-in modules. Adding a module = adding a package here and listing its manifest below."""

from rvcc.core.contract import ModuleManifest

# Groups for the module manager. A module not listed here shows under "Other".
CATEGORIES: dict[str, str] = {
    "control_center": "Apps", "checklist": "Apps",
    "alerts": "Alerts & notifications", "announcements": "Alerts & notifications",
    "email_reports": "Alerts & notifications", "notifications": "Alerts & notifications", "presence": "Alerts & notifications", "atlas": "Alerts & notifications",
    "power": "Power & tanks", "tbb_power": "Power & tanks", "propane": "Power & tanks", "rv_sensors": "Power & tanks", "water": "Power & tanks",
    "compass": "RV systems & smart home", "homeassistant": "RV systems & smart home", "outlets": "RV systems & smart home",
    "cameras": "RV systems & smart home", "sonos": "RV systems & smart home",
    "smart_devices": "RV systems & smart home", "automations": "RV systems & smart home",
    "network": "Internet & Wi-Fi", "starlink": "Internet & Wi-Fi", "unifi": "Internet & Wi-Fi",
    "location": "Travel", "weather": "Travel", "reservations": "Travel", "trips": "Travel",
    "maintenance": "Household", "shopping": "Household",
    "awnings": "RV systems & smart home",
    "rv_info": "RV systems & smart home",
}


def builtin_manifests() -> list[ModuleManifest]:
    from rvcc.modules.alerts import manifest as alerts
    from rvcc.modules.announcements import manifest as announcements
    from rvcc.modules.atlas import manifest as atlas
    from rvcc.modules.automations import manifest as automations
    from rvcc.modules.awnings import manifest as awnings
    from rvcc.modules.cameras import manifest as cameras
    from rvcc.modules.checklist import manifest as checklist
    from rvcc.modules.compass import manifest as compass
    from rvcc.modules.control_center import manifest as control_center
    from rvcc.modules.email_reports import manifest as email_reports
    from rvcc.modules.location import manifest as location
    from rvcc.modules.homeassistant import manifest as homeassistant
    from rvcc.modules.maintenance import manifest as maintenance
    from rvcc.modules.network import manifest as network
    from rvcc.modules.notifications import manifest as notifications
    from rvcc.modules.outlets import manifest as outlets
    from rvcc.modules.power import manifest as power
    from rvcc.modules.presence import manifest as presence
    from rvcc.modules.propane import manifest as propane
    from rvcc.modules.reservations import manifest as reservations
    from rvcc.modules.shopping import manifest as shopping
    from rvcc.modules.smart_devices import manifest as smart_devices
    from rvcc.modules.sonos import manifest as sonos
    from rvcc.modules.rv_info import manifest as rv_info
    from rvcc.modules.rv_sensors import manifest as rv_sensors
    from rvcc.modules.starlink import manifest as starlink
    from rvcc.modules.tbb_power import manifest as tbb_power
    from rvcc.modules.trips import manifest as trips
    from rvcc.modules.unifi import manifest as unifi
    from rvcc.modules.water import manifest as water
    from rvcc.modules.weather import manifest as weather

    manifests = [control_center, checklist, power, rv_sensors, location, weather, network, starlink, unifi, reservations, trips, maintenance, rv_info,
            homeassistant, propane, tbb_power, compass, awnings, water, smart_devices, shopping, cameras, outlets, sonos, automations, alerts, announcements, atlas, notifications, presence, email_reports]
    for m in manifests:
        if m.category == "Other":
            m.category = CATEGORIES.get(m.id, "Other")
    return manifests
