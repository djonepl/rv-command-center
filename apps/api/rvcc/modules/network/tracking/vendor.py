"""Who made a network card, from the MAC address, looked up locally (IEEE OUI list shipped with netaddr;
no internet lookups). Randomized ("private") addresses have the locally administered bit set: phones and
laptops use them per network, so they carry no vendor and can change."""

from functools import lru_cache


def randomized(mac: str | None) -> bool:
    try:
        return bool(int(str(mac).split(":")[0], 16) & 0x02)
    except (ValueError, IndexError):
        return False


@lru_cache(maxsize=4096)
def vendor(mac: str | None) -> str | None:
    if not mac or randomized(mac):
        return None
    try:
        import netaddr

        return str(netaddr.EUI(mac).oui.registration().org).strip() or None
    except Exception:  # noqa: BLE001  (unregistered prefix, or netaddr missing)
        return None
