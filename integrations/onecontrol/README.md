# OneControl test copy: awning guard, read-only

A patch for the Home Assistant integration [OneControl 1.0.62](https://github.com/phurth/ha-onecontrol/tree/v1.0.62) (MIT license). **It cannot move anything.** It keeps lights, tanks and sensors as they are, watches the motors, and checks whether this RV is the one the guard was written for. It is separate from RVCC: RVCC does not install it, call it or need it.

| File | What it is |
|---|---|
| `patches/0001-…` | The change to the integration |
| `patches/0002-…` | Its tests |
| `stock-1.0.62.sha256`, `patched-….sha256` | Checksums of every file, before and after |
| `build.sh` | Gets the published 1.0.62, checks it, applies the patches, makes the file for Argus |
| `argus.sh` | `check`, `install` and `rollback` on Argus |
| `checks/` | The comparison in a real Home Assistant, and the test of `argus.sh` |
| [VALIDATION.md](VALIDATION.md) | What is proven, what is not, and what remains before supervised control |

## What it does
- **Read-only.** `MOVEMENT_BUILD = False` in `motor_approval.py`. No motor command leaves, STOP included, because a copy that starts nothing has nothing to stop. **Use the factory controls to stop an awning.** The cover entities and `hold_cover` do not exist, whatever the options say. No option, service or RVCC setting changes this.
- **Watches.** Every state change and run of each motor, whoever moves it, with the longest time between two reports, and lost connections. A lost connection is never written down as a stop.
- **Checks.** Gateway type, protocol 6, table 4, Front Awning 04:07 (function 379), Rear Awning 04:06 (function 139), their hardware rows, the four slide-outs, and whether all of it is the same at every connection. Each is *pass*, *fail* or *not_known*. Missing data is never a pass.

The result is in the diagnostics download under `motor_validation` and `motor_guard`.

## What is already in it, but switched off
It needs a new, reviewed version to become active: `MOVEMENT_BUILD`, and an approval for each awning with every identity value.

- **Awnings only.** The addresses, functions, checksums and hardware row must all match, and are checked again before every repeated command. Only retracting, only one awning, only while held.
- **Never:** 04:03, 04:04, 04:05 and 04:1a by address, and every slide, leveler, jack, stabilizer and landing gear by the gateway's own function number, so that renaming changes nothing. Any other motor is refused because it is not one of the two. Switch and light commands to a motor address are refused too.
- **STOP** goes before everything, is repeated, and counts as confirmed only when the controller accepted it and reported *stopped* more than a second later. Until then nothing can start. The second comes from the recording of December 31, where a state report followed a command by 0.836 s.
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
```
All of it uses simulated gateways. Nothing connects to a radio or to Argus.
