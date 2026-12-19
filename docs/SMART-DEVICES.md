# Smart devices (0.27.0)

Battery sensors from Home Assistant, of any brand or network (Matter over Thread, Zigbee, Wi-Fi…): temperature and
humidity, water leak, doors, windows, hatches, compartments and refrigerators. Module id `smart_devices`
(*RV systems & smart home*, on by default). Pages: **Sensors** (`/sensors`), **Device health** (`/device-health`),
**Settings › Devices** (`/settings/devices`, admins). Dashboard cards: *Climate* and *Leaks & doors*.

Lights are not smart devices: color and white-tunable lamps live in the lighting registry (Settings › Lighting) as the
new `color_light` kind, next to the Compass and SONOFF lights.

## How it is built
- **Capability driven.** A device is a type (`kinds.TYPES`) plus a map of *roles* to Home Assistant entities
  (`temperature`, `humidity`, `leak`, `contact`, `battery`, `battery_low`, `battery_voltage`, `battery_type`,
  `battery_quantity`, `firmware`, `identify`). What a card, marker or alert shows comes from the roles that are filled
  in. Nothing depends on the brand or on words such as "ikea" in entity ids.
- **Stored in the database** (`smart_devices`, `smart_events`, `smart_samples`; migration 0020). Adding, editing and
  removing a device is done in the UI; no code change or rebuild. Removing a device never touches Home Assistant.
- **Discovery** (Add device): Home Assistant's device, entity and area registries over the WebSocket API, grouped by
  device, with each entity's role suggested from its domain, device class and unit. If the registries can't be read,
  entities are grouped by entity id instead. Every role can be overridden by hand. Equipment temperatures (TBB,
  propane, cameras, generator, inverter…) and entities used by other modules are hidden unless you tick *Also show
  equipment sensors*.
- **Realtime.** Values come from the shared Home Assistant cache (WebSocket `state_changed` plus the REST poll as a
  fallback). The module reacts to cache updates; the browser is told through `telemetry.updated` and refetches
  `["smart"]` queries (250 ms throttle). No per-component polling, no tokens in the browser.

## Rules
- Temperatures shown with one decimal in the Control Center unit (°F by default), humidity with one decimal.
- Availability comes from Home Assistant (`unavailable` / `unknown` / missing). `last_changed` is never used as a
  heartbeat; *last HA report* is the entity's `last_reported`.
- History only shows what was recorded (or imported once from Home Assistant's recorder, last 10 days). Gaps stay gaps.
  A value is stored when it changed by ≥ 0.05 and at least 60 s passed, or once an hour.
- Comfort, high/low thresholds (with a delay, default 5 min) and the inside average (excludes unavailable sensors and
  sensors you leave out) are per device.
- **Leaks**: off = Dry, on = WATER DETECTED, unavailable = Offline, unknown = Unknown. A leak only ends on a confirmed
  dry reading. A sensor that goes offline while wet keeps the leak open (shown as "sensor offline, last reading was
  wet"). Unavailable is never treated as dry. The critical alert persists while wet; acknowledging marks it seen and
  stops repeated announcements, it does not clear it. No pump or valve automation.
- **Doors and hatches**: open/closed, last opened/closed, open duration, events, optional left-open alert after N minutes (empty by default since 0.27.2). Offline
  never counts as closed. *Travel readiness*: closed = OK, open = warning, offline/unknown = unable to verify; each
  sensor can be in or out.
- **Batteries**: > 30 % normal, 16–30 % warning, ≤ 15 % critical (configurable). The device's own low-battery flag wins.
- **Firmware** is shown only. RV Central never installs updates. **Identify** presses the device's identify button(s)
  (`button.press`, members and up).

## Alerts and announcements
Alert keys: `smart:leak:<key>` (critical), `smart:open:<key>` (warning, after the left-open time),
`smart:offline:<key>`, `smart:battery:<key>`, `smart:temperature_above:<key>` and friends. They are raised once per
transition, so a refresh never repeats them.

Per device, *Speak this device's alerts* is Leaks only (default) / Always / Never, with its own speakers and message.
Only leaks are spoken by default (since 0.27.2 doors, hatches, offline sensors and batteries are not; use a custom
rule for those). Leaks announce ("Warning. Water leak detected under the master bathroom sink."). Repeats: every N minutes until acknowledged,
at most M times. Quiet hours and speaker filters of the Announcements module apply.

**Custom alert rules** (Alerts › Rules) gained the action **Say it on the speakers**: pick speakers and a message (or
leave it empty to say the alert's title). This works for any rule, for example "Outside Kitchen Hatch open for 10
minutes" or any Home Assistant entity.

## Floor plan
One marker per device, placed with *Place icons* (positions are % of the floor plan image, stored in the database;
existing placements are kept). *+ Add device* opens the wizard and then waits for you to tap the spot: nothing is ever
placed by guesswork. Markers: temperature/humidity "74.6°F / 39.5% RH", leak dry subdued / wet red / offline gray,
door or hatch closed normal / open amber / offline gray. Size, text size, compact or expanded, label and value are per
device. Tapping a sensor marker only opens details. Removing a marker leaves the device and Home Assistant unchanged.

## Color lights
`color_light` kind in the lighting registry: on/off, brightness, color wheel and saturation (`hs_color`), white
temperature slider within the lamp's own `min/max_color_temp_kelvin`, current color preview, fade (`transition`, only
when the lamp supports it), presets and favorites (Candlelight 1801 K … Cool 6500 K, Red, Green, Blue, Purple, Amber;
presets outside the lamp's range are hidden). A request never mixes a color with a white temperature, and sliders send
when you let go or pause. On the floor plan the bulb shows the lamp's color; hold or right-click for the controls.

**Power-on color temperature** (Settings › Lighting › the lamp, admins): `number.set_value` on the lamp's power-on
entity, separate from its current color temperature. **0 means "previous"** (the color temperature it last had); this
is how Home Assistant's Matter integration maps StartUpColorTemperatureMireds = null.

## The devices from 2026-12-18
Migration 0020 adds the two TIMMERFLOTTE sensors (Master Bedroom, Bunk Room), the two leak sensors (Kitchen Cabinet,
Master Bathroom Sink) and the Outside Kitchen Hatch, plus the KAJPLATS desk lamp to the lighting registry. They are a
starting configuration like any other device: edit or remove them in the UI.
