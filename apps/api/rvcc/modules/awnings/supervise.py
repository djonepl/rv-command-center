"""Hold to move, watched by the server. Knows nothing of Home Assistant, the database or the web.

One press of the button is a Press with an id the app makes up. It lives only as long as the app keeps saying "still holding":
when that stops for LEASE seconds, for whatever reason, the server stops the motor. A press that has ended can never be used
again, so a command that arrives late or twice moves nothing. STOP needs no press and always goes first.

What the server cannot promise is that a motor stops when the server itself, the network or the gateway fails. That has to be
proven on the real equipment before a real motor is connected to this (control.py). No calibrated travel time is used here:
the end of the travel is seen by the person holding the button. LIMIT only ends a press that lasts absurdly long.
"""

import logging
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

log = logging.getLogger("rvcc.awnings.control")

LEASE = 1.2  # seconds without a sign of life from the finger on the button
LIMIT = 60.0  # seconds one press may last. Not a travel time
ANSWER = 3.0  # seconds for the motor to report that it runs, or that it stopped
RETRY = 0.5  # between two STOP commands while the motor does not report that it stopped
ARMED = 120.0  # seconds the "I am watching it" holds without a movement
QUIET = 1.0  # after a STOP nothing starts for this long

RETRACT = "retract"  # the only movement there is. Extending is not offered
CLOSING, OPENING, STOPPED, UNAVAILABLE = "closing", "opening", "stopped", "unavailable"

IDLE, STARTING, MOVING, STOPPING, FAULT = "idle", "starting", "moving", "stopping", "fault"


class Refused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class Motors(Protocol):
    """The narrow path to the two awnings. status() is what the motor reports, never what was asked of it."""

    async def retract(self, awning: str) -> None: ...
    async def stop(self, awning: str) -> None: ...
    async def status(self, awning: str) -> str: ...


@dataclass
class Press:
    id: str
    awning: str
    user: str
    started: float
    renewed: float
    seq: int = 0
    phase: str = STARTING
    end: str | None = None  # why it ended
    ended: float | None = None
    stop_sent: float = 0.0
    stop_seen: float | None = None  # when the motor reported that it stopped


@dataclass
class Armed:
    user: str
    awning: str
    until: float


Ended = Callable[[Press], Awaitable[None]]


@dataclass
class Supervisor:
    motors: Motors
    clock: Callable[[], float]
    on_change: Ended | None = None  # told when a press ended, and again when the stop is confirmed or not
    press: Press | None = None
    armed: Armed | None = None
    quiet_until: float = 0.0
    dead: deque = field(default_factory=lambda: deque(maxlen=500))

    @property
    def phase(self) -> str:
        return self.press.phase if self.press else IDLE

    @property
    def active(self) -> bool:
        return self.phase != IDLE

    def arm(self, awning: str, user: str) -> None:
        if self.active:
            raise Refused("busy", "An awning is moving or has not stopped yet.")
        self.armed = Armed(user, awning, self.clock() + ARMED)

    def is_armed(self, awning: str, user: str) -> bool:
        a = self.armed
        return a is not None and (a.awning, a.user) == (awning, user) and self.clock() < a.until

    def check(self, press_id: str, awning: str, user: str) -> None:
        """Everything that speaks against starting. Nothing is changed."""
        if press_id in self.dead:
            raise Refused("ended", "This press has already ended. Release the button and press it again.")
        if self.active:
            raise Refused("busy", "One awning at a time. The other press has not ended yet.")
        if self.clock() < self.quiet_until:
            raise Refused("just_stopped", "STOP was pressed a moment ago.")
        if not self.is_armed(awning, user):
            raise Refused("not_armed", "Confirm first that you can see the awning.")

    def claim(self, press_id: str, awning: str, user: str) -> Press:
        self.check(press_id, awning, user)
        now = self.clock()
        self.press = Press(press_id, awning, user, now, now)
        return self.press

    async def go(self, p: Press) -> None:
        """Start the motor of a claimed press, unless it ended while it was being written down."""
        if self.press is not p or p.phase != STARTING:
            raise Refused("ended", "This press has already ended.")
        state = await self.motors.status(p.awning)
        if p.phase != STARTING:
            raise Refused("ended", "This press has already ended.")
        if state != STOPPED:
            await self._end(p, "contact_lost" if state == UNAVAILABLE else "already_moving")
            raise Refused("not_ready", "The motor does not report that it is standing still.")
        try:
            await self.motors.retract(p.awning)
        except Exception:
            log.exception("retract failed")
            await self._end(p, "command_failed")
            raise Refused("command_failed", "The command could not be sent.") from None
        if p.phase == STOPPING:  # released while the command was on its way: the stop may have overtaken it
            await self._send_stop(p)

    def renew(self, press_id: str, user: str, seq: int) -> Press:
        p = self.press
        if p is None or p.id != press_id or p.user != user or p.phase not in (STARTING, MOVING):
            raise Refused("ended", "This press has already ended.")
        now = self.clock()
        if now - p.renewed > LEASE:  # too late, even if the watch has not come round yet
            raise Refused("ended", "This press has already ended.")
        if seq > p.seq:  # one that was overtaken proves nothing about now
            p.seq, p.renewed = seq, now
        return p

    async def release(self, press_id: str) -> None:
        """The finger left the button. Also when the press has not arrived yet: then it never starts."""
        p = self.press
        if p is not None and p.id == press_id:
            await self._end(p, "released")
        elif press_id not in self.dead:
            self.dead.append(press_id)

    async def stop(self, awnings: tuple[str, ...]) -> None:
        """STOP: whoever asks, whatever is going on. To every awning, because the caller may know more than this program."""
        now = self.clock()
        self.quiet_until, self.armed = now + QUIET, None
        p, done = self.press, None
        if p is not None and p.end is None:
            done = p.awning
            await self._end(p, "stop")
        for a in awnings:
            if a != done:
                try:
                    await self.motors.stop(a)
                except Exception:
                    log.exception("stop failed")

    async def _send_stop(self, p: Press) -> None:
        p.stop_sent = self.clock()
        try:
            await self.motors.stop(p.awning)
        except Exception:  # tried again by tick()
            log.exception("stop failed")

    async def _end(self, p: Press, why: str) -> None:
        if p.end is not None:
            return
        p.end, p.ended, p.phase = why, self.clock(), STOPPING
        self.dead.append(p.id)
        if self.armed:
            self.armed.until = p.ended + ARMED
        await self._send_stop(p)
        await self._tell(p)

    async def _tell(self, p: Press) -> None:
        if self.on_change is not None:
            try:
                await self.on_change(p)
            except Exception:  # a log that cannot be written must not keep a motor running
                log.exception("the end of a press could not be recorded")

    async def tick(self) -> None:
        """Called several times a second while there is a press."""
        p = self.press
        if p is None:
            return
        now = self.clock()
        if p.end is None and now - p.renewed > LEASE:
            await self._end(p, "expired")
        elif p.end is None and now - p.started > LIMIT:
            await self._end(p, "limit")
        try:
            state = await self.motors.status(p.awning)
        except Exception:
            state = UNAVAILABLE
        if p.end is None:
            if state == UNAVAILABLE:
                await self._end(p, "contact_lost")
            elif state == OPENING:
                await self._end(p, "wrong_direction")
            elif state == CLOSING:
                p.phase = MOVING
            elif p.phase == MOVING:
                await self._end(p, "motor_stopped")
            elif now - p.started > ANSWER:
                await self._end(p, "no_response")
            return
        now = self.clock()
        if state == STOPPED:
            # A start that was overtaken by its stop could still arrive, so the first moment does not count.
            if now - p.ended >= RETRY:
                p.stop_seen, self.press = now, None
                await self._tell(p)
            return
        if now - p.stop_sent >= RETRY:
            await self._send_stop(p)
        if p.phase == STOPPING and now - p.ended > ANSWER:
            p.phase, self.armed = FAULT, None
            await self._tell(p)


SCENARIOS = {
    "normal": "Everything works",
    "no_response": "The motor does not react",
    "contact_lost": "The connection is lost after 3 seconds",
    "stop_ignored": "The motor does not stop",
}


class SimulatedMotors:
    """Two awnings that exist only here. Like the real ones they have no limit switch: at the end the motor simply keeps running."""

    def __init__(self, clock: Callable[[], float], keys: tuple[str, ...], seconds: float = 30.0):
        self.clock, self.seconds, self.scenario = clock, seconds, "normal"
        self.out = dict.fromkeys(keys, 100.0)
        self.since: dict[str, float] = {}
        self.sent: list[tuple[str, str]] = []

    def position(self, awning: str) -> float:
        t = self.since.get(awning)
        return max(0.0, self.out[awning] - (0 if t is None else (self.clock() - t) / self.seconds * 100))

    def _halt(self, awning: str) -> None:
        self.out[awning] = self.position(awning)
        self.since.pop(awning, None)

    def reset(self, scenario: str) -> None:
        self.scenario, self.since = scenario, {}
        self.out = dict.fromkeys(self.out, 100.0)

    async def retract(self, awning: str) -> None:
        self.sent.append(("retract", awning))
        if self.scenario != "no_response":
            self.since.setdefault(awning, self.clock())

    async def stop(self, awning: str) -> None:
        self.sent.append(("stop", awning))
        if self.scenario != "stop_ignored":
            self._halt(awning)

    async def status(self, awning: str) -> str:
        t = self.since.get(awning)
        if self.scenario == "contact_lost" and t is not None and self.clock() - t > 3:
            return UNAVAILABLE
        return STOPPED if t is None else CLOSING
