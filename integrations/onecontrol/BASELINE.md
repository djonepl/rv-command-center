# This RV as recorded on December 31, 2026

Read by rvcc5 on Argus, in read-only mode: 21 checks passed, none failed, one still needs several connections. No motor command was sent. The fingerprint was calculated again from the values below and is the same.

| | |
|---|---|
| Gateway | Legacy MyRvLink, protocol 6, device table 4 |
| Device table CRC | 318124920 |
| Metadata CRC | 2611620657 |
| **Fingerprint** | `b3ecfb645c0f2086` |

| | Front awning | Rear awning |
|---|---|---|
| Address | 04:07 | 04:06 |
| Function, instance | 379, 0 | 139, 0 |
| Hardware row | `020a210100e8000000363746` | `020a210200e8000000363746` |
| Longest silence at rest, first check | 4.062 s | 4.178 s |
| Longest silence at rest, 315 reports each | 4.550 s | 4.931 s |
| Longest silence at rest, after the factory switches | **5.179 s** | **4.931 s** |

In the first check two connections were lost while starting, before the healthy one. **Later the same day**, after several restarts of Argus, all of it was exactly the same: 21 checks passed, none failed, no connection lost, no motor command sent.

The longest silence grew with the number of reports, so it is not an upper limit. The code allows 7 seconds and one missed report.

## With the factory switches (A6)
Read by rvcc5 on December 31, 2026. Every start was seen, and every run ended with a *stopped* report. The slide-outs stayed still, no connection was lost, and Home Assistant sent no motor command.

| Awning | Direction | Time | Reports | Longest time between two |
|---|---|---|---|---|
| Front, 04:07 | Extending | 5.026 s | 5 | 2.791 s |
| Front, 04:07 | Retracting | 5.797 s | 8 | 3.604 s |
| Rear, 04:06 | Extending | 4.261 s | 5 | 2.210 s |
| Rear, 04:06 | Retracting | 5.616 s | 9 | 1.625 s |

The times are between reports. They are not the time the switch was held, and not a position.

## The whole travel (A14)
Later the same day, also with the factory panel and rvcc5. Every start and stop was seen, no connection was lost, and the fingerprint was the same.

| Awning | Direction | Time | Reports | Longest time between two |
|---|---|---|---|---|
| Front, 04:07 | Extending | 26.519 s | 17 | 4.291 s |
| Front, 04:07 | Retracting | 33.629 s | 28 | 4.148 s |
| Rear, 04:06 | Extending | 26.412 s | 13 | 4.050 s |
| Rear, 04:06 | Retracting | 33.738 s | 30 | **4.781 s** |

All four took 10 to 12% longer than the calibration of the day before (24.00, 30.10, 23.90 and 30.49 s). Why is not known. These times are no limit for a motor, and the guard does not use them.

### Twelve more
Made after that with rvcc5 and RVCC 0.59.0, in this order for each awning and direction. Together with the runs above that is **20 of the 22 movements** Luke counted. All 22 starts and *stopped* reports were seen, no connection was lost, no gap was longer than 5 seconds, and the fingerprint was the same.

| Awning | Direction | Time | Reports | Longest time between two |
|---|---|---|---|---|
| Front | Extending | 26.100 s | 14 | 4.049 s |
| | | 23.161 s | 11 | 4.094 s |
| | | 23.522 s | 13 | 4.178 s |
| | | 23.039 s | 13 | 4.109 s |
| Front | Retracting | 30.780 s | 26 | 4.042 s |
| | | 29.909 s | 33 | 4.052 s |
| | | 30.351 s | 31 | 4.078 s |
| | | 29.589 s | 29 | 4.341 s |
| Rear | Extending | 24.375 s | 21 | 4.048 s |
| | | 23.488 s | 10 | 4.051 s |
| Rear | Retracting | 30.785 s | 20 | 4.165 s |
| | | 29.907 s | 24 | 4.052 s |

The longest gap of a running motor is still **4.781 s**. The limit stays at 5 seconds, provisionally.

### The first run is slower
Each series compared with the middle of its later runs:

| | Later runs, middle | First of the twelve | The single round before (A14) |
|---|---|---|---|
| Front extending | 23.161 s | 26.100 s, **+12.7%** | 26.519 s, **+14.5%** |
| Front retracting | 29.909 s | 30.780 s, +2.9% | 33.629 s, **+12.4%** |
| Rear extending | 23.488 s | 24.375 s, +3.8% | 26.412 s, **+12.4%** |
| Rear retracting | 29.907 s | 30.785 s, +2.9% | 33.738 s, **+12.8%** |

- **Observed:** all eight first runs took longer than every later run of the same awning and direction. If the order made no difference, the first of the twelve would be the slowest in all four series only once in 64 times.
- **It may depend on the rest:** the single round, probably after the longer pause, was slower in all four. The exact pauses are not recorded here. RVCC has them in its history.
- **Not known:** why. A cold motor and gearbox, stiff fabric and battery voltage all fit. The later runs are few: three and three in front, one and one in the rear.
- **It matters in daily use,** where nearly every movement is a first one. [docs/AWNINGS.md](../../docs/AWNINGS.md#the-first-run-after-a-rest) says what RVCC does about it.

## Motor load, short stops and a silent gateway (A15)
Recorded by rvcc10 on December 31, 2026, 19:11 to 19:15 UTC, all movements with the factory switch, read-only. Analyzed from the diagnostics file itself. Every figure Luke read is confirmed. All ten runs with every report are kept in [measurements/2026-12-31-a15.json](measurements/2026-12-31-a15.json), and the tests of both parts replay them.

| Retraction to the end | Highest value | Before *stopped* | The last four reports |
|---|---|---|---|
| Front, 1 | 16.17 A | 0.279 s | 4.38, 10.06, 16.17, stopped 2.62 A |
| Front, 2 | 15.55 A | 0.238 s | 4.17, 8.92, 15.55, stopped 5.62 A |
| Rear, 1 (second part) | 17.19 A | 0.270 s | 9.02, 16.36, 17.19, stopped 1.16 A |
| Rear, 2 (second part) | 16.74 A | 0.240 s | 4.12, 13.12, 16.74, stopped 0.68 A |

| Rear, switch let go by accident | Ran | Stood still | Ran on | Last value before |
|---|---|---|---|---|
| First | 13.113 s | 0.274 s | 17.696 s | 5.12 A, 0.751 s before |
| Second | 0.987 s | 0.426 s | 28.407 s | 5.21 A, 0.687 s before |

| The load along the way | Start | Middle | Lowest | End |
|---|---|---|---|---|
| Retracting | about 6 A | 5, falling to 4 A | 3.0 A, 2 to 5 s before the end | 15.6 to 17.2 A |
| Extending | 4 to 5.5 A for a moment | 2, falling to 1.5 A | 1 to 1.8 A | no rise in any of the four |

| | |
|---|---|
| Voltage of the RV while running | 13.75 to 14.125 V |
| Lowest voltage at all | 13.375 V, the last reading before 19:14:08, after the high load of 19:14:07 |
| Longest time between two reports of a running motor | 4.652 s. The longest so far stays 4.781 s |
| **Longest silence of the whole gateway while a motor ran** | **2.366 s, front awning, first retraction, 20.7 to 23.07 s into the run** (19:11:53 to 19:11:55 UTC) |
| Longest silence at rest | 5.817 s |
| Motor reports, fault codes, lost connections, motor commands sent | 156, all 0, 0, 0 |
| The value at rest | 0 in 770 of 775 reports of the awnings, at most 0.21 A in the other five |

What follows from it is in [CONTROLLER.md](CONTROLLER.md#what-a15-showed) and [VALIDATION.md](VALIDATION.md#the-silence-of-2366-seconds).


### The next day, and a long hold at the end
Recorded by rvcc11, switch only, read-only. Seven runs are kept in [measurements/2027-01-01.json](measurements/2027-01-01.json), each report once. In the file every message came three times, see [VALIDATION.md](VALIDATION.md#every-message-three-times).

| Run, 15:43 to 15:54 UTC | Time | Voltage while running | End |
|---|---|---|---|
| Front extending, after the night | 25.861 s | 13.13 to 13.25 V | no rise |
| Front retracting | 32.551 s | 13.00 to 13.13 V | 14.35 A, then the recorder was full |
| Rear extending | 25.346 s | 13.13, from 9 s on rising to 14.0 V | no rise |
| Rear retracting, first part | 25.853 s | 13.81 to 13.94 V | no rise, 0.27 s pause |
| Rear retracting, second part | 5.532 s | 13.94 to 14.13 V | 15.96 A |
| Front extending, a short way | 4.123 s | 14.0 to 14.19 V | no rise |
| **Front retracting, held on at the end** | **7.072 s** | 14.19 V, **13.375 V at 6.43 s** | **14.82 A at 4.739 s, 17.13 at 4.993, 17.00 at 6.738, then `c0ff013c0000`: stopped, 1.23 A, no fault** |

- **No report of this file has a fault bit or a fault code,** nearly 190,000 motor reports counted, copies included.
- **Lower voltage, slower motor:** the two front runs after the night took 9 to 11% longer than on the day before, at a voltage about 6% lower. So the battery voltage probably explains a part of the slower first runs. One morning does not show how much.
- Longest silence while a motor ran: 0.759 s. Two lost connections at rest, back after about 10 s with the same identity.


**What the rows say.** They differ in one byte, `01` and `02`. The rest, with the address `000000363746`, is the same, so both awnings appear to be outputs 1 and 2 of one controller. This reading of the bytes is an assumption from the format. A second project describes the same layout, see [CONTROLLER.md](CONTROLLER.md). If it is right, the row recognizes a replaced controller and swapped output numbers. It **cannot** show which physical awning is wired to an output. Only moving each one with the factory switch does (A6 in [VALIDATION.md](VALIDATION.md)).

**How it is used.** The values are in `motor_approval.py` as `BASELINE`. That is a record, **not an approval**: movement stays off, and no awning is approved. From rvcc6 on, the diagnostics compare the RV with it, and an approval that differs from it is ignored.

After work on the gateway or the controller, a dealer reconfiguration or a rewiring, the values can change. Then the checks fail, and the baseline is recorded again after a review.
