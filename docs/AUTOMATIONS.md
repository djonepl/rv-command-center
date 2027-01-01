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

## While the RV is moving (0.64.0)

No automation starts while the RV is moving, whatever its trigger, also not one that reacts to a leak or a critical alert. The alert itself still comes.

* Moving means 5 km/h (3 mph) or more by the router's GPS or the Starlink dish. Typed coordinates and a phone's position can't tell. The GPS is read every 30 seconds by default, so the pause begins up to about half a minute after driving off.
* Automations start again after the RV has stood still for 5 minutes. When the GPS is lost on the road (a tunnel), the pause stays, for up to an hour after the last moving position.
* What happened on the road is not caught up on: a hatch that opened, or a sunset, does nothing on arrival. The next change counts again.
* An automation that is running when the RV drives off is stopped. Lights and plugs that were off before it go off. Nothing is switched on, and its *Afterwards* is not done.
* Outlet schedules, and outlet timers that switch on, are skipped. A timer that switches off still runs.
* Alert rules below critical make their announcements, but don't switch anything or start scripts. Rules for critical alerts do everything.
* Anything a person taps (a light, a scene, an outlet) works as always.
* Home Assistant's own automations, such as the stair light schedule, are not RV Central's and are not paused.

*Settings › Location* has the switch and the minutes.

## Scenes

The *Scenes* tab edits the lighting scenes (also shown on the Lighting page and dashboard). Each light in a scene is on or off, with a brightness, and color lights can have a color (presets or any color) or a white temperature. A white temperature is kept within the light's own range. Scenes are stored in the Compass/lighting settings, so the older editor under Settings › Compass still works.

## API

`/api/automations` (GET, POST), `/api/automations/{id}` (PUT, DELETE), `/{id}/run`, `/{id}/stop`, `/evaluate`, `/options`, `/sun`; `PUT /api/compass/scenes`. Admin only.
