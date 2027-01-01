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
- **Not shown:** that the motor ran until 18.587. An output that went off after, say, one second would have been off for the last 0.2 s. **The gateway may not report so short a stop:** with the factory switches, reports of a running motor came up to 4.781 s apart. So the missing *stopped* in this gap proves nothing until A9 is done.
- **Not shown:** that it ever goes off by itself. The gap fits a controller that expires after 1.3 seconds and one that never does.
- If 17.380 was the first command of that press, the late report could also be a late start, and then the gap says less.

So the "about one second" in the integration's source is neither confirmed nor ruled out for this gateway.

### Every message three times
Seen on January 1, 2027. The connection was lost twice at night, each time after about 4 s of silence, and came back by itself. In the morning every message arrived three times, mostly within 0.02 s, once 0.24 s apart. The number of reports over the whole night fits one more copy with each reconnection.

- **Where the copies come from is not known:** the gateway, the system's Bluetooth service, or an old subscription on this side. Nothing in the code of the integration or of its Bluetooth library shows the last one. rvcc12 tells it from the other two.
- **What it does today:** lights, tanks and states stay right. The recorder of rvcc11 filled up too early.
- **For a later movement build:** the order of the messages stayed right in all seven runs, and a copied *stopped* confirms nothing by itself. It has to be looked at again with the lamp (C), after a lost connection.
- A restart of Home Assistant probably ends it, because it closes the connection properly. Not tested.

### The silence of 2.366 seconds
A hold ends when the gateway has said nothing at all for **1.5 seconds** (`ANSWER_S`). That number came from the recording of the factory app, where the longest silence was 0.390 s. With Home Assistant connected and the factory switch, A15 found **2.366 s**.

- **Where it was:** the front awning, first retraction, 20.7 to 23.07 s into the run, 19:11:53 to 19:11:55 UTC. It is the only place in the ten runs with room for it.
- **The messages came late, they were not missing.** The gateway sends the voltage every 1.5 s. In this silence one reading came 1.9 s late and the next 0.6 s late, then several motor reports arrived within 0.6 s, two of them 0.01 s apart, and after that all was on time again. No voltage reading is missing. So the gateway very probably kept sending, and the delay was on the way: Bluetooth, or Home Assistant being busy. Which one, rvcc10 cannot tell. Four smaller delays of 0.5 to 0.7 s are in the other runs.
- **This does not make a longer limit safe.** While messages are late nobody knows what the motor does, and a STOP or a movement command could be late on the same way.
- **Reproduced in simulation,** for both awnings. With this silence during a hold, movement commands end 1.5 s after the last message, STOP goes out before the gateway is heard again, and nothing starts until that STOP is confirmed. The awning would stay partly out.
- **A STOP pressed at the start of the silence** is sent at once. Its answer comes only at the end, 0.6 s before the guard reports an error. In a silence of 3.2 s the error comes.
- **So the present limit is on the safe side, and stays.** What it costs is an early stop now and then. How often is not known.
- **rvcc11 keeps every silence** from 1 second while a motor runs, and from 3 seconds at rest: when, which motor, which direction, how far into the run, what ended it, and how late Home Assistant itself was. The last one tells a busy computer from a delay before it. A limit is only worth discussing after that, and best with the lamp and real commands (C2).

## Where each point stands
| Point | State | Evidence |
|---|---|---|
| Addresses and functions of both awnings | Known | Observed: diagnostics, calibration |
| Checksums and hardware rows of this RV | Known | Observed on Argus, [BASELINE.md](BASELINE.md) |
| They stay the same after restarts | Known | Observed on Argus after several restarts. And at three connections within one run of Home Assistant, A5 |
| Address and physical awning belong together | Known | Observed with the factory switches, A6 |
| Output on the board | Very probably 15A Rev 1 (front) and 2 (rear) | Strong inference: the board reports five motors numbered 1 to 5, awnings first, [CONTROLLER.md](CONTROLLER.md). B0 shows it |
| Slides, leveling and other motors are refused | Done | Simulated |
| No restart of a movement after reconnecting | Done | Simulated |
| STOP is confirmed only after its acknowledgment, also with several at once and after an outage | Done, rvcc5 to rvcc7 | Simulated, with 200 random timings and the measured reporting rate. On the real controller: C |
| An unacknowledged STOP is reported after 3 s, however slow Bluetooth is, goes on in the background, and blocks every start | Done in rvcc7 | Simulated: writes of 0 to 2 s, stuck writes, missed acknowledgments, lost connection. On the real controller: C6 |
| A hold ends without *retracting* reports, at a *stopped* report, and when another motor starts | Done in rvcc8 | Simulated, with 20 measured runs. The software sees these as late as the next report, up to 4.781 s so far |
| Services, a lost connection, reloading and shutting down Home Assistant all end with STOP, and nothing resumes | Done | Simulated motors in Home Assistant 2026.12.3 (`checks/simulated_movement.py`) |
| State reports are never more than 1 second late | **Open** | Longest seen: 0.836 s. *Stopped* came 0.38 and 0.43 s after STOP. The confirmation of STOP depends on it. C2 measures it |
| A motor at rest keeps reporting | Known | Observed: longest silence 5.179 s. So a STOP can take about 6 s to be **confirmed**, longer if a report is missed. The STOP itself is sent at once |
| STOP is answered | Yes, in both recorded movements | Observed in the factory app's recording, A11. From Home Assistant: C |
| Movement commands are answered | **Not while the motor runs** | Observed, A11. rvcc9 no longer depends on it |
| Factory app repeats and sends STOP on release | Known | Observed: Bluetooth recording |
| Protection against too much current | Probably | Documented for a related board, not for this one. It does not replace the two points below |
| **Output goes off when the sender disappears** | **Open, decisive** | Not documented by Lippert. B1, B2 |
| **Output goes off when the sender stays connected but silent** | **Open, decisive** | Not documented by Lippert. B3 |
| A wall switch or the panel stops a running awning | **Open** | B4 |
| Current of the awning motors | Very likely, not checked with a meter | Observed: about 5 A running, 15.6 to 17.2 A at the end of four retractions, [CONTROLLER.md](CONTROLLER.md#what-a15-showed) |
| The gateway is never silent for 1.5 s while a motor runs | **No** | Observed: 2.366 s. A hold would end early, [see above](#the-silence-of-2366-seconds) |
| End of travel and obstacles | Not detected by any software here | Somebody watches, and lets go |

## What is left, in this order
1. **On Argus, read-only:** install rvcc12 (A13), a few runs to find the silences and copies again, one to two days of running (A10), rollback and back (A12), short pauses with the switch (A9).
2. **Open in the Bluetooth recording:** the points under A11. They can wait for C, where they are measured with the lamp.
3. **The lamp test, B0 to B7. Decisive.** If the lamp stays on once, or longer than your limit, everything below falls away.
4. **Your approval for a build that can send commands,** used with the lamp only. That build does not exist. Then C1 to C6.
5. **RVCC's part, D1 and D2.** It does not exist either: today's hold button moves only a simulated awning.
6. **Your separate approval for the first supervised retraction,** D3.

Steps 1 to 3 need no movement command from Home Assistant. The current, the calibration and the slow first runs do not hold up any step, and none of them replaces step 3. Slide-outs and leveling are in no step.

## A. Read-only on Argus
Nothing here sends a motor command.

- [x] **A1** `sh argus.sh check` says *published 1.0.62, unchanged*, options off.
- [ ] **A2** Installed, lights and tanks work, RVCC says *Connected*.
- [x] **A3** Diagnostics downloaded: **Settings › Devices & services › OneControl › ⋮ › Download diagnostics**. `motor_validation › mode` is `read-only`.
- [x] **A4** Every entry under `checks` is `pass`, apart from *same identity at every connection*, which needs A5. Any `fail` ends this route until it is explained.
- [x] **A5** Done on January 1, 2027: two lost connections within one run of Home Assistant, the same identity at all three. Before that several restarts, all the same. `fingerprint` is `b3ecfb645c0f2086` after three restarts of Home Assistant and one power cycle of the gateway. Download the diagnostics before each restart, because it clears the log. The check *same identity at every connection* also starts again then, so it passes only after a second full connection **without** a restart, for example after the power cycle. Turning the X270D off and on for the lamp test can serve for that, if Home Assistant keeps running. Reloading OneControl in Home Assistant does not help, because it clears the log too.
- [x] **A6** Done on December 31, 2026, results in [BASELINE.md](BASELINE.md). With the **factory switch** and somebody watching, move each awning out and in for about ten seconds. Under `observed › runs`, the front one appears as 04:07 and the rear one as 04:06, in the right direction, and nothing else moved. `longest_gap_s` shows how often the gateway reports while a motor runs.
- [x] **A7** `motor_commands_sent` is 0 in every file. So far it is.
- [x] **A8** From rvcc5 on: `observed › reports_at_rest` lists both awnings, and `longest_gap_s` shows how long a motor at rest stays silent. A few seconds or less is needed. Found: 5.179 s (front) and 4.931 s (rear).
- [ ] **A9 Does the gateway report a short stop?** With the factory switch, run one awning, let go for about half a second, and go on in the same direction. 10 times, with pauses up to about one second, and film it. Then count the *stopped* entries under `observed › changes`. If every pause is there, the recorded 1.207 s gap without a *stopped* is good evidence that the motor ran through it. If some are missing, that gap says nothing. **So far 3 of 10.** The third, rear retracting on January 1, 2027, 0.27 s: Luke's finger slipped and he pressed again at once, and it was reported. The first two: both accidental releases of A15, 0.274 and 0.426 s, were reported. They count, but they do not replace the test. A missed stop would not have been noticed, because nobody counted the releases. All three were the rear awning retracting, and none was near one second. Three out of three also fits a gateway that misses many: only ten out of ten makes it likely that at least three in four are seen. Still needed: at least seven more, counted and filmed, on both awnings and in both directions, some close to one second.
- [ ] **A10 A day or two of running.** Leave the copy alone for 24 to 48 hours, then download the diagnostics **before** any restart. It shows the longest silence, lost connections, and whether the identity stays the same after each reconnection. **First part done:** 17 hours with rvcc11, two lost connections, longest silence at rest 4.616 s. Open: a full day, with rvcc12.
- [ ] **A11 The Bluetooth recording once more.** Partly done, see [below](#a11-how-the-gateway-answers).
- [ ] **A12 The way back.** Once on Argus: `rollback`, restart, `check` says *published 1.0.62, unchanged*, then install again.
- [ ] **A13 The last reviewed revision, read-only on Argus.** rvcc11 is installed, rvcc12 is the latest. What C uses has to have run there first, with the same results.
- [x] **A14 Reports during a full run.** Done on December 31, 2026, 16 full runs, results in [BASELINE.md](BASELINE.md). The longest gap was 4.781 s, 0.219 s below the limit. The limit stays, and [README.md](README.md) says what a later report does. With the factory switch and somebody watching, move each awning all the way out and in. `longest_gap_s` under `observed › runs` is compared with 5 seconds, the limit of the guard.
- [ ] **A15 What the motor reports carry.** Measured on December 31, 2026, [BASELINE.md](BASELINE.md#motor-load-short-stops-and-a-silent-gateway-a15). Zero at rest and clearly above while running, in every run. Near zero comes only some tenths of a second after *stopped*. Open: the clamp meter. With rvcc10 installed and somebody watching, use the factory switch: each awning fully out and in after a long rest, for example overnight, and again within a few minutes. Then download the diagnostics before any restart. `observed › runs` has every report under `as_received`, a current and fault code under `unverified`, the voltage under `supply`, and `rested_s`. **The current counts as confirmed only if** it is near zero at rest, clearly above while running, and near zero again at *stopped*, in every run. Better still, compare once with a clamp meter on the motor's wire. Do not hold the switch at the end of the travel to get a higher value.

The file has no PIN, but it holds the gateway's Bluetooth address. Send it only here.

### A11: how the gateway answers
Recording of the factory app from December 30, 2026, front awning, decoded independently on December 31. I have not seen the recording itself.

| | Extending | Retracting |
|---|---|---|
| Id of the movement command, the same in every repetition | `00 13` | `00 25` |
| First command to *opening* or *closing* | 0.493 s | 0.637 s |
| First command to STOP | 4.796 s | 5.967 s |
| Id of STOP | `00 14` | `00 26` |
| STOP to the answer for the **movement** | 0.049 s | **never** |
| STOP to the answer for STOP | 0.077 s | 0.100 s |
| STOP to *stopped* | 0.377 s | 0.430 s |

**What this supports**
- Neither movement was answered while it ran. So a missing answer means nothing, and a hold must not depend on it.
- The one answer came right after STOP, so it probably means *this command is over*. The integration's source calls that code, `81`, "success-complete", which fits. That is an assumption from source code and one single example.
- It is not sent a fixed time after the start: the longer press had none.
- STOP was answered both times, within 0.1 seconds. The guard can keep relying on that.
- *Stopped* came 0.30 and 0.33 seconds after the answer to STOP. The guard counts it only after 1 second, so it waits for the next report, up to about 5 seconds. That stays, because two examples do not give an upper limit.

**What stays unverified**
- [ ] Why the second movement has no answer: never sent, lost on the way, or lost in the decoding.
- [ ] How the gateway treats a new id during a run, and whether the repetition with the same id is what keeps the motor on. Repeating looks like a "still there" signal, but that is **no evidence** for a cutoff.
- [ ] Whether the answer to STOP means *received* or *carried out*. C2 shows it.
- [ ] The longest silence of the gateway while a motor runs: **0.390 s** extending, 0.330 s retracting, from the recording. With Home Assistant connected instead of the app it was **2.366 s**, above the limit of 1.5 s, [see above](#the-silence-of-2366-seconds).
- [ ] Whether repeated commands arrive at all. They are sent without a receipt, and no answer shows it.
- [ ] The rear awning, and commands sent by Home Assistant instead of the app. Neither is in the recording.
- [ ] The integration counts its ids in the other byte than the app (`13 00` instead of `00 13`). The gateway should only send them back. Not tried with a motor.

**The cutoff when commands or the connection are lost is a separate question. Nothing here answers it.** Only the lamp test does.

## B. Lamp in place of the motor
This answers the decisive question with the installed controller and the factory app, without Lippert and without any command from Home Assistant.

**Set-up at the X270D, by somebody qualified for the RV's 12 V system.** What this board needs and why is in [CONTROLLER.md](CONTROLLER.md#lamp-test-at-the-board).
1. Bring both awnings fully in and secure the one to be tested. No wind. Download the diagnostics.
2. Disconnect shore power, solar and the battery. **Measure Batt 1 and Batt 2 against GND: both 0 V.**
3. Photograph the terminals. Label the EXT and RET wires of that awning, take **both** off, and insulate each by itself.
4. Connect a 12 V filament lamp of 21 W between EXT and RET, with a 5 A fuse in its own line. Not to ground. Nothing else is touched, above all not the 30 A outputs: **three slide-outs are on them, and they are live once the power is on.**
5. Turn the power on again. The lamp has to stay off. Pulling its fuse ends any test at once.
6. Film the lamp and the phone together, with the phone's Bluetooth log on. Open only this awning in the app, never a slide. Keep the slides clear of people. Count from the **last command in that log** to the moment the lamp goes out. Hold for less than 20 seconds each time.

**Afterwards:** power off and measured again, both wires back on the same terminals, power on. Move the awning briefly with the factory switch, with somebody watching: it goes the right way, and the fingerprint is the same.

- [ ] **B0** Hold and release normally, 5 times in each direction. The lamp follows, and the diagnostics name the right awning. This shows that the set-up works, and which output on the board belongs to which awning.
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
- [ ] **C6** An awning whose STOP is not confirmed: does the background STOP every 5 seconds disturb the factory panel, and is the panel's own stop still immediate?

## D. Supervised, on the awning
Only with your explicit approval after C.

- [ ] **D1** A path from RVCC's hold button to this copy. **It does not exist today**, on purpose.
- [ ] **D2** The page says *STOP sent, waiting for confirmation* during the 6 seconds or so, and never *stopped* before that. RVCC refuses when the copy, its version or its checks are missing, for example after a HACS update.
- [ ] **D3** First run: retracting only, one awning, calm weather, somebody beside it with the disconnect in reach.

Not in this plan: extending, movement with nobody there, and anything started by Atlas. Each needs its own design and approval.
