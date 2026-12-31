"""Loads one copy of the integration in a real Home Assistant core, on a simulated gateway.

    python in_home_assistant.py <folder with custom_components> <off|hold> <out.json>

No Bluetooth and no network: the connection is replaced by a gateway that answers with
frames in the real format, for the addresses of the reviewed RV.  It writes down the
entities, their states, the services, every command that left, and the diagnostics.
"""

import asyncio
import json
import logging
import shutil
import sys
import tempfile
from pathlib import Path
from types import MappingProxyType

from homeassistant import loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

DOMAIN, T = "ha_onecontrol", 4
# address: (function, kind).  Awnings and slides as in the diagnostics of 2026-12-31;
# the function numbers of the slides and the two loads are invented.
DEVICES = {0x03: (100, 33), 0x04: (98, 33), 0x05: (97, 33), 0x06: (139, 33), 0x07: (379, 33),
           0x08: (49, 20), 0x09: (5, 30), 0x1A: (99, 33)}
TABLE_CRC, META_CRC = 318124920, 2611620657
INSTANCE = {0x07: 1, 0x06: 2}  # the rows of the two awnings are as read on Argus
LIGHT, SWITCH, FRONT = 0x08, 0x09, 0x07


class Gateway:
    is_connected = True

    def __init__(self, c, decoder) -> None:
        self.c, self.decoder, self.sent = c, decoder, []

    def tell(self, *data: int) -> None:
        asyncio.get_running_loop().call_soon(self.c._process_frame, bytes(data))

    def rows(self, metadata: bool) -> list[int]:
        out: list[int] = []
        for device in range(0x20):
            function, kind = DEVICES.get(device, (0, 0))
            if metadata:
                out += [2, 17, function >> 8, function & 255, 0, *([0] * 14)] if device in DEVICES else [0, 0]
            else:
                out += [2, 10, kind, INSTANCE.get(device, device + 3), 0, 0xE8, 0, 0, 0, 0x36, 0x37, 0x46] if device in DEVICES else [0, 0]
        return out

    async def write_gatt_char(self, _uuid, data, response=False) -> None:
        raw = next(f for f in map(self.decoder.decode_byte, bytes(data)) if f is not None)
        self.sent.append(bytes(raw).hex())
        low, high, kind = raw[:3]
        if kind in (1, 2):
            self.tell(2, low, high, 1, T, 0, 0x20, *self.rows(kind == 2))
            crc = META_CRC if kind == 2 else TABLE_CRC
            self.tell(2, low, high, 0x81, *crc.to_bytes(4, "big"), 0x20 if kind == 1 else len(DEVICES))

    async def disconnect(self) -> None:
        self.is_connected = False


async def main(tree: Path, mode: str, out: Path, scenario=None, gateway_type=Gateway) -> None:
    """With a scenario, that runs instead of the usual look around."""
    config = Path(tempfile.mkdtemp())
    shutil.copytree(tree / "custom_components", config / "custom_components")
    hass = HomeAssistant(str(config))
    try:
        loader.async_setup(hass)
        from homeassistant.config_entries import ConfigEntries

        hass.config_entries = ConfigEntries(hass, {})
        await async_load_base_functionality(hass)
        # Present in Home Assistant, and not needed without a radio and a browser.
        for name in ("bluetooth", "bluetooth_adapters", "frontend", "http"):
            hass.config.components.add(name)
        integration = await loader.async_get_integration(hass, DOMAIN)
        await integration.async_get_component()

        from custom_components.ha_onecontrol import coordinator as module, diagnostics
        from custom_components.ha_onecontrol.protocol.cobs import CobsByteDecoder

        async def connect(c) -> None:
            c._client = gateway_type(c, CobsByteDecoder())
            c._connected = c._authenticated = True
            c._process_frame(bytes([1, 6, 0, len(DEVICES), T]) + TABLE_CRC.to_bytes(4, "big") + META_CRC.to_bytes(4, "big"))
            await c._send_get_devices_request(T)
            await asyncio.sleep(0.05)
            await c._send_metadata_request(T)
            await asyncio.sleep(0.05)
            for device, (_function, kind) in DEVICES.items():
                if kind == 33:
                    c._process_frame(bytes([0x0D, T, device, 0xC0, 0xFF]))
            c._process_frame(bytes([0x08, T, LIGHT, 0, 0, 0, 0, 0, 0, 0, 0]))
            c._process_frame(bytes([0x06, T, SWITCH, 0, 0]))
            await c._send_get_devices_request(T)

        module.OneControlCoordinator.async_connect = connect
        options = {"enable_hold_cover_control": True, "enable_timed_cover_control": True} if mode == "hold" else {}
        entry = ConfigEntry(
            version=4, minor_version=1, domain=DOMAIN, title="Gateway", source="user",
            unique_id="aa:bb:cc:dd:ee:01", options=options, discovery_keys=MappingProxyType({}),
            subentries_data=None,
            data={"address": "AA:BB:CC:DD:EE:01", "gateway_pin": "000000", "gateway_family": "legacy"},
        )
        await hass.config_entries.async_add(entry)
        await asyncio.sleep(1.5)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED, (entry.state, entry.reason)
        c = hass.data[DOMAIN][entry.entry_id]
        gateway = c._client
        if scenario is not None:
            await scenario(hass, entry)
            return

        # The factory app extends the front awning; the integration only watches.
        c._process_frame(bytes([0x0E, T, FRONT, 0xC2, 0xFF, 5, 0x20, 0, 0]))
        await asyncio.sleep(0.2)
        opening = {s.entity_id: s.state for s in hass.states.async_all() if "front_awning" in s.entity_id}
        c._process_frame(bytes([0x0E, T, FRONT, 0xC0, 0xFF, 0, 0, 0, 0]))
        await hass.async_block_till_done()
        loads = {s.entity_id: s.attributes["recent_runs"] for s in hass.states.async_all() if "recent_runs" in s.attributes}

        # A harmless load, to show that ordinary control still leaves the integration.
        switches = [s.entity_id for s in hass.states.async_all("switch")]
        for name in switches:
            await hass.services.async_call("switch", "turn_on", {"entity_id": name}, blocking=True)

        async def attempt(service: str, data: dict) -> str:
            try:
                await hass.services.async_call(*service.split("."), data, blocking=True)
            except Exception as exc:  # noqa: BLE001
                return type(exc).__name__
            return "accepted"

        covers = [s.entity_id for s in hass.states.async_all("cover")]
        attempts = {}
        if "rvcc" in str(integration.version):  # never press the stock copy, not even simulated
            for service in ("cover.open_cover", "cover.close_cover", "cover.stop_cover", f"{DOMAIN}.hold_cover"):
                attempts[service] = await attempt(service, {"entity_id": "all"})
        report = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
        registry = er.async_get(hass)
        result = {
            "home_assistant": HA_VERSION,
            "integration": str(integration.version),
            "entities": sorted(f"{e.entity_id} {e.unique_id}" for e in registry.entities.values()),
            "covers": covers,
            "services": sorted(hass.services.async_services().get(DOMAIN, {})),
            "opening": opening,
            "loads": loads,
            "switches": switches,
            "motor_commands": [r for r in gateway.sent if r[4:6] == "41"],
            "switch_commands": [r for r in gateway.sent if r[4:6] == "40"],
            "attempts": attempts,
            "motor_guard": report.get("motor_guard"),
            "motor_validation": report.get("motor_validation"),
        }
        assert await hass.config_entries.async_unload(entry.entry_id)
        result["motor_commands"] = [r for r in gateway.sent if r[4:6] == "41"]
        out.write_text(json.dumps(result, indent=1, default=str))
    finally:
        await hass.async_stop(force=True)
        shutil.rmtree(config, ignore_errors=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.ERROR)
    asyncio.run(main(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])))
