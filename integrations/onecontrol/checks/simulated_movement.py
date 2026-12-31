"""The movement code that every build keeps switched off, run in a real Home Assistant core.

    python simulated_movement.py <patched source>

It is switched on only inside this process, for a simulated gateway with simulated motors.
There is no Bluetooth and no network, and the source and the file for Argus stay as they
are.  It shows that Home Assistant's own services, reloads and shutdown reach the guard.
It says nothing about the real controller.
"""

import asyncio
import logging
import sys
import tempfile
from pathlib import Path

import in_home_assistant as ha

T, FRONT, REAR, SLIDE = ha.T, 0x07, 0x06, 0x05
STOP, EXTEND, RETRACT = 0x80, 0x82, 0x83
links: list["Motors"] = []  # one for each connection, in order
done: list[str] = []


class Motors(ha.Gateway):
    """Runs until STOP and reports every motor once a second. Answers a movement only at STOP."""

    def __init__(self, c, decoder) -> None:
        super().__init__(c, decoder)
        links.append(self)
        self.motor: list[tuple[int, int]] = []
        self.state = {d: 0xC0 for d, (_f, kind) in ha.DEVICES.items() if kind == 33}
        self.open = True
        self.moving: bytes | None = None
        self.reporting = asyncio.ensure_future(self.report())

    async def report(self) -> None:
        while self.open:
            await asyncio.sleep(1.0)
            for device, state in self.state.items():
                self.tell(0x0D, T, device, state, 0xFF)

    async def write_gatt_char(self, uuid, data, response=False) -> None:
        assert self.open, "a command after the link was closed"
        await super().write_gatt_char(uuid, data, response)
        raw = bytes.fromhex(self.sent[-1])
        if raw[2] == 0x41:
            device, code = raw[4], raw[5]
            self.motor.append((device, code))
            self.state[device] = 0xC0 if code == STOP else code | 0x40
            if code != STOP:
                self.moving = raw[:2]
            else:
                for one in (self.moving, raw[:2]):
                    if one:
                        self.tell(2, *one, 0x81)
                self.moving = None
            self.tell(0x0D, T, device, self.state[device], 0xFF)

    async def disconnect(self) -> None:
        await super().disconnect()
        self.open = False


async def scenario(hass, entry) -> None:
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import entity_registry as er
    from custom_components.ha_onecontrol import motor_approval, motor_validation

    def coordinator():
        return hass.data[ha.DOMAIN][entry.entry_id]

    motor_approval.APPROVED = tuple(
        motor_approval.ApprovedAwning(
            entry_id=entry.entry_id, gateway=coordinator().address.lower(),
            **motor_validation.identity(coordinator(), role),
        )
        for role in ("front", "rear")
    )
    by_function = {function: device for device, (function, _kind) in ha.DEVICES.items()}
    covers = {
        by_function[int(e.unique_id.split("_fn")[1][:4], 16)]: e.entity_id
        for e in er.async_get(hass).entities.values() if e.domain == "cover"
    }
    assert {FRONT, REAR, SLIDE} <= set(covers), covers

    async def hold(device: int, direction: str = "close") -> None:
        await hass.services.async_call(
            ha.DOMAIN, "hold_cover",
            {"entity_id": covers[device], "direction": direction, "window": 1.0}, blocking=True,
        )

    async def held(device: int, seconds: float) -> None:
        for _ in range(int(seconds / 0.3)):
            await hold(device)
            await asyncio.sleep(0.3)

    async def refused(service: str, data: dict) -> None:
        before = list(links[-1].motor)
        try:
            await hass.services.async_call(*service.split("."), data, blocking=True)
        except HomeAssistantError:
            assert links[-1].motor == before
            return
        raise AssertionError(f"{service} was accepted: {data}")

    async def settled() -> None:
        for _ in range(100):
            guard = coordinator().motor_guard
            if not guard._debts and guard._run is None and not guard._stopping:
                await asyncio.sleep(1.1)  # the guard's own pause after a STOP
                return
            await asyncio.sleep(0.1)
        raise AssertionError("STOP was never confirmed")

    def ended_with_stop(gateway: Motors, device: int) -> None:
        assert (device, RETRACT) in gateway.motor and gateway.motor[-1] == (device, STOP), gateway.motor
        assert set(gateway.state.values()) == {0xC0}

    await asyncio.sleep(1.1)

    for device, name in covers.items():
        for service in ("cover.open_cover", "cover.close_cover"):
            await refused(service, {"entity_id": name})
        await refused(f"{ha.DOMAIN}.hold_cover", {"entity_id": name, "direction": "open"})
        if device not in (FRONT, REAR):
            await refused(f"{ha.DOMAIN}.hold_cover", {"entity_id": name, "direction": "close"})
    assert links[-1].motor == []
    done.append("open, close and extend are refused for every motor, holding for every slide")

    await held(FRONT, 2.0)
    await refused(f"{ha.DOMAIN}.hold_cover", {"entity_id": covers[REAR], "direction": "close"})
    await hass.services.async_call("cover", "stop_cover", {"entity_id": covers[FRONT]}, blocking=True)
    ended_with_stop(links[-1], FRONT)
    await settled()
    done.append("hold and STOP through the services, one awning at a time")

    await held(REAR, 1.0)
    await asyncio.sleep(1.5)
    ended_with_stop(links[-1], REAR)
    await settled()
    done.append("a hold that is not renewed ends with STOP")

    await held(FRONT, 1.0)
    lost, c = links[-1], coordinator()
    lost.open = False
    c._on_disconnect(lost)
    for _ in range(300):
        if links[-1] is not lost and links[-1].motor:
            break
        await asyncio.sleep(0.1)
    assert links[-1] is not lost and set(links[-1].motor) == {(FRONT, STOP)}, links[-1].motor
    await settled()
    assert set(links[-1].motor) == {(FRONT, STOP)}
    seen = c.motor_guard.observer.fingerprints
    assert len(seen) == 1 and sum(seen.values()) == 2, seen
    done.append("after a lost connection only STOP goes out, and the identity is the same")

    await held(FRONT, 1.0)
    before = links[-1]
    assert await hass.config_entries.async_reload(entry.entry_id)
    ended_with_stop(before, FRONT)
    assert not before.open and links[-1] is not before
    await asyncio.sleep(2.0)
    assert links[-1].motor == []
    done.append("reloading the integration stops first and resumes nothing")

    await held(REAR, 1.0)
    await hass.async_stop(force=True)
    ended_with_stop(links[-1], REAR)
    assert not links[-1].open
    done.append("shutting Home Assistant down stops first, then closes the link")

    assert {d for one in links for d, _code in one.motor} == {FRONT, REAR}
    assert {code for one in links for _d, code in one.motor} == {STOP, RETRACT}


async def run(tree: Path) -> None:
    source = tree / "custom_components/ha_onecontrol/motor_approval.py"
    text = source.read_text()
    assert "\nMOVEMENT_BUILD = False\n" in text
    real = ha.async_load_base_functionality

    async def load(hass) -> None:
        await real(hass)
        from custom_components.ha_onecontrol import motor_approval

        motor_approval.MOVEMENT_BUILD = True  # in this process only

    ha.async_load_base_functionality = load
    await ha.main(tree, "hold", Path(tempfile.gettempdir()) / "unused.json", scenario, Motors)
    assert source.read_text() == text
    print(f"Home Assistant {ha.HA_VERSION}, simulated motors:")
    for one in done:
        print(f"  ok  {one}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.CRITICAL)
    asyncio.run(run(Path(sys.argv[1]).resolve()))
