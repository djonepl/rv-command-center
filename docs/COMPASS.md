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
them only in advanced diagnostics (Phase 3), never raises alerts from them and never presents them
as amps or watts. The integration's decoder is not changed, and faults are never cleared.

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

## Roadmap

- **Phase 2 (0.12.0, done):** floorplan, scenes, effects, tank history and alerts, pump and heater
  cards, Compass voltage on the Solar charger card.
- **Phase 3:** tank usage, inferred dump and refill events plus manual logging, advanced diagnostics
  (including the unverified relay values), read-only slide, awning and leveler monitoring, checklist
  links only where reliable data exists.
