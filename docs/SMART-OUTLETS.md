# Smart Outlets

The **Smart Outlets** module (0.16.0) shows and switches smart plugs of any make through Home
Assistant (Argus). It uses the Home Assistant module's address, token, REST client and WebSocket.
RV Central never connects to Wyze or any other maker's cloud, and the browser never sees the Home
Assistant token. Turn the module on or off in **Modules**; hide its dashboard widget under
**Customize**.

## The first plug

Wyze Outdoor Plug, model WLPPO, through the WyzeAPI integration (v0.1.44), with two outlets:

| Function | Home Assistant entity |
|---|---|
| Blowups (fan icon) | `switch.outdoor_plug_7c78b22624c8_blowups` |
| Holiday Lights (decorative lights icon) | `switch.outdoor_plug_7c78b22624c8_holiday_lights` |
| Energy today (device) | `sensor.wyze_plug_outdoor_daily_energy_usage` |
| Total energy (device) | `sensor.wyze_plug_outdoor_total_energy_usage` |
| Energy counter reset (device, hidden) | `button.wyze_plug_outdoor_energy_usage_reset` |

This is only the default configuration. Everything is edited under **Modules › Smart Outlets**.

## Adding another plug

No code change is needed. Under **Modules › Smart Outlets › Devices and outlets**:

1. **Add device**: name, manufacturer, model and device id (shown on the card).
2. **Add outlet** for each socket: pick its Home Assistant `switch.*` entity, a name and an icon.
   Switches already used by Compass Connect are marked and cannot be picked by mistake.
3. Optionally fill in **Energy sensors** (energy today, total energy, power, current, voltage, reset
   button) and **Network diagnostics** (which entity carries IP/RSSI/SSID attributes and what they
   are called, or a signal-strength sensor in dBm).

Nothing is ever imported from Home Assistant automatically. Water pumps, heaters, Compass Connect
switches and camera controls stay in their own modules.

## Switching

- Commands are explicit `switch.turn_on` / `switch.turn_off` (never toggle), sent once (never
  retried, because a command that timed out may still have happened).
- The outlet shows **Turning on… / Turning off…** until Home Assistant reports the requested state
  (through the WebSocket, usually within a second). If Home Assistant refuses, it shows **Command
  failed** with the reason; if the state does not arrive within **command_timeout_seconds** (15 s),
  it shows **Not confirmed** and the real state. A failure is never shown as success.
- States: on, off, unavailable, unknown (and "not in Home Assistant" when the entity is missing).
  Unavailable outlets are drawn dashed with a warning and cannot be switched.
- Changes made in Home Assistant or the Wyze app appear as soon as Home Assistant has them. While the
  WebSocket is down the outlet switches are read every few seconds instead.
- Who can switch: **control_role** (default member), or per outlet. Outlets marked **critical
  equipment** ask for confirmation before turning off and are never switched by groups, schedules'
  group actions or the checklist.

## Energy

- Energy sensors belong to the physical device, so energy is shown once per device ("all 2 outlets
  together"). It is never split between outlets.
- Live watts, amps and volts appear only when such sensors are configured. The Wyze Outdoor Plug has
  none, so none are shown.
- **Energy history** (on each device card) uses Home Assistant's long-term statistics
  (`recorder/statistics_during_period`, daily "change"), which already handle counter resets. If
  they are not available it falls back to the recorder history (about 10 days) with a reset-aware
  calculation: a drop in the counter is a reset, the new reading counts as the use since then, and
  small drops (under 10%) are rounding. Use is never negative.
- Weekly (Monday to Sunday) and monthly totals appear once a full week or month of history exists.
- The **energy counter reset** button is hidden. An admin can show it with **Advanced: show the
  energy counter reset button**; pressing it then needs typing RESET, and calls `button.press`.

## Wi-Fi diagnostics

Read once per device from one outlet's attributes (`IP`, `RSSI`, `SSID` for Wyze). RSSI comes as a
string and is converted to dBm. Levels: Excellent -50 dBm or better, Good -51 to -67, Fair -68 to
-75, Weak below -75. Missing attributes are simply not shown.

## Floorplan

Admins place outlet icons on the RV floorplan (the one uploaded for Compass Connect) from the
Outlets page ("Place outlets"). They appear on the Lighting floorplan too. Tapping an icon opens the
outlet's switch, timer and device details.

## Timers, schedules and groups

- **Countdown** (the ⏱ button, adults and up by default): turn an outlet on or off in 15 min to
  8 h. One countdown per outlet.
- **Schedules** (settings): turn outlets or groups on or off at a time, or at sunrise or sunset
  with an offset, on chosen days. Sunrise and sunset use the RV's GPS position; times use the RV's
  local time zone from the Location module.
- **Groups** (settings): switch several outlets at once.

They run on the RV Central server and are stored in the database, so no screen needs to be open and
they survive restarts. A schedule runs once per day; after a restart, anything more than
**schedule_grace_minutes** (10) late is skipped, not run late. None are created on installation and
new schedules start paused. (Home Assistant automations would need an admin token, which
RV Central deliberately does not use.)

## Departure checklist

- Tick **On departure checklist** for an outlet (with an optional reminder such as "Disconnect and
  store the outdoor plug"). The checklist's Today page then shows an **Outdoor outlets** panel with
  their state, a quick turn-off for the non-critical ones, and the reminder that an outlet reporting
  off has not necessarily been unplugged or stored. The panel never ticks a task.
- **Auto-off at checklist stage** is off for every outlet unless you turn it on. When the travel
  checklist reaches the stage named in **checklist_stage** (default "Breakdown"), only those outlets
  are turned off, once per trip.
- Suggested tasks for the breakdown stage of the checklist template: "Turn off exterior
  decorations", "Verify outdoor outlets are off", "Disconnect and store outdoor plugs".

## Tested

Against a simulated Home Assistant only (tests/test_outlets.py). Not yet tried on the real plug.
