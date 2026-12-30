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

Tick or untick a measurement to decide yourself, and **Let RVCC decide** to go back. Leaving out never deletes. After a repair or a new fabric, leave out the older sessions. The time in use changes only when an adult presses **Use** there, or saves a new calibration.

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
| **Estimated** (≈) | Worked out from the running time since then. |
| **Uncertain** | A movement may have been missed, the calibration varies, or it moved many times since somebody looked. |
| **Unknown** | Nobody has confirmed it yet, or contact was lost while it moved. |

- *Stopped* never means retracted. An estimate of 0% is shown as **Probably retracted**, never as confirmed.
- Every change Home Assistant sends is used at once, also pushes shorter than a second, from whichever switch, with no browser open.
- After a restart of RVCC, or a gap in the connection, the missed movements are read from Home Assistant's history. If the history cannot tell, the position becomes uncertain.
- A code the integration does not know counts as *not known*, not as stopped.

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

Alert rules and automations with such an entity cannot be saved. Atlas has no tool for them. There is no address in the API that moves an awning.

**The limit of this:** RVCC cannot see inside a Home Assistant script. A script with a harmless name that moves a slide-out would not be recognized. Do not write such scripts, and keep the integration's own controls disabled.

## Phase 2: control, not built
It needs the owner's separate approval. `CONTROLS_ENABLED` is a constant in the code, not a setting, and the command log (`awning_commands`) is empty. Before anything is built, these must be shown at the RV:
1. The estimates of Phase 1 are accurate.
2. The integration can allow the two awnings **without** the slide-outs, leveling, landing gear and stabilizers. Today its permission covers the whole gateway.
3. A lost connection or a failed controller cannot leave a motor running beyond a safe time. A timer in software is no proof of that.

Then: hold to move with commands that expire by themselves in the server and in Home Assistant, a stop that always goes first, stop when the button, the page or the connection is lost, a limit on the running time, one awning and one direction at a time, and an entry for every command. Retracting comes first. Never: movement started by weather, by voice, by a single tap or with nobody there, and never slide-outs or leveling.

## Deploying
1. Make a database backup ([DEPLOYMENT.md](DEPLOYMENT.md#backups)).
2. Run `rvcc-update` on Osiris. Migrations run by themselves and only add tables and columns. There are no new variables or containers.
3. Check that **Account** shows 0.51.0, then open **Awnings**. Both should say *Connected*.

## Going back
**Just switch it off:** turn off **Awnings** under **Modules**. The page, messages and the travel check disappear, the history stays. The refusals above stay on.

**Return to 0.50.0.** The measurements and travel times stay, the choices are lost:
1. Make a database backup.
2. Revert the 0.51.0 pull request on `main`, but do not update yet.
3. On the server: `docker exec rvcc-api-1 alembic downgrade 0039`. Do not restart the stack in between.
4. Run `rvcc-update`.

**Return to 0.49.0.** This deletes the calibration and history of the awnings:
1. Make a database backup.
2. Revert the 0.51.0 and 0.50.0 pull requests on `main`, but do not update yet.
3. On the server: `docker exec rvcc-api-1 alembic downgrade 0038`. Do not restart the stack in between.
4. Run `rvcc-update`.
