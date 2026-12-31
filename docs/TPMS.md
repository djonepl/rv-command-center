# Live tire pressures (Tire Linc PRO)

State: December 31, 2026. **RVCC does not show live tire pressures yet.** This page says what is known, and how to find out the rest without touching the tire monitor. The entered tire figures are under *Equipment › RV*.

## How the system is built
Lippert's manual for the Tire Linc PRO (CCD-0009498, 05.21.25) describes this:

1. A sensor in each wheel sends pressure and temperature to the **Repeater**, usually in the pass-through.
2. The Repeater passes them to the touchscreen, the phone app and the OneControl system.

The app connects **to the Repeater itself**, over Bluetooth. So tires in the Compass Connect app do not prove that the OneControl gateway, which Home Assistant is connected to, has them too. The manual does say that RVs built after June 2025 with OneControl and a Platinum Series panel show tire status on that panel, and that OneControl finds the Repeater by itself.

## Can we get it?
| Wanted | From the OneControl gateway | From the Repeater directly |
|---|---|---|
| Pressure, temperature | Not found | Yes with the first-generation Tire Linc, **open** for PRO |
| Sensor IDs | Not found | Yes with the first generation |
| Tire positions | Not found | Assigned by hand in the known integration |
| Battery | Not found | Not in the known integration. The app warns under 5% |
| Time of the last update | When the message arrives | When it was asked |
| Reads only | **Yes**, it only listens to a connection that is there already | **No**, it connects and sends a request each time |
| Can disturb the monitor or the app | No additional connection | Possible: it takes a Bluetooth connection of the Repeater |

**What the installed integration has today:** OneControl 1.0.62 knows the name "Tire Linc" (function 304), but has no code for tire messages. It creates no entity for them and drops them. With debug logging on, it writes every message from the gateway to the log, also those it does not know. That is what the check below uses.

**The other way** is [k3vmcd/tirelinc](https://github.com/k3vmcd/tirelinc), made for Tire Linc. It is not installed and should not be for now: it is not known to work with PRO, and it writes to the Repeater to ask for data.

Parked sensors report less often. The manual calls a sensor lost only after 45 minutes without a signal when parked, 10 minutes when rolling. A pressure can therefore be up to 45 minutes old and still be normal.

## Result of the check, December 31, 2026
**The gateway of this RV does not have the tire data**, as far as a parked RV can show:

- Its device list has 27 devices and no Tire Linc (function 304). Two of them, 04:00 and 04:02, have no function name. By their hardware rows, they belong to the gateway and the main controller.
- 1,548 messages held two types that OneControl does not know. Both never changed: `2c041900` from the "LOCAP Gateway" (04:19) and an all-zero `11` message from the leveler (04:01). Neither can hold the pressures the app showed.
- The app said "Connecting To Repeater" before it showed the tires, so it has its own connection.

The app showed four positions (left and right, axles 1 and 2) with pressure and temperature, and no signal from both left sensors.

**Next, still without connecting:** see in Home Assistant's Bluetooth Advertisement Monitor whether Argus hears the Repeater, under which name, and whether it disappears while the app is connected. If it does, the Repeater probably takes one connection at a time, and polling it could lock the app or touchscreen out.

## The check, on Argus
Osiris cannot do this: only Argus has the Bluetooth connection to the gateway. The check changes nothing on the RV and needs no restart. Debug logging writes more to the log while it is on.

1. **Diagnostics:** *Settings › Devices & services › OneControl › ⋮ › Download diagnostics*. It lists every device the gateway knows. Function 304 there means that the gateway sees the Tire Linc.
2. **Debug logging on:** the same menu, *Enable debug logging*. Wait 15 minutes.
3. Meanwhile, take a screenshot of the tires in the Compass Connect app, with the time visible. The numbers in it tell which bytes are which.
4. In the terminal on Argus, run [`tire-check.sh`](../deploy/argus/tire-check.sh): copy the file to `/config`, then `sh /config/tire-check.sh`.
5. **Debug logging off** in the same menu. Home Assistant then offers the log as a download. If the script found no messages, put that file in `/config` and run `sh /config/tire-check.sh /config/<file>`.

Do not post the whole log: it can hold sign-in keys. The script prints only the gateway's status messages and names with "tire" in them.

It is also worth a look whether the OneControl panel on the wall shows a tire (TPMS) tile.

## What the answer means
- **Function 304 and unknown messages that match the app:** the gateway has the data. The OneControl integration then needs a small read-only addition that makes entities out of it, and RVCC shows them as a 2×2 layout under *Equipment › RV*. It has to go into the same copy as the awning work, not a second one.
- **Function 304 but no matching messages:** the gateway knows the Repeater but doesn't pass values on. Repeat the check during a drive before giving up, because parked sensors are quiet.
- **Neither:** only the Repeater itself is left, with a connection of its own. That needs a separate decision.

Not planned for now: alerts, history, notifications, other dashboards and pressure calculations.
