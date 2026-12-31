# Before supervised control

State: December 31, 2026. Kinds of evidence are kept apart: **documented** by Lippert, **assumed** from source code, **simulated**, **observed** in normal use of this RV, and **verified** independently on hardware.

## The open question
**Does the X270D switch an awning off by itself when commands stop?** Everything else can be solved in software. This cannot.

### What the 1.207-second gap shows
| Time | |
|---|---|
| 20:27:17.380 | Extend command |
| 20:27:18.216 | Gateway reports *opening*, 0.836 s after the command |
| 20:27:18.587 | Next extend command, 1.207 s after the first |

- **Supported:** if that report was current, one command keeps the output on for at least 0.836 s.
- **Not shown:** that the motor ran until 18.587. An output that went off after, say, one second would have been off for the last 0.2 s. The gateway may not report so short a stop. A6 below measures how often it reports.
- **Not shown:** that it ever goes off by itself. The gap fits a controller that expires after 1.3 seconds and one that never does.
- If 17.380 was the first command of that press, the late report could also be a late start, and then the gap says less.

So the "about one second" in the integration's source is neither confirmed nor ruled out for this gateway.

## Where each point stands
| Point | State | Evidence |
|---|---|---|
| Addresses and functions of both awnings | Known | Observed: diagnostics, calibration |
| Checksums and hardware rows of this RV | Known | Observed on Argus, [BASELINE.md](BASELINE.md) |
| They stay the same after restarts | **Open**, being checked | A5 |
| Address and physical awning belong together | Partly | Observed for monitoring. A6 repeats it for this copy |
| Slides, leveling and other motors are refused | Done | Simulated |
| No restart of a movement after reconnecting | Done | Simulated |
| STOP is confirmed only after its acknowledgment, also with several at once and after an outage | Done in rvcc5 and rvcc6 | Simulated, with 200 random timings and the measured reporting rate. On the real controller: C |
| State reports are never more than 1 second late | **Open** | Longest seen: 0.836 s. The confirmation of STOP depends on it. C2 measures it |
| A motor at rest keeps reporting | Known | Observed: at least every 4.2 s in the first check. So a STOP can take about 5 s to be **confirmed**. The STOP itself is sent at once |
| The controller answers accepted commands | **Open** | C. The recording may already show it |
| Factory app repeats and sends STOP on release | Known | Observed: Bluetooth recording |
| **Output goes off when the sender disappears** | **Open, decisive** | B1, B2 |
| **Output goes off when the sender stays connected but silent** | **Open, decisive** | B3 |
| A wall switch or the panel stops a running awning | **Open** | B4 |
| End of travel and obstacles | Not detected by any software here | Somebody watches, and lets go |

## A. Read-only on Argus
Nothing here sends a motor command.

- [x] **A1** `sh argus.sh check` says *published 1.0.62, unchanged*, options off.
- [ ] **A2** Installed, lights and tanks work, RVCC says *Connected*.
- [x] **A3** Diagnostics downloaded: **Settings › Devices & services › OneControl › ⋮ › Download diagnostics**. `motor_validation › mode` is `read-only`.
- [x] **A4** Every entry under `checks` is `pass`, apart from *same identity at every connection*, which needs A5. Any `fail` ends this route until it is explained.
- [ ] **A5** `fingerprint` is `b3ecfb645c0f2086` after three restarts of Home Assistant and one power cycle of the gateway. Download the diagnostics before each restart, because it clears the log. The check *same identity at every connection* also starts again then, so it passes only after a second full connection **without** a restart, for example after the power cycle.
- [ ] **A6** With the **factory switch** and somebody watching, move each awning out and in for about ten seconds. Under `observed › runs`, the front one appears as 04:07 and the rear one as 04:06, in the right direction, and nothing else moved. `longest_gap_s` shows how often the gateway reports while a motor runs.
- [ ] **A7** `motor_commands_sent` is 0 in every file.
- [x] **A8** From rvcc5 on: `observed › reports_at_rest` lists both awnings, and `longest_gap_s` shows how long a motor at rest stays silent. A few seconds or less is needed. Found: 4.062 s and 4.178 s.

The file has no PIN, but it holds the gateway's Bluetooth address. Send it only here.

## B. Lamp in place of the motor
This answers the decisive question with the installed controller and the factory app, without Lippert and without any command from Home Assistant.

**Set-up, by somebody qualified for the RV's 12 V system.** Disconnect the motor of one awning, so that nothing can move, and connect a 12 V lamp to that output, fused. A lamp of 21 W or more is safer than an LED, in case the controller treats a very small load as a fault. Film the lamp and the phone together. Turn on the phone's Bluetooth log. Count from the **last command in that log** to the moment the lamp goes out.

- [ ] **B0** Hold and release normally, 5 times. The lamp follows. This shows that the set-up works.
- [ ] **B1 Phone disappears.** While holding, close the phone in a metal box or carry it out of range. 20 times.
- [ ] **B2 Phone dies.** While holding, force the phone off. 5 times. Turning Bluetooth off is not the same, because the phone then says goodbye properly.
- [ ] **B3 Connected but silent.** The app stops sending while the Bluetooth link stays up, as when Home Assistant hangs. 20 times. Freezing the app from a computer (`adb shell am freeze`) may do it. **I have not tried this**, and it counts only if the log shows the link up and no STOP. Otherwise it needs a special build that sends one command and nothing more, and your separate approval.
- [ ] **B4 Factory switch.** While the app holds, press the wall switch or panel once. Does the lamp go out at the first press?
- [ ] **B5 Reconnecting.** After B1, let the phone reconnect. The lamp stays off.
- [ ] **B6** Repeat B1 and B3 with OneControl disabled in Home Assistant, in case a second connected device changes the result.
- [ ] **B7** Repeat B0, B1 and B3 on the other awning's output.

**Pass:** the lamp goes out by itself in every single try, and the **longest** time is within the limit. I suggest 2 seconds, about 7% of a retraction. You decide the number before the test.

**Fail:** the lamp stays on once, or longer than the limit. Then this controller cannot support control over Bluetooth, and the patch stays read-only.

A pass does not cover a welded relay inside the X270D. A battery or fuse disconnect within reach stays part of every later step.

## C. This copy with the lamp
Only after A and B, in a new version, with your separate approval. The motor stays disconnected.

- [ ] **C1** Fill in the approvals from [BASELINE.md](BASELINE.md), review, turn on `MOVEMENT_BUILD`.
- [ ] **C2** Hold and release, 20 times. STOP is accepted and confirmed each time. Measure how late the state reports come, compared with the lamp.
- [ ] **C3** During a hold: stop Home Assistant hard, pull the Bluetooth adapter, cut Argus's power. The lamp goes out within the limit.
- [ ] **C4** Bring each back. STOP goes out, the lamp stays off.
- [ ] **C5** The other awning, a slide and extending are refused. The factory app moving something blocks a start.

## D. Supervised, on the awning
Only with your explicit approval after C.

- [ ] **D1** A path from RVCC's hold button to this copy. **It does not exist today**, on purpose.
- [ ] **D2** The page says *STOP sent, waiting for confirmation* during the 5 seconds or so, and never *stopped* before that. RVCC refuses when the copy, its version or its checks are missing, for example after a HACS update.
- [ ] **D3** First run: retracting only, one awning, calm weather, somebody beside it with the disconnect in reach.

Not in this plan: extending, movement with nobody there, and anything started by Atlas. Each needs its own design and approval.
