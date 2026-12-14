# TBB Power (solar charger)

The **TBB Power** module shows TBB power equipment from Home Assistant. Today that is the **SF100-50 MPPT solar charger**, through the custom **TBB Power v0.1.0** integration on Argus. It is monitoring only: nothing is ever sent to the charger or to Home Assistant.

It needs the **Home Assistant** module to be set up (address and token, see [HOME-ASSISTANT.md](HOME-ASSISTANT.md)). It uses that connection; the token never leaves the server. Turn the module on or off under **Modules**. Turning it off hides the card and page and stops its background work; its history and settings are kept.

## Where it shows

- **Solar charger** card on the dashboard and wall display: solar output, PV voltage, battery voltage, charging current (with a bar against the maximum charge current), internal temperature, device status and how long ago it was updated.
- **Solar** page (menu): the card, the Home Assistant connection and last successful update, rated battery voltage and maximum charge current, history charts, and a table of every mapped entity with its state, status and report time.

## Entities (Modules › TBB Power › Settings)

Each device has a display name, model, kind and one Home Assistant entity per measurement. The solar charger is seeded with:

| Measurement | Entity | Shown with |
|---|---|---|
| Solar output power | `sensor.basement_tbb_solar_charger_output_power` | 0 decimals |
| PV voltage | `sensor.basement_tbb_solar_charger_pv_voltage` | 1 decimal |
| Battery voltage | `sensor.basement_tbb_solar_charger_battery_voltage` | 2 decimals |
| Battery charging current | `sensor.basement_tbb_solar_charger_battery_charging_current` | 2 decimals |
| Internal temperature | `sensor.basement_tbb_solar_charger_internal_temperature` | 1 decimal |
| Maximum charge current | `sensor.basement_tbb_solar_charger_maximum_charge_current` | as reported |
| Rated battery voltage | `sensor.basement_tbb_solar_charger_rated_battery_voltage` | as reported |

Units always come from the entity's `unit_of_measurement` in Home Assistant. A measurement left empty is shown as *Not set up*. **Use TBB Power default entities** puts the ids above back.

## Updates and status

- The Home Assistant module reads these entities every **5 seconds** (*Read live entities every*, on the Home Assistant module). Screens update as soon as a value changes.
- Each measurement is **OK**, **Stale** (no report for 60 s, *Stale after*), **Unavailable** (Home Assistant says unavailable or unknown, or the state is not a number), **Not found** (Home Assistant has no such entity) or **Not set up**.
- A stale value is still shown, dimmed. An unavailable one is a dash. Nothing is ever shown or stored as 0 in place of a missing reading.
- The device is **Online**, **Some readings missing**, **Stale**, **Offline** (no live reading at all) or **Disconnected** (Home Assistant not reachable or not set up). When disconnected, the card says when the last successful update was.
- Rated battery voltage and maximum charge current are ratings: they do not go stale.

## History

- A sample is stored every **60 s** (*History: store a sample every*) and kept for **365 days**, so charts go back further than Home Assistant's 10 days. Only current readings are stored; gaps stay gaps.
- On first start the module imports the last 10 days from Home Assistant's history. **Import history from Home Assistant** on the Solar page does the same on demand. It only fills the time before the first stored sample, and only once per device.
- Charts: solar production, PV voltage, battery voltage and charging current, for 6 h, 24 h, 7 d and 30 d (averaged into about 240 points).

## Adding other TBB devices (for developers)

Device kinds live in `apps/api/rvcc/modules/tbb_power/devices.py`. A kind lists its measurements (label, decimals, live or rating, charted or not). To add the **NH2000L-LV-BYP inverter**, or new solar charger measurements such as daily energy, charging stage or charger status, add them there **once the integration really provides the entities**. Settings, the API, history and the settings screen follow automatically; the web app needs a card or page section for a new kind. Non-numeric measurements (such as a charging stage) will need a text value next to the numeric one.

API (read-only, signed-in users): `GET /api/tbb/kinds`, `GET /api/tbb/current`, `GET /api/tbb/history?device=solar&range=24h`. Admins: `POST /api/tbb/import-history`.
