# Awnings

RVCC follows the front and the rear awning, estimates how far each is out, warns about wind and storms while one may be out, and asks for a look before travel. **It cannot move them.** Use the factory controls and watch the awning while it moves.

## Set-up
1. Update RVCC ([Deploying](#deploying)). The **Awnings** module is on, and reads `sensor.gd_compass_front_awning` and `sensor.gd_compass_rear_awning`. Nothing changes in Home Assistant or in the OneControl integration. Its controls stay disabled.
2. **Check the directions at the RV.** Open **Awnings**, extend the front awning a little with the factory switch, and see whether the page says *Extending now*. Repeat with the rear one. If it says *Retracting*, tick **Opening and closing are reported the wrong way round** for that awning under Modules › Awnings.
3. **Calibrate** each awning (below).
4. **Set the wind limits** to what the awning's manual says. The numbers RVCC starts with are only starting points. No wind speed is guaranteed to be safe.
5. Choose who gets the messages under **Settings › Notifications**, category **Awnings and wind protection**.
6. If an awning is not drawn in the right place, drag it under **Lighting › Place icons**. Width and reach are in the module's settings.

## Calibration
**Awnings › Calibrate**, for each awning on its own, on a calm day:
1. Look at it, and confirm that it is fully retracted.
2. Hold the factory switch until it is fully extended, then confirm. RVCC times the motor. Letting go and continuing is fine.
3. The same for the way back.
4. Repeat. Three alike cycles make a reliable time. They may come from different days.

Release the switch when the awning reaches its end: the motor status does not say that the end was reached, so extra time would count. **Enter times** takes times measured by hand, which stay in use until somebody replaces them.

### Measurements of all sessions
**Awnings › Compare measurements** shows every measurement, also from a calibration that was cancelled later. RVCC chooses like this:
- Runs in **one movement** count. Interrupted ones count only when there are no others, and then the calibration confidence stays low.
- With three or more runs, one that is more than 10% from the median, and far outside the usual scatter, is an **outlier**: flagged and left out. An interrupted run is compared with the uninterrupted ones in the same way. When only two runs disagree by more than 12%, both are flagged and both count, because nobody can tell which one is wrong.
- Three or more: the **median**. Two: the average. One: that one.

Tick or untick a measurement to decide yourself, and **Let RVCC decide** to go back. Leaving out never deletes. The time in use changes only when an adult presses **Use** there, or saves a new calibration. A travel time saved by 0.50.0 therefore keeps saying *One measurement* until then, although all measurements are there.

### When the motor gets slower or faster
RVCC compares **every** movement over the whole travel with the travel time in use, also outside a calibration. Both ends count as seen when somebody confirmed them. Without that, a movement counts when it began at an end by the estimate and ran at least the calibrated time.

- **One** run that differs by 5% or more makes the stated error of the estimate larger, for the next three runs in that direction.
- **Two** in a row that differ in the same way are called a change of speed. The Awnings page says so, and **Compare measurements › Motor speed** lists the runs. When it is slower, an estimated 0% is shown as *May not be fully retracted* and counts as *not certain* for wind warnings, until somebody looks.
- The travel time in use never changes by itself. A longer run can also mean that the switch was held after the awning had stopped. RVCC cannot tell why a motor is slower.

### The first run after a rest
On December 31, 2026 every first run took longer than the ones right after it, by 3 to 15%. Why is not known. So RVCC works out how long the motor had not run in that direction before each movement, also for measurements made before this version, and calls it a *first run* after 20 minutes. That limit is a starting value.

- **Compare measurements** shows the rest before each run, and how much longer first runs took.
- A first run that differs by more than 5% from at least two repeated ones is **kept apart**: it stays in the list, and does not count for the travel time or its confidence. Ticking it counts it anyway.
- **The travel time in use does not change by itself.** The page offers the new one with a button.
- The stated error is at least as large as that difference, because in daily use nearly every movement is a first one. Expect the estimate to be **ahead** of the awning then.
- First runs are compared with first runs, so that a normal morning is not reported as a slower motor.
- The rest is only known as far as RVCC saw the movements. Otherwise the run counts as a repeated one.

Battery voltage is probably a part of it: on January 1, 2027 the front awning took 9 to 11% longer after the night, at 13.1 instead of 13.9 V. RVCC does not use a separate travel time for first runs yet. That needs about three of them per direction, on different days.

### Motor load
**Awnings › Motor load** shows what the controller reported about the motor in each run: the load over time, the RV's voltage below it, and the run before in the same direction for comparison. It needs revision rvcc11 or later of the [OneControl test copy](../integrations/onecontrol/README.md) on Argus. RVCC takes the finished runs from the awning sensor and keeps them for good. The sensor carries the last five, so more than five runs of one awning while RVCC is off leave a gap. Runs from before rvcc11 are not there.

- **Usual load:** the mean over the time, without the first and the last second. Over the time, because reports come in bunches.
- **Load rose at the end:** the last report, at most a second before the stop, was at least 1.5 times the usual load. On December 31, 2026 it was 3.2 to 4.1 times in every full retraction. The 1.5 is a starting value.
- **Went on after:** the motor ran on in the same direction within 5 seconds, so the switch was let go in between. Those runs are counted apart.
- **Usual load lately** compares the latest three runs with those before, once there are three of each. Interrupted runs and what followed them are left out: the load falls from about 6 to 3 A on the way in, so a part cannot be compared with the whole. It sends no alert.

The values are very likely amps, but not checked with a meter. **A rise at the end never confirms that an awning is in.** An obstacle or wind can do the same, so no position, confidence, travel time or travel check changes because of it, and nothing stops or moves a motor.

**Replacing older measurements.** After a repair, or when the speed has changed, start a calibration and measure two cycles. When the uninterrupted runs of that calibration agree within 5% in each direction (after a rest measure three, because the slower first one is kept apart), **Use only this calibration** takes the place of all earlier measurements. **Combine with earlier ones** counts them together, as before. The earlier measurements and travel times stay in the lists, marked as replaced, and ticking one counts it again.

| | Shows |
|---|---|
| **Calibration confidence** | How far to trust the travel time. High: three or more uninterrupted runs within 5%. Medium: two or more within 12%. Low: one run, only interrupted ones, or runs that differ too much. |
| **Consistency** | How much the runs that count vary. |
| **Position confidence** | How sure the present position is. See below. Only a calibration whose runs differ too much lowers it. |

A travel time only turns running time into an estimated position. It does not show that an awning reached its end, and nothing stops a motor because of it.

## What the position means
The motors only report *Opening*, *Closing* or *Stopped*. There is no position sensor, so the position is the running time compared with the calibrated time. Extending and retracting have their own times.

| Confidence | Meaning |
|---|---|
| **Visually confirmed** | Somebody looked, and it has not moved since. |
| **Estimated** (≈) | Worked out from the running time since then, with how far off it may be. |
| **Uncertain** | A movement may have been missed, the calibration varies, or it moved many times since somebody looked. |
| **Unknown** | Nobody has confirmed it yet, or contact was lost while it moved. |

**How far off an estimate may be.** Every push adds 0.2 seconds of travel for starting and stopping, and every distance adds 3% of itself (5% with fewer than three measurements or times entered by hand, more when the measurements vary more). These are rules of thumb. A look ends it: 0 when fully retracted or extended, 5 points for a position judged by eye. When recent full runs differed from the calibration, that difference is used instead of the 3 or 5%. Above 25 points the position becomes *uncertain*. When fully retracted is within the range, the page says that it may be in and that only a look can tell. The estimate stays what it is, and warnings and travel go on counting the awning as out.

- **Still retracting:** when the estimate has reached 0% and the motor still runs, RVCC shows no number any more, says *Still retracting* and draws the awning as not in yet. The calibrated time never ends a movement.
- *Stopped* never means retracted. An estimate of 0% is shown as **Probably retracted**, never as confirmed.
- Every change Home Assistant sends is used at once, also pushes shorter than a second, from whichever switch, with no browser open.
- After a restart of RVCC, or a gap in the connection, the missed movements are read from Home Assistant's history. If the history cannot tell, the position becomes uncertain.
- A code the integration does not know counts as *not known*, not as stopped.

### How good the estimate is
**Awnings › Compare measurements** compares the estimate with what people saw, each time somebody confirmed the position, also from before 0.55.0. It uses the travel times in use today, and shows what was said at that time when that differs. Extending, retracting and both ways have their own figures. Not counted: runs that are part of a calibration, and runs that went on to the end of the travel, because the estimate cannot go past an end.

- When at least three looks show larger errors than stated, the stated error is widened, up to three times. It is never made smaller than the rule.
- **Uneven speed:** the fabric's roll changes its thickness, so an awning may move faster at one end. Extend from fully retracted in one push, stop on the way, and confirm what you see, at four or more places spread over the travel. The same from fully extended for the way back. RVCC says what it finds and does not use it for the position.
- The report never changes a position, a travel time or a confirmation.

## Wind and weather
RVCC uses its own weather for the RV's position: wind and gusts now, the forecast for the next hours, thunderstorms, heavy rain, quickly rising wind, and the National Weather Service's alerts (US).

- Messages come only while an awning may be out. When both are confirmed retracted and have not moved since, RVCC stays quiet. When a position is not certain, the message asks for a look.
- Forecasts are warnings at most. High wind **now** is urgent, severe wind **now** is critical and comes through quiet hours unless a person chose otherwise.
- One message for each situation, a new one when it gets worse, reminders at the pace in the settings, and one all-clear. **Seen** pauses reminders for four hours, except in severe wind.
- When the weather is missing or out of date, RVCC says that protection is degraded.
- The forecast describes the area. A gust at the campsite can be stronger and come without warning.

## Travel
The checklist shows both awnings. The stage **before** travel cannot be completed until somebody has confirmed both as fully retracted since the departure began, with no movement afterwards. An estimate never counts. Without contact to the motors a confirmation holds for 30 minutes.

RVCC finds the travel stage by its name or id: *Travel*, *Driving*, *On the road*, *En route* or *Transit*. **If your checklist has no such stage, the panel still shows the awnings, but nothing holds a stage back.** The rule can be turned off in the settings. An RV whose awnings Home Assistant never reported is not held back.

## Asking Atlas
"Are my awnings out?", "How far out is the rear awning?", "When did I last retract the awnings?", "Should I bring my awnings in?", "Is it a good idea to leave the awnings out overnight?", "Are we expecting strong winds?", "Are we ready to leave?" He says whether a position is confirmed or estimated, and when he has no weather. Asked to move an awning, he says that he can't.

## What RVCC refuses
Every command to Home Assistant goes through one place in the server (`homeassistant/motion_guard.py`). It refuses, whoever asks:
- every cover and valve command, and every service of the OneControl integration;
- every entity whose id or Home Assistant name points to a slide-out, leveling, hydraulics, landing gear, stabilizers, jacks or an awning motor (awning **lights** still work).

Alert rules and automations with such an entity cannot be saved. Atlas has no tool for them. The addresses under `/api/awnings/control` move simulated awnings only.

**The limit of this:** RVCC cannot see inside a Home Assistant script. A script with a harmless name that moves a slide-out would not be recognized. Do not write such scripts, and keep the integration's own controls disabled.

## Phase 2: supervised controls, practice only
**Awnings › Practice controls** (administrators) is the finished button, permissions, watch and log, connected to **simulated** awnings. Practice does not touch the real awnings' position, history, warnings or Atlas.

**Real motors are off, and not only by a setting:** the only motors in the code are simulated, the control files import nothing of Home Assistant (a test checks it), the motion guard still refuses every awning motor, and `CONTROLS_ENABLED` and the three conditions below are constants. A request for a real awning is refused and logged.

How a press works:
1. An administrator ticks *I can see the awning, and nobody is near it*. It holds for two minutes, for that awning and person.
2. Holding the button retracts. The app reports "still held" about three times a second. Extending is not offered.
3. Letting go stops, and so do leaving the page, another window in front, or a locked phone.
4. **The server stops by itself** when it hears nothing for 1.2 seconds, when contact to the motor is lost, when the motor does not react within 3 seconds or runs the wrong way, or after 60 seconds.
5. **STOP** works for everybody who is signed in, without ticking anything, and goes to both awnings. While the motor does not report that it stopped, STOP is repeated and the page says to use the factory switch.
6. One awning at a time. A press that has ended never moves anything again, so a late or repeated command does nothing.

The 60 seconds are not a travel time. The motor has no limit switch and RVCC cannot tell when the awning is in, so the person has to let go. Calibrated times are not used here.

The **command log** (`awning_commands`) records every command, allowed or refused: who, what, how it ended, how long, and whether the stop was confirmed. It is never cleaned up.

### Before real motors
Each needs proof, and then the owner's separate approval and a new version:
1. **Isolation.** The OneControl integration can move the two awnings **without** slide-outs, leveling, landing gear, hydraulics and stabilizers. Version 1.0.62 cannot: its permission covers the whole gateway. A changed copy that can is in [integrations/onecontrol](../integrations/onecontrol/README.md). As it stands it only watches and checks, and sends no motor command. What remains is in its [checklist](../integrations/onecontrol/VALIDATION.md).
2. **Fail-safe.** The motor stops within a safe time when the phone, RVCC, Home Assistant, the network or the gateway fails during a movement. RVCC's watch is software and does not prove this: if RVCC itself stops, nobody sends the STOP. Faults are only tested with a **test lamp in place of the disconnected motor**, never on a moving awning.
3. **Owner's approval** of real operation.

What is known about this RV (diagnostics of December 31, 2026):

| | |
|---|---|
| Gateway | Legacy MyRvLink, protocol 6, device table 4 |
| Front awning / rear awning | 04:07 / 04:06 |
| Slide-outs, never to be moved | 04:05, 04:04, 04:1a, 04:03 |
| Position | Never reported |
| Normal operation of the factory app (Bluetooth recording, December 31, 2026) | Repeats the command about every 0.57 s, one gap was 1.207 s. Sends STOP on release, once twice. Direction and stopped are reported |
| RVCC's timing against the gateway's reports | Within 35 ms in three movements |
| Does a command expire by itself? | **Not known.** The recording shows normal operation only. During the 1.207 s gap the gateway reported *opening* 0.836 s after the last command. The "about one second" in the integration's source is about CAN gateways |
| Factory switches | Lippert's Compass Connect manual (CCD-0003913, page 11) says manual switches are locked out while somebody has the function open in the app, and that pressing any manual switch ends the lockout. Whether that first press also stops a running motor is **not known** |

Not offered: movement started by weather, by voice, by presence, by a single tap or with nobody there. Atlas has no tool for any of it. Voice requests and emergency retraction are a long-term goal and depend on the three points above. **Never, under any setting:** slide-outs, leveling, landing gear, hydraulics, stabilizers or unidentified motors.

## Deploying
1. Make a database backup ([DEPLOYMENT.md](DEPLOYMENT.md#backups)).
2. Run `rvcc-update` on Osiris. Migrations run by themselves and only add tables and columns. There are no new variables or containers.
3. Check that **Account** shows the new version, then open **Awnings**. Both should say *Connected*.

## Going back
**Just switch it off:** turn off **Awnings** under **Modules**. The page, messages and the travel check disappear, the history stays. The refusals above stay on.

**Return to 0.60.0.** The motor load history is lost, everything else stays:
1. Make a database backup.
2. Revert the 0.61.0 pull request on `main`, but do not update yet.
3. On the server: `docker exec rvcc-api-1 alembic downgrade 0042`. Do not restart the stack in between.
4. Run `rvcc-update`.

**Return to 0.59.0.** Revert the 0.60.0 pull request on `main` and run `rvcc-update`. There is nothing to do in the database.

**Return to 0.57.0 or 0.58.0.** Revert the 0.59.0 pull request on `main` and run `rvcc-update`. There is nothing to do in the database. Measurements that were replaced count again.

**Return to 0.51.0.** Revert the 0.52.0 pull request on `main` and run `rvcc-update`. There is nothing to do in the database.

**Return to 0.50.0.** The measurements and travel times stay, the choices are lost:
1. Make a database backup.
2. Revert the 0.52.0 and 0.51.0 pull requests on `main`, but do not update yet.
3. On the server: `docker exec rvcc-api-1 alembic downgrade 0039`. Do not restart the stack in between.
4. Run `rvcc-update`.

**Return to 0.49.0.** This deletes the calibration and history of the awnings:
1. Make a database backup.
2. Revert the 0.52.0, 0.51.0 and 0.50.0 pull requests on `main`, but do not update yet.
3. On the server: `docker exec rvcc-api-1 alembic downgrade 0038`. Do not restart the stack in between.
4. Run `rvcc-update`.
