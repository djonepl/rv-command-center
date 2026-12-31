# Compass Connect (Grand Design / Lippert OneControl)

RV Command Center shows and controls the 2027 Grand Design Influence 3904BH's Compass Connect
equipment (Lippert UNITY X270D controller) through Home Assistant. The
[ha-onecontrol](https://github.com/phurth/ha-onecontrol) integration (1.0.62, domain `ha_onecontrol`)
talks to the controller over local Bluetooth. RV Central only talks to Home Assistant: no
second Bluetooth connection, no Lippert cloud.

Turn the module on under **Modules › Compass Connect**. It needs the Home Assistant module (with the
`rvcontrol` token) and the Control Center.

## What you get

- **Lighting** page (`/lighting`) and dashboard card: lights by room, tap to switch, brightness
  slider and presets (10, 25, 50, 75, 100 %) for dimmable lights, Room on/off, **All lights off**.
- **Tanks** page (`/tanks`) and dashboard card: the five holding tanks as drawn gauges, with a table
  of levels, status and entities.
- **Compass** dashboard card: connection health, gateway diagnostics and the Compass DC voltage.
- **Floorplan** card and plan on the Lighting page, **Water & utilities** card, lighting **scenes**,
  **tank history** and **tank alerts** (0.12.0, below).
- **Dumps, refills and usage** on the Tanks page, a **Compass** page (`/compass`) with slides, awnings,
  leveler, connection and admin **advanced diagnostics**, a **Slides & leveling** dashboard card and an
  **RV status** panel on the travel checklist (0.13.0, below).

## Lighting registry (0.24.0)

All RV lighting is one system, whatever the hardware. Compass lights and lights from any other Home
Assistant integration (the first: a SONOFF MINI-D relay over Matter in the master bathroom) are all
lighting devices in these settings, stored in the RV server's database. They share the Lighting page, the
dashboard card, the floorplan, room power buttons, scenes and All lights off.

Manage them under **Settings › Lighting** (admins):

- **Add a light from Home Assistant**: `light.*` entities are suggested; `switch.*` entities are offered as
  possible lights and need a confirmation (other switches run pumps, heaters and equipment). Entities already
  used in Compass or Smart Outlets are marked and left out, so nothing is set up twice.
- Per light: entity, display name, room, manufacturer, model, integration, on/off or dimmable (dimmable needs a
  `light.*` entity), icon, floorplan position (or **Place icons** on the Lighting page), shown in lighting
  controls, on the dashboard card, on the floorplan, in All lights, enabled, display order.
- **Hardware**: *Compass* lights wait for a healthy Compass gateway before a command is sent; *other Home
  Assistant* lights don't.
- **Device details**: optional firmware (`update.*`) and power-on behaviour (`select.*`) entities, shown
  read-only. RV Central never installs firmware or changes relay settings.

The service is chosen from the entity id: `switch.turn_on/off` for `switch.*`, `light.turn_on/off` (with
`brightness_pct` when dimmable) for `light.*`. Changes apply at once; no rebuild or restart.

### Stair lights (0.62.0)

`light.stair_lights` is one light with three steps: top (`light.basement_led_controller_light_3`), middle
(`…_light_2`) and bottom (`…_light_1`). The steps are part of it, so they can't be added a second time.

- **The schedule is Home Assistant's.** RV Central knows nothing about sunset. It reads `timer.stair_manual`: idle is
  *Automatic schedule active*, active or paused is *Manual override* with the time left.
- **Before every change** RV Central calls `timer.start` with `01:00:00`, then changes the light. Another change starts
  a full hour again. This includes scenes, automations, alert rules and All lights off. If the timer is missing or does
  not start, the light is not changed.
- **Resume Automatic Schedule** calls `timer.cancel` and sends no light command. What happens next is up to the Home
  Assistant automation: it should react to the timer becoming `idle` (or to `timer.cancelled` and `timer.finished`),
  otherwise the lights keep their brightness until its next run.
- **Never above 50%.** The limit is checked at the last point before Home Assistant, for every sender, and can't be
  raised in the settings. "On" without a brightness uses the last one RV Central saw, at most 50%. Effects are off.
  RV Central can't look inside a Home Assistant script it starts, so keep these lights out of such scripts.

API: `POST /api/compass/devices/stair_lights/command` with `{"action": "on", "brightness_pct": 10, "step": "top"}`
(`step` is optional) and `POST /api/compass/devices/stair_lights/resume`.

API (admin): `GET /api/compass/lighting/registry`, `GET /api/compass/lighting/discover`,
`POST /api/compass/lighting/lights`, `PATCH /api/compass/lighting/lights/{key}`,
`DELETE /api/compass/lighting/lights/{key}`.

## Floorplan

Upload the floorplan image under **Modules › Compass Connect › Floorplan**. The image is stored in
the RV server's database (not in the code), and **Replace image** swaps it at any time. On the
Lighting page an admin presses **Place icons**, picks a device and taps its spot, or drags an icon
to move it, then **Save positions**. Positions are percentages of the image, so they survive a
replaced image of another size.

On the plan, tap a light to switch it. Hold it (or right-click) to open the brightness controls of a
dimmable light. Icons: grey outline = off, amber = on (with brightness), dashed with a red mark =
unavailable, spinning ring = command on its way. Tanks show their level and the pump and heater
their state when placed.

## Scenes

A scene is a list of lights, each on or off, and dimmable lights optionally with a brightness
(empty = the previous brightness). Create one in settings or with **Save current lights as a
scene**. Running a scene sends only what differs from the current state and skips lights you may
not control. Scenes are validated to contain lights only.

## Water pump and tank heater

Switch, state, availability, last change, "on since" and run time over 24 h, plus on/off history on
the Tanks page. Adults and admins by default (a setting per device). They are separate from
lighting: never in a scene or All lights off, and RV Central never switches them on by itself.

## History and alerts

Tank levels and pump/heater on/off are stored when they change (a gap when unavailable), imported
from Home Assistant's recorder for the last 10 days on first start, and kept for each device's
*Keep history* days. Charts are stepped. Alerts: fresh low or empty (warning), grey/black
approaching full (warning) and full (critical), per tank thresholds, switchable per tank; and a
warning while the gateway is disconnected or not authenticated.

A tank at the edge of a step can flip between two readings for hours. A raised tank alert therefore
stays one alert, and is announced once, until a dump or refill is recorded (by hand or detected), the
tank has read two steps better for 10 minutes, or the better reading has lasted 12 hours (3 hours for
fresh water). An unavailable sensor doesn't end it. Getting worse is still announced (0.31.3).

## Equipment and settings

Every device is a kind plus one Home Assistant entity. The settings start with everything found
on the 3904BH:

| Submodule | Devices | Commands |
| --- | --- | --- |
| Lighting | Bedroom, Bunk Room, Kitchen Ceiling, Kitchen Accent (dimmable); Awning, Porch, Overhead, Slide Ceiling (on/off) | on, off, brightness |
| Holding tanks | Fresh, Grey 1, Grey 2, Black 1, Black 2 | none |
| Water and utilities | Water pump, Tank heater | on, off (screens in Phase 2) |
| Electrical | Compass DC voltage; AC voltage and system temperature (shown only with data) | none |
| Slides and awnings | Slides 1 to 4, front and rear awning (movement status only) | none |
| Leveling | Fifth wheel leveler | none |
| Generator | Generator, quiet hours (submodule off by default; not confirmed installed) | none |
| Gateway diagnostics | connected, authenticated, data healthy, in-motion lockout, device count, table ID, protocol version, bonded adapter | none |

The controller advertises equipment that may not exist in this RV. For each device you can set the
display name, room, icon, installed (installed / not installed / unverified), enabled, shown on the
dashboard, display order, who can see it, who can control it, notifications, and for tanks the type
(fresh, grey, black), capacity, thresholds and history retention. A floorplan position is stored
for Phase 2. The **Slide Ceiling Light** starts hidden and unverified until its function is known.

These settings only change RV Central. Nothing is ever written to the Lippert controller.

## Commands and safety

Only lights, the water pump and the tank heater can be controlled. Before anything is sent, the
server checks:

1. the device exists, is enabled and is not marked *not installed*, and its submodule is on;
2. its kind has that command (slides, awnings, leveler, generator, tanks and sensors have none);
3. your role may control it (default: lights member and up, pump and heater adult and up;
   "nobody" is possible);
4. Home Assistant is reachable and the Compass gateway is healthy (the *Only allow commands while
   the gateway is healthy* setting, on by default);
5. Home Assistant reports the entity as available.

The Home Assistant module then only passes `light.turn_on`, `light.turn_off`, `switch.turn_on` and
`switch.turn_off` for entities of that domain. Every command is in the audit log. Commands for one
device closer than 0.3 s apart are refused, and sliders send only the final value.

**All lights off** and room on/off only touch devices in the Lighting submodule: never the pump,
heater, generator or anything else.

### What "on" means

The integration updates Home Assistant's state *before* the controller answers, so an immediate
"on" is what Home Assistant reports, not a separate confirmation from the light. A command shows a
spinner until Home Assistant reports the requested state, and says *Not confirmed* if that hasn't
happened after 15 s (a setting). When the controller later reports a change (for example a wall
switch), it arrives over the WebSocket and the screens follow.

## Tanks

The sensors are stepped: 0 % empty, 33 % about 1/3, 66 % about 2/3, 100 % full. The screens say
"about" and never suggest a precise level. An unavailable reading is shown as unavailable, never as
0 %. Individual capacities are unknown, so no gallons are shown until you enter a tank's own
capacity, and then they are labelled estimates. Which numbered grey and black tank serves which
bathroom or the kitchen is not known yet: rename them freely, the entity stays the same.

Default warnings (all settings): fresh water low at 1/3 or below; grey and black approaching full
at 2/3, full (critical) at 100 %. Alerts from these are raised since 0.12.0 (see History and alerts).

## Connection health

From the integration's own entities, in this order: Home Assistant unavailable; Disconnected
(gateway not connected, or its state unavailable); Authentication problem; Connected but degraded
(data not healthy, or health unavailable); Connected and healthy. The `data_healthy` attributes
(`transport`, `raw_gateway_connected`, `raw_gateway_authenticated`, `last_event_age_seconds`) are in
the diagnostics panel. A sensor whose `last_changed` is old is not treated as stale. Pairing, fault
clearing and motion lockout clearing are not offered anywhere.

## Relay "fault codes" (unverified)

The integration exposes `dtc_code`, `dtc_name` and `dtc_fault` on some switches, decoded from bytes
5 and 6 of the extended relay status. The names often don't match the equipment, and the values
change with lighting activity, so they may be measurements (possibly output current) rather than
fault codes. RV Central keeps them raw and marked unverified (`raw_diagnostics` in the API), shows
them only in advanced diagnostics (Compass page, admins), never raises alerts from them and never presents them
as amps or watts. The integration's decoder is not changed, and faults are never cleared.

## Dumps, refills and usage (0.13.0)

The tank sensors report in steps, so dumps and refills are inferred cautiously and always labelled
**Inferred**:

- A level only counts once it has held for *settle minutes* (20 by default). A short bounce such as
  2/3 to empty and straight back is ignored, and an unavailable gap is never read as empty.
- Grey or black: a settled drop from at least 1/3 to empty is a dump. From 2/3 or full straight to
  empty, 10 minutes of empty is enough, unless the level jumps straight back (0.31.2).
- Until then the change is listed as **Confirming**, with the time it will be recorded (0.31.2).
- One event within an hour of another for the same tank is the same event, so a dump you logged by
  hand is not added again (0.31.2).
- Fresh: a settled rise of at least one step that ends at 2/3 or full is a refill.

Detection runs with the 5-minute history job over the last 45 days. A wrong guess can be marked
**Not a dump** / **Not a refill**; it is kept as dismissed so it is not added again. Members and up can
also **log** a dump or refill by hand (with an optional time and note), and delete their own entries
(admins any). Detection can be turned off under *Infer tank dumps and fresh-water refills*.

For each tank the Tanks page shows the last dump (grey/black) or refill (fresh), how long ago,
the usual gap between the last few, and when the level reached each step afterwards (for example
"about 1/3 after 1.5 days"). All of it is approximate. Nothing here switches equipment or ticks a
checklist task.

## Gray tanks left open (0.34.0)

There is no valve sensor, so members and up mark a grey tank as **left open** with a switch on the Tanks
page (`compass_open_valves`, one row per open period). It is only a note: no valve is operated. While a
tank is marked open:

- "approaching full" is not raised, and one already raised ends. **Full still alerts**, with a hint to
  check the valve and the sewer hose.
- Drops to empty are not dumps, except the first one after opening when the tank already had something
  in it. A dump logged by hand always counts.
- Gaps between dumps that touch an open period are left out of the usual gap, and fill steps stop when it
  was opened.

The mark ends by itself, checked by the 5-minute history job, at the check-out time of a stay
(Reservations module) or when Trips records that the RV left, whichever comes first. If you stay longer,
change the stay's departure, or switch it on again. The checklist's RV status flags a tank that is still
marked open. Black and fresh tanks don't have the switch.

## Slides, awnings and leveling (0.13.0)

Read only. The slide, awning and leveler sensors report **movement status** (such as "Stopped"),
not whether a slide or awning is in or out, and the screens say so. They appear on the Compass page,
the **Slides & leveling** dashboard card and the checklist panel. There are no movement controls, and
the in-motion lockout is shown but never cleared.

## Advanced diagnostics (0.13.0)

On the Compass page, admins can open **Advanced diagnostics**: every configured Compass entity and
gateway entity with its raw state, all attributes and its changed/reported times, plus entities
whose id contains the *Diagnostics* prefix (`gd_compass_` by default) that are not set up yet, marked
**Discovered** (not assumed to exist on the RV). The relay codes have their own filter and stay
marked unverified. Read only: no pairing, fault clearing, lockout clearing or controller reset.

## Checklist (0.13.0)

During a travel cycle the checklist's Today page has a collapsible **RV status** panel: slide,
awning and leveler movement status, tank levels (warnings in the summary line), pump and heater,
lights that are on, gateway health and the in-motion lockout. It is for reference only. No checklist
task is ever ticked from Compass data, because the sensors can't confirm what the tasks ask (for
example, "Stopped" does not say a slide is in). The awnings have their own panel, which does ask for a look before
travel ([AWNINGS.md](AWNINGS.md)).

## API

- `GET /api/compass/current`: visible devices with state, `can_control` and the reason when not,
  pending command, and gateway health. Admins can add `?include_hidden=true`.
- `POST /api/compass/devices/{key}/command` with `{"action": "on" | "off", "brightness_pct": 1-100}`.
- `POST /api/compass/lights/off` (optionally `{"room": "Kitchen"}`) and `POST /api/compass/lights/on`
  with `{"room": ...}`.
- `GET /api/compass/kinds`: kinds, submodules, gateway roles and the default equipment.
- `POST /api/compass/scenes/{key}/activate`; commands also take `"effect"` for dimmable lights.
- `GET /api/compass/history?range=24h|7d|30d`, `POST /api/compass/import-history` (admin).
- `GET|PUT|DELETE /api/compass/floorplan` (PUT: the raw image as the body, admin) and
  `PUT /api/compass/positions` with `{"positions": {"bedroom": {"x": 78, "y": 40}, "porch_light": null}}` (admin).
- `GET /api/compass/events` (`?device=`, `?include_dismissed=true`), `POST /api/compass/events` with
  `{"device": "black_1", "kind": "dump", "at": "...", "note": "..."}` (member+),
  `PATCH /api/compass/events/{id}` with `{"dismissed": true}` (member+), `DELETE /api/compass/events/{id}`
  (manual entries only: their author or an admin).
- `PUT /api/compass/tanks/{key}/valve` with `{"open": true}` (member+, grey tanks only).
- `GET /api/compass/usage`: per tank last event, days since, average days between, steps since.
- `GET /api/compass/diagnostics` (admin): raw entities, gateway health, discovered entities.
- `GET /api/compass/checklist-status`: the read-only facts shown on the checklist.

## Roadmap

- **Phase 2 (0.12.0, done):** floorplan, scenes, effects, tank history and alerts, pump and heater
  cards, Compass voltage on the Solar charger card.
- **Phase 3 (0.13.0, done):** tank usage, inferred dump and refill events plus manual logging,
  advanced diagnostics (including the unverified relay values), read-only slide, awning and leveler
  monitoring, read-only RV status on the checklist.

## Color lights (0.27.0)
The lighting registry has a `color_light` kind (Control: *Color / white temperature*). Commands accept `hs_color` or
`color_temp_kelvin` (never both), `brightness_pct` and `transition`; kelvin is checked against the lamp's range.
Presets live in the compass settings (`light_presets`, `POST/DELETE /api/compass/lighting/presets`). The power-on
entity can be a `number.*` color temperature (`POST /api/compass/devices/<key>/power-on`, admin; 0 = previous).
