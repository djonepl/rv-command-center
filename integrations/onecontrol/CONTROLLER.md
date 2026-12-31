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

## Lamp test at the board
**Yes, it can be done here, and it is better than at the awning:** both motor wires come off at the board, the motor cannot run, and the lamp sees exactly what the output does. The steps are in [VALIDATION.md](VALIDATION.md#b-lamp-in-place-of-the-motor), part B.

What this board needs in particular:
1. **It has two battery feeds.** Batt 1 and Batt 2 must both be dead before a wire is touched. Shore power, the converter and solar can keep them live with the battery switch off. Measure both against GND.
2. **Awning fully in, secured, no wind.** A motor may hold the awning partly because the board connects its two wires while at rest. That is an assumption, but a disconnected motor may hold less.
3. **Take off both wires, EXT and RET, of one awning.** One is not enough. Label and photograph them first, and insulate each by itself.
4. **The lamp goes between EXT and RET, not to ground.** The output reverses its polarity, and the lamp lights both ways.
5. **21 W filament lamp, with its own 5 A fuse.** It draws about 1.75 A. The M Series needs at least 0.03 A to see a load, which an LED may not reach.
6. **The 30 A outputs drive slide-outs 1, 2 and 4, and they are live during the test.** Nobody touches them, opens a slide in the app or uses a slide switch meanwhile. Keep the slides clear of people. Every other wire stays as it is. Do not open the configurator and do not change a fuse value: Lippert warns that a wrong setting can make the board inoperable.
