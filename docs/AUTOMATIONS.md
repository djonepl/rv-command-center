# Automations and scenes

*Automations* (admin, sidebar › Automations) make the RV react by itself. Each automation is:

| Part | What it can be |
|---|---|
| **When** (any of up to 6) | A sensor changes (any Home Assistant entity; smart devices are listed by name with plain choices like *opens* / *closes*, *detects water*, *goes above*), with an optional "for at least N seconds"; sunset or sunrise, with minutes before/after; a time of day, on chosen days; an alert of a chosen level is raised. |
| **Only if** (all must be true) | It's dark (sunset to sunrise, each with its own offset) or daylight; between two times (may cross midnight), on chosen days; a sensor is in a state right now. |
| **Do** (up to 12, in order) | Turn a light on or off (brightness, and for color lights a color or white temperature); flash a light a number of times or until the automation ends, optionally in a color; run a lighting scene; switch any `switch.`/`light.` entity (a smart plug); say a message on the speakers (Announcements module); start a Home Assistant script; wait. |
| **Afterwards** | Put the lights back as they were (default), leave them, or run a second list of actions. |

## When does an automation end?

* Fired by a **sensor**: when that sensor goes back (the hatch closes), or after *End after* minutes, whichever comes first.
* Fired by **sunset/sunrise, a time or an alert**: only with *End after* minutes. Without it, it just runs its actions.
* *Stop* on the Automations page ends it by hand (and does its Afterwards).

"Put the lights back" restores each light it changed (on/off, brightness, color or white temperature) and each switch, as they were just before it started. A flash always puts the light back when it finishes.

## Rules the engine follows

* A sensor trigger fires on the **change** (closed → open). If the hatch is already open when RV Central starts or the automation is saved, nothing happens until the next time it opens.
* Sun times are worked out locally from the RV's GPS position (Location module; the manual coordinates if there is no fix), so they follow the RV and work offline. Without any position, "it's dark" is never assumed and sun triggers don't run.
* A sun or time trigger missed by more than 15 minutes (RV Central was down) is skipped, not run late.
* An automation that is running is not started again until it ends. *Don't run again within* adds a cool-down.
* Lights are commanded through the lighting registry: a Compass light still waits for a healthy gateway, and a light whose control is set to *nobody* is left alone. Everything goes through the Home Assistant allow-list.
* *Try it* runs the actions immediately without checking *Only if*.
* Sensor triggers are read every few seconds (the Home Assistant fast watch); sun, time and "for at least" are checked every 5 seconds (module setting).

## Scenes

The *Scenes* tab edits the lighting scenes (also shown on the Lighting page and dashboard). Each light in a scene is on or off, with a brightness, and color lights can have a color (presets or any color) or a white temperature. A white temperature is kept within the light's own range. Scenes are stored in the Compass/lighting settings, so the older editor under Settings › Compass still works.

## API

`/api/automations` (GET, POST), `/api/automations/{id}` (PUT, DELETE), `/{id}/run`, `/{id}/stop`, `/evaluate`, `/options`, `/sun`; `PUT /api/compass/scenes`. Admin only.
