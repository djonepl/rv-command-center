"""Built-in modules. Adding a module = adding a package here and listing its manifest below."""

from rvcc.core.contract import ModuleManifest


def builtin_manifests() -> list[ModuleManifest]:
    from rvcc.modules.alerts import manifest as alerts
    from rvcc.modules.announcements import manifest as announcements
    from rvcc.modules.cameras import manifest as cameras
    from rvcc.modules.checklist import manifest as checklist
    from rvcc.modules.compass import manifest as compass
    from rvcc.modules.control_center import manifest as control_center
    from rvcc.modules.location import manifest as location
    from rvcc.modules.homeassistant import manifest as homeassistant
    from rvcc.modules.maintenance import manifest as maintenance
    from rvcc.modules.network import manifest as network
    from rvcc.modules.outlets import manifest as outlets
    from rvcc.modules.power import manifest as power
    from rvcc.modules.propane import manifest as propane
    from rvcc.modules.reservations import manifest as reservations
    from rvcc.modules.shopping import manifest as shopping
    from rvcc.modules.rv_sensors import manifest as rv_sensors
    from rvcc.modules.starlink import manifest as starlink
    from rvcc.modules.tbb_power import manifest as tbb_power
    from rvcc.modules.trips import manifest as trips
    from rvcc.modules.unifi import manifest as unifi
    from rvcc.modules.weather import manifest as weather

    return [control_center, checklist, power, rv_sensors, location, weather, network, starlink, unifi, reservations, trips, maintenance,
            homeassistant, propane, tbb_power, compass, shopping, cameras, outlets, alerts, announcements]
