# The controller: Lippert Unity X270D

State: December 31, 2026. Found by Luke in the RV: **part number 2023018428, hardware 30606**. The same two numbers are on the label of the X270D pictured in Lippert's manual [CCD-0008343](https://lci-support-doc.s3.amazonaws.com/manuals/electronics/onecontrol/manuals/ccd-0008343.pdf) (rev. 08.21.25, page 5), so what that page says is about this board.

**In short:** the front awning is very probably *15A Rev 1* and the rear one *15A Rev 2*. Three slide-outs are on the 30 A outputs of the same board. Current protection is documented for Lippert's Unity boards. **A cutoff when commands stop or the connection is lost is not documented anywhere I found.** The lamp test can be done at this board.

## Outputs on the label
| Label | Terminals |
|---|---|
| 15A Rev | 1 EXT, 1 RET, 2 EXT, 2 RET |
| 30A Rev | 1 EXT, 1 RET, 2 EXT, 2 RET, 3 EXT, 3 RET |
| Power | **Batt 1, Batt 2**, GND |
| Lockout | Brake light signal, "in-transit lockout of moving features" |

The manual does not say what each output drives. The RV's builder assigns that in the configuration.

## Which awning is on which output
| | Front awning | Rear awning | Kind of evidence |
|---|---|---|---|
| Address, function | 04:07, 379 | 04:06, 139 | Observed, diagnostics |
| Moves with its own factory switch | yes | yes | Observed, A6 |
| Address in Bluetooth commands | 04:07 | 04:06 | The command carries table, device and direction, **never an output number** |
| Device type in the hardware row | `21`: momentary reversing output, type 2 | the same | Assumed, from the row layout |
| Number in the hardware row | `01` | `02` | Observed |
| Product and controller | `00e8`, `000000363746` | the same | Observed. So one controller for both |
| **Output on the board** | **15A Rev 1** | **15A Rev 2** | **Strong inference**, see the next table |

The [row layout](https://github.com/abrauchli/rv-onecontrol/blob/HEAD/docs/MYRVLINK.md) (type, number, product, controller) is also described by a second project that studied Lippert's app.

### All motors in this RV
From the gateway's device list, the same in the diagnostics file and in Luke's message log of December 31, 2026:

| Address | Motor | Hardware row | Number | Controller | Output |
|---|---|---|---|---|---|
| 04:07 | Front awning | `020a210100e8000000363746` | 1 | X270D | 15A Rev 1 |
| 04:06 | Rear awning | `020a210200e8000000363746` | 2 | X270D | 15A Rev 2 |
| 04:05 | Slide 1 | `020a210300e8000000363746` | 3 | X270D | **30A Rev 1, never** |
| 04:04 | Slide 2 | `020a210400e8000000363746` | 4 | X270D | **30A Rev 2, never** |
| 04:03 | Slide 4 | `020a210500e8000000363746` | 5 | X270D | **30A Rev 3, never** |
| 04:1a | Slide 3 | `020a2100007800000031ad39` | 0 | Another one | Not on this board, **never** |

- **Why this fits:** one controller reports exactly five reversing outputs, numbered 1 to 5, and the board has exactly five, two of 15 A and three of 30 A. The awnings are 1 and 2, the slide-outs 3 to 5. On the related X1 board Lippert numbers the 15 A outputs 1 and 2 and the 30 A ones 3 to 5 ([CCD-0002697](https://lci-support-doc.s3.amazonaws.com/manuals/electronics/ccd-0002697.pdf), page 4).
- **What is left:** the output column is a strong inference. No Lippert page gives the numbering for the X270D. B0 with the lamp proves it for the awnings.
- **What it means for safety:** three slide-outs are on the **same board** as the awnings, one address away in the commands and a few terminals away on the board. Cutting this board's power stops awnings and slides together, and cannot separate them. The separation is in the command only, so the guard checks address, function and hardware row every time.

## Protections
| | Found | Kind of evidence |
|---|---|---|
| Too much current | Each reversing output is watched. It is switched off at 18.75 A after 2 minutes, 21.2 A after 20 seconds, 22.7 A after 8 seconds, then blocked for 30 seconds. After that the button has to be released and pressed again. The first 80 ms are not watched. A lower "software fuse" from 1 to 15 A can be configured | Documented for the **M Series** Unity Board (CCD-0002117, rev. 02.16.2025, pages 5 and 7). **The X270D is not named there**, and nothing is said about its 30 A outputs |
| In-transit lockout | An input from the brake light blocks "moving features" | Documented for this board. Not said: whether it stops a motor that already runs |
| Letting go stops | "Release the button to stop movement" | Documented, for normal operation only |
| **Commands stop while connected** | **Nothing** | Not documented |
| **Phone, Bluetooth or gateway connection lost** | **Nothing** | Not documented |
| Watchdog | Only the name of a fault code, `PRODUCT_WATCHDOG_TRIGGERED`, in Lippert's list for all its products | Says nothing about this board or about motors |

Current protection does not replace the missing cutoff. A normally running awning probably stays far below these limits. At the end of its travel or against an obstacle it could go on for a long time: at 18.75 A the board allows 2 minutes.

Read for this: CCD-0008343, CCD-0002117, CCD-0002697, CCD-0003913 (Compass Connect) and CCD-0009595 (Master Owner's Manual). No service manual for the X270D itself turned up.

### What other projects say
Hints, **not evidence for this RV**:

| Source | Claim | Why it does not settle it |
|---|---|---|
| [rv-onecontrol](https://github.com/abrauchli/rv-onecontrol) | An awning stops about 1 second after the program ends. One note says 800 ms | An RV of about 2019, a Wi-Fi gateway and **type 1** outputs. This RV has type 2, which that project calls untested. No measurements, and no source for the 800 ms |
| [ha-lippert-onecontrol-ble](https://github.com/davilaa/ha-lippert-onecontrol-ble) | Type 2 awnings and slides stall unless a command comes often, and stop when the link drops | A different connection to the console, with a session of its own. Only comments in the code, no measurements |
| The OneControl integration used here | A watchdog switches the motor off | Its comment is about CAN gateways, not this one |

They make a cutoff plausible. The recording from this RV does not fit 800 ms well: the gateway still reported *opening* 836 ms after the last command, and that report may have been late. Here a command also goes through two stages, from the phone to the gateway and from there to the motor output. Either could have a cutoff, or neither.

The same command family also has automatic movements that need no holding, according to rv-onecontrol. So "every Lippert movement is held" is not a safe assumption. The test copy refuses them: with movement on, it would let only *retract* and *stop* through.

## Current, voltage and end of travel in the existing reports
Looked for before any hardware is added. **The board very probably reports the current of each awning motor already, and the integration throws it away.** rvcc10 records it, read-only.

| | Found | Kind of evidence |
|---|---|---|
| **Current of lights and switches** | Yes. This RV's diagnostics show a "fault code" 220 for the overhead light, which was on, and 1 to 11 for five outputs that were off. As a current that is **0.86 A** and 0.00 to 0.04 A. As fault codes they make no sense, for example *output 7 shorted* on a light that works. The integration reads these two bytes wrongly | Values observed here, the meaning is a strong inference |
| **Current of the awning motors** | Expected in the same place of their own reports, in steps of 0.004 A | Another project reads it there for type 2 motors like these, through a different connection. **Not yet seen on this RV** |
| **Fault code of the motor** | Expected in the two bytes after it | The same project |
| **Voltage** | Only for the whole RV, from the gateway, 13.31 V in the last file. Not per motor | Observed |
| **Position** | The byte exists, and says *not available* for every motor | Observed |
| **End of travel** | No report of it. A high current at the end could be a sign: the other project saw about 6 A closing and 14 A at the stop, 1.5 A and 8.5 A when opening | Its values, for another RV. Unknown here |

**What it could and could not do**
- It could show why a first run is slower: more current means a stiffer load, lower voltage means a weaker supply.
- **It is not an endpoint sensor.** A motor report can come more than 4 seconds after the one before, so a short peak at the end can be missed. An obstacle, a gust on the fabric or a cold motor also raise the current.
- **It does not answer the open question.** A current says what the motor drew when the report was made, not whether the board switches off when commands stop.

### What A15 showed
The figures are in [BASELINE.md](BASELINE.md#motor-load-short-stops-and-a-silent-gateway-a15).

**Is it the motor current? Very likely, not proven.**
- *For it:* it is zero at rest, jumps at the start, and falls away after a stop. A retraction draws about three times what an extension does. **The RV's voltage falls with it:** 14.125 V at rest, about 14.0 V at 1.5 to 2 A, 13.81 to 13.94 V at 3 to 6 A, and the only 13.375 V right after 17 A. The voltage comes in a message of its own, so this is a second, separate sign. The other project saw about 6 and 14 A for its awning, and the lights of this RV fit too. Slide 3, on a controller of its own, sends `ffff`, "no value".
- *Against calling it proven:* nobody has compared it with a meter. The scale could be off. The value also falls only over a few tenths of a second after a stop (up to 5.62 A in the report that says *stopped*), so it seems to be smoothed, and the real peak can be higher. A clamp meter on one motor wire, once in the middle of a run, settles it.

**The rise at the end**
- All four retractions to the end show it, 3.2 to 4.1 times the mean of the run. It starts about 0.8 s before the stop and climbs over two or three reports. The two that were let go on the way do not: 5.12 and 5.21 A. While the load changes, a report comes about every 0.27 s, so a rise there would have shown.
- **None of the four extensions shows a rise.** So the load says nothing about "fully out".
- It fits an awning that has reached its stop. It fits an obstacle, a jammed arm or a gust as well, so it is **no proof of "retracted"**. Four retractions of two awnings on one day are few.
- **Who stopped the motor: most likely the hand.** On January 1, 2027 Luke held the front switch on at the end, by his estimate for 4 to 5 s. The motor was silent before he let go, and he heard a relay click when he let go, not before. The reports say: near its highest load from about 4.7 s, *stopped* at 7.072 s, so at least 2.08 s above 15 A. The ends on the day before were at most 0.54 s above 15 A.
  - *For a hand:* the report is a plain stop, without a fault. One click, at letting go. A motor that stands still under load can be silent, and the voltage was still low at 6.43 s, so the current was flowing. Then he held on for about 2.5 s.
  - *For a cutoff after about two seconds:* only the estimated 4 to 5 s. It would have come about 2 s before he let go.
  - *How a cutoff would look:* on another RV an awning of the same type reported `e0ff00000653`: the bit `20` for an output switched off by a fault, and code 0653, in this integration's list *output 1 software fuse open* ([its test](https://github.com/davilaa/ha-lippert-onecontrol-ble/blob/main/tests/test_protocol.py)). Nothing like it has come here. Whether the X270D would report it the same way is not known. **Home Assistant shows *stopped* for it too,** so only the raw report tells. The guard does not take it for *stopped*: a hold ends, and nothing starts until the controller reports a plain stop.
  - The documented limits of the M Series do not fit: 2 minutes at 18.75 A. Its software fuse of 1 to 15 A has no documented delay.
  - **Not to be repeated for this.** Each time the motor stands at 17 A.
- **Overload at the end and lost communication are two questions.** Even if the board does cut at high load, that is not the cutoff this project needs. It says nothing about lost commands or a lost connection.

**Position and maintenance**
- *Position:* the rise at the end comes after a low of 3 A, in all four retractions. That shape, at about the expected time, is a second sign besides the running time. At most it could one day support the estimate. It must not replace a look, and RVCC changes no position or confidence by it.
- *Maintenance:* this is where it can help most. A usual load that creeps up points to dry arms, a stiff gearbox or a tired motor. RVCC compares the latest three whole runs with those before, once there are three on each side. The two front retractions were 6% apart, so a change has to be clearly larger than that to mean something. It sends no alert, because the normal spread is not known yet.
- *Protection by current* is not built, and not planned here.

No decision uses these values. In the diagnostics they stand under `unverified`, next to the report as it came, so that another reading stays possible.

## Lamp test at the board
**Yes, it can be done here, and it is better than at the awning:** both motor wires come off at the board, the motor cannot run, and the lamp sees exactly what the output does. The steps are in [VALIDATION.md](VALIDATION.md#b-lamp-in-place-of-the-motor), part B.

What this board needs in particular:
1. **It has two battery feeds.** Batt 1 and Batt 2 must both be dead before a wire is touched. Shore power, the converter and solar can keep them live with the battery switch off. Measure both against GND.
2. **Awning fully in, secured, no wind.** A motor may hold the awning partly because the board connects its two wires while at rest. That is an assumption, but a disconnected motor may hold less.
3. **Take off both wires, EXT and RET, of one awning.** One is not enough. Label and photograph them first, and insulate each by itself.
4. **The lamp goes between EXT and RET, not to ground.** The output reverses its polarity, and the lamp lights both ways.
5. **21 W filament lamp, with its own 5 A fuse.** It draws about 1.75 A. The M Series needs at least 0.03 A to see a load, which an LED may not reach.
6. **The 30 A outputs drive slide-outs 1, 2 and 4, and they are live during the test.** Nobody touches them, opens a slide in the app or uses a slide switch meanwhile. Keep the slides clear of people. Every other wire stays as it is. Do not open the configurator and do not change a fuse value: Lippert warns that a wrong setting can make the board inoperable.
