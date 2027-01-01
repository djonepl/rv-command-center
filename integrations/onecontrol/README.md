# OneControl test copy: awning guard, read-only

A patch for the Home Assistant integration [OneControl 1.0.62](https://github.com/phurth/ha-onecontrol/tree/v1.0.62) (MIT license). **It cannot move anything.** It keeps lights, tanks and sensors as they are, watches the motors, and checks whether this RV is the one the guard was written for. It is separate from RVCC: RVCC does not install it, call it or need it.

| File | What it is |
|---|---|
| `patches/0001-…` | The change to the integration |
| `patches/0002-…` | Its tests |
| `patches/0003-…` | Revision rvcc5: STOP confirmation, with tests |
| `patches/0004-…` | Revision rvcc6: baseline of this RV, STOP at its reporting rate, with tests |
| `patches/0005-…` | Revision rvcc7: fixed deadline for an unacknowledged STOP, with tests |
| `patches/0006-…` | Revision rvcc8: the factory switch measurements, with tests |
| `patches/0007-…` | Revision rvcc9: how the gateway answers movement commands, with tests |
| `patches/0008-…` | Tests only, after the independent review of rvcc9. The installed files stay the same |
| `patches/0009-…` | Tests only, the first full runs |
| `patches/0010-…` | Revision rvcc10: motor reports as received, voltage and rest time, with tests |
| `patches/0011-…` | Revision rvcc11: gateway silences one by one, runs on the awning sensors, with tests |
| `stock-1.0.62.sha256`, `patched-….sha256`, `earlier-….sha256` | Checksums of every file: published, this revision, earlier ones |
| `build.sh` | Gets the published 1.0.62, checks it, applies the patches, makes the file for Argus |
| `argus.sh` | `check`, `install` and `rollback` on Argus |
| `checks/` | The comparison in a real Home Assistant, and the test of `argus.sh` |
| [BASELINE.md](BASELINE.md) | The identities of this RV, as recorded on Argus |
| [CONTROLLER.md](CONTROLLER.md) | The X270D: its outputs, documented protections, and the lamp test at the board |
| [VALIDATION.md](VALIDATION.md) | What is proven, what is not, and what remains before supervised control |

## Revisions
| | |
|---|---|
| **rvcc4** | Patches 1 and 2 |
| **rvcc5** | Adds patch 3, after an independent review. Also read-only |
| **rvcc6** | Adds patch 4, after the first check on Argus. Also read-only |
| **rvcc7** | Adds patch 5, after the independent review of rvcc6. Also read-only |
| **rvcc8** | Adds patch 6, after the factory switch check (A6). Also read-only |
| **rvcc9** | Adds patch 7, after the independent decoding of the Bluetooth recording (A11). Also read-only. It measures one thing more, see below |
| **rvcc10** | Adds patches 8 to 10. Also read-only. It records more, and decides nothing by it. |
| **rvcc11** | Adds patch 11, after A15. Also read-only. **Installed on Argus** |
| **rvcc12** | Adds patch 12, after the file of January 1, 2027. Also read-only. **The one to install next** |

rvcc5 corrects how a STOP is confirmed. rvcc4 could take a *stopped* report from **before** the acknowledgment as confirmation. rvcc4 sends no motor command, so the fault has no effect there. rvcc5 also records how often a motor at rest reports, and its `argus.sh` installs only when exactly one valid, enabled OneControl configuration says that all cover options are off. The script of rvcc4 also says *off* when it finds no configuration, so look at the options yourself there.

rvcc6 corrects how long a STOP waits. A motor at rest reports only about every 4.2 seconds, and rvcc5 gave up after 3, so it would have called working STOPs unconfirmed. It waits up to 10 seconds once the controller has acknowledged, repeats STOP only once a second meanwhile, and still reports an error after 3 seconds without an acknowledgment. It also compares the RV with the recorded baseline.

rvcc7 corrects when an unacknowledged STOP is reported. rvcc6 counted its tries, so slow Bluetooth writes delayed the error: 3.00 s with instant writes, 5.40 s with 200 ms and 8.88 s with 490 ms.
- **The error now comes 3 seconds after the request**, by a monotonic clock, with slow writes, stuck writes, writes that ignore being cancelled, and any number of tries. A stuck write does not hold up the next STOP either.
- **STOP goes on in the background** after the error, without an end: up to four times a second for 15 seconds, then every 5 seconds. After a lost connection it goes out first and starts quickly again. rvcc6 gave up after five rounds, and did not go on at all after a STOP for an awning that this copy had not moved.
- **Nothing can start until that STOP is confirmed**, for either awning, also after a reconnection. A restart of Home Assistant forgets it.
- A movement command stuck in Bluetooth may still arrive, so no STOP counts as confirmed until that write has ended.
- After an acknowledgment it waits up to 13 seconds for the *stopped* report. The longest silence at rest is now 4.931 s, and two of those no longer fitted into 10 seconds.

The price: while a STOP stays unconfirmed, the one every 5 seconds could interrupt somebody who moves that awning with the factory panel. Whether it does is part of C6 in [VALIDATION.md](VALIDATION.md). The read-only copy sends no STOP, so this cannot happen now.

rvcc8 uses the measurements with the factory switches. A running motor was reported up to 3.604 seconds apart, and one at rest up to 5.179 seconds. That showed two gaps in the switched-off movement code, now closed:
- **A hold needs reports of the awning retracting.** Before, acknowledged commands were enough to go on for up to 60 seconds. Now it ends with STOP after 5 seconds without a *retracting* report, and at once when the awning reports *stopped*, as at the end of its travel.
- **Another motor starting ends the hold.** Before, that was checked only at the start.
- After an acknowledgment, a STOP waits up to 15 seconds for the *stopped* report: two silences of 7 seconds, and the 1 second before a report counts.

So the software can notice a wrong direction or a second motor as late as the next report, about 4 seconds. **Letting go stays the way to stop.**

rvcc9 corrects a wrong assumption about answers. rvcc8 expected an answer to every movement command within 1.5 seconds. The recording of the factory app shows none during a press: one came just after STOP, the other never. **rvcc8 would have ended every hold after about 1.5 seconds.** That is the safe side, but it would not have worked. Now:
- **One command id for a whole hold,** repeated every 0.5 seconds, as the app does. Before, every repetition had a new one, and nobody has seen how the gateway treats that.
- **The 1.5 seconds stay, for other signs.** The awning has to be reported as *retracting* within 1.5 seconds (0.49 and 0.64 s in the recording), and after that the gateway may never be silent for longer. Otherwise the hold ends with STOP.
- **An answer during a hold ends it,** *done* as well as *failed*. That was never seen, so it is taken as "this command no longer runs".
- The answer to a movement never counts for a STOP, also when it comes after it. That was so before, and is now tested with the recorded times.
- STOP and its confirmation do not change.

**One thing got weaker, and cannot be avoided:** nothing tells the guard any more whether its repeated commands arrive. It sees only what the gateway reports about the motor.

The read-only part now measures the longest time without any message from the gateway, at rest and while a motor runs (`observed › longest_silence`). The 1.5 seconds depend on it. In the recording of the factory app it was 0.390 seconds at most.

rvcc10 records what the integration threw away, for every run of every motor: each report as it came, the RV's voltage and temperature when the gateway sends them, and how long that motor had rested. It reads a current and a fault code from the reports the way another project does, and calls them `unverified`. [CONTROLLER.md](CONTROLLER.md#current-voltage-and-end-of-travel-in-the-existing-reports) says why that is likely, and what it cannot show. The guard does not look at any of it. Lights, tanks and entities are the same as before. It also has the independent review's and the full runs' tests.

rvcc11 follows A15. No limit and no movement code changes.
- **Every longer silence of the gateway is kept,** with time, motor, direction and how late Home Assistant itself was (`observed › silences`). Why: [VALIDATION.md](VALIDATION.md#the-silence-of-2366-seconds).
- **The two awning sensors carry their last five finished runs** in the attribute `recent_runs`: load, voltage, time and direction. RVCC reads it for its *Motor load* page. No slide-out has it, no entity is added, and Home Assistant does not write it to its database.
- The figures of A15 are tests now, also the two short stops: a hold would end at the first *stopped* report and not go on.

rvcc12 follows the file of January 1, 2027, where every message came three times after two reconnections. No limit and no movement code changes, and nothing is removed from what Home Assistant itself receives.
- **Each motor report and voltage is recorded once.** The copies had filled the recorder and cut off the end of a run.
- **The copies are counted** for each subscription to the gateway's messages (`observed › subscriptions`), and whether they came through an old one. That tells whether this side never closed the old one, or whether the gateway or the system's Bluetooth service repeats them.

**Why the limit for motor reports stays at 5 seconds.** When the gateway goes on talking but no longer about the motor, a hold ends 5 seconds after the last *retracting* report: at 5.65 seconds in the independent simulation, now a test. The full runs (A14) brought the longest gap to **4.781 seconds**, so only 0.219 seconds are left. The limit was not raised:
- **A report that is late costs little.** The hold ends with STOP and the awning stays partly out until STOP is confirmed and somebody presses again. The tests show it: a gap of 4.781 or 4.9 seconds passes, one of 5.179 seconds, the longest at rest, ends the hold.
- **A longer limit costs more.** At full speed an awning retracts about 3% of its travel each second. With 5 seconds that is already 15% without knowing what the motor does.
- **It will probably happen now and then.** The gaps grew with the length of the runs, and those of a running motor come close to those at rest. 20 runs without a longer one are still too few to say how often.
- **It is a backup.** Letting go ends the hold at once, whatever the reports say.

If early stops turn out to be a nuisance, the limit is a decision of its own, after the test with the lamp. Until it is known whether the controller stops by itself, there is no reason to make it longer.

Every diagnostic build keeps movement off, and `build.sh` refuses to build anything else.

## What it does
- **Read-only.** `MOVEMENT_BUILD = False` in `motor_approval.py`. No motor command leaves, STOP included, because a copy that starts nothing has nothing to stop. **Use the factory controls to stop an awning.** The cover entities and `hold_cover` do not exist, whatever the options say. No option, service or RVCC setting changes this.
- **Watches.** Every state change and run of each motor, whoever moves it, with the longest time between two reports, and lost connections. A lost connection is never written down as a stop.
- **Checks.** Gateway type, protocol 6, table 4, Front Awning 04:07 (function 379), Rear Awning 04:06 (function 139), their hardware rows, the four slide-outs, and whether all of it is the same at every connection. Each is *pass*, *fail* or *not_known*. Missing data is never a pass.

The result is in the diagnostics download under `motor_validation` and `motor_guard`.

## What is already in it, but switched off
It needs a new, reviewed version to become active: `MOVEMENT_BUILD`, and an approval for each awning with every identity value.

- **Awnings only.** The addresses, functions, checksums and hardware row must all match, and are checked again before every repeated command. Only retracting, only one awning, only while held.
- **Never:** 04:03, 04:04, 04:05 and 04:1a by address, and every slide, leveler, jack, stabilizer and landing gear by the gateway's own function number, so that renaming changes nothing. Any other motor is refused because it is not one of the two. Switch and light commands to a motor address are refused too.
- **STOP** goes before everything and is repeated. It counts as confirmed only in this order: sent, acknowledged by the controller, then reported as *stopped* more than a second after the acknowledgment. Until then nothing can start. Each STOP request looks only at STOPs sent after it, also when several run at once. Moving again voids an older acknowledgment, and nothing from before an outage counts. The second comes from the recording of December 31, where a state report followed a command by 0.836 s. **An upper limit for that delay is not known.**
- **Lost connection:** the hold ends for good. After reconnecting, STOP goes out, never a movement. Presses made meanwhile are refused and not kept.

**None of this stops a motor when Home Assistant is dead or the link is gone.** Only the X270D could, and whether it does is not known.

## Compatibility
Only with 1.0.62 as published. `build.sh` and `argus.sh` compare every file and stop at any difference. Tested with Home Assistant 2026.12.3 and a simulated gateway: the same entities with the same ids as the published version, the same light and switch commands.

Version 1.0.63 is in beta (b4 on December 31, 2026). It is about pairing through Bluetooth proxies. This copy is not made for it.

**HACS** knows nothing of this copy. An update or *Redownload* there replaces it without a warning, and brings back the published version with its options. Skip OneControl updates in HACS while the copy is in use, and run `sh argus.sh check` after any change.

## Install on Argus
Home Assistant restarts, so Compass lights, tanks and awning states are missing for a few minutes. Leave the awnings alone meanwhile.

1. Make a full backup: **Settings › System › Backups**.
2. In **OneControl › Configure**, check that timed and hold-to-run cover control are both **off**. The script checks it too.
3. Copy `rvcc-onecontrol-install.tar.gz` to `/config` on Argus, for example with the Samba add-on.
4. In the SSH terminal:
   ```
   cd /config && tar -xzf rvcc-onecontrol-install.tar.gz && cd rvcc-onecontrol-install
   sh argus.sh check
   ```
   It has to say *the published 1.0.62, unchanged* and *Cover options: off*. If not, stop there and send the output.
5. ```
   sh argus.sh install
   ha core check && ha core restart
   ```
6. Check that the lights, tanks and both awning sensors are back, and that **Awnings** in RVCC says *Connected*. Then go on with part A of [VALIDATION.md](VALIDATION.md#a-read-only-on-argus).

**From rvcc5, or any from rvcc4 to rvcc11:** the same steps. Download the diagnostics first, because the restart clears what the old revision measured. `check` then says *an earlier test copy*, and the published version saved the first time stays the way back. Each revision comes with its own `argus.sh`, so unpack it over the old folder.

`install` saves the published version in `/config/rvcc-onecontrol/stock` first. It never restarts Home Assistant, changes an option or touches another integration.

## Go back
```
cd /config/rvcc-onecontrol-install
sh argus.sh rollback
ha core restart
```
If Home Assistant does not start, the same commands work from the SSH terminal. Without the saved copy: HACS › OneControl › Redownload › 1.0.62, or the backup from step 1. Nothing is stored in a new format, so there is nothing else to undo.

## Build and test
```
./build.sh                                      # makes build/rvcc-onecontrol-install.tar.gz
sh checks/test_argus.sh "$PWD/build"
(cd build/source && PYTHONPATH=. python ../../checks/run_tests.py)  # Python 3.13 with pytest, bleak, ha-ble-pinning, voluptuous, voluptuous-serialize
python checks/compare.py <published> <patched>  # Python 3.14 with Home Assistant 2026.12.3
python checks/simulated_movement.py <patched>   # the same, with movement on inside that process and simulated motors
```
All of it uses simulated gateways. Nothing connects to a radio or to Argus.
