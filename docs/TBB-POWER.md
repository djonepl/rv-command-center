# TBB Power (solar charger and inverter)

The **TBB Power** module shows TBB power equipment from Home Assistant, through the custom **TBB Power v0.2.3** integration on Argus:

- the **SF100-50 MPPT solar charger**
- the **NH2000L-LV-BYP inverter** (2,000 W nominal)

It is monitoring only: nothing is ever sent to the devices or to Home Assistant.

It needs the **Home Assistant** module to be set up (address and token, see [HOME-ASSISTANT.md](HOME-ASSISTANT.md)). It uses that connection, and the token never leaves the server. Turn the module on or off under **Modules**. Turning it off hides the cards and page and stops its background work; its history and settings are kept.

## Where it shows

- **Solar charger** card on the dashboard and wall display: solar output, PV voltage, battery voltage, charging current (with a bar against the maximum charge current), internal temperature, status, communication age, and expandable communication diagnostics.
- **Inverter** card: AC input voltage and frequency, AC output voltage and frequency, battery voltage, nominal capacity, status, communication age and diagnostics. There is no AC output power or operating mode yet, because the integration does not provide them.
- **Solar & inverter** page (menu, `/tbb-power`; the old `/solar` address still works): a tab per device, Home Assistant connection and last successful update, ratings, diagnostics, history charts, and a table of every mapped entity with its value and status.

## Entities (Modules › TBB Power › Settings)

Each device has a display name, model, kind, an optional nominal capacity (from the nameplate, shown as a rating only) and one Home Assistant entity per measurement. Defaults:

| Device | Measurement | Entity suffix | Decimals |
|---|---|---|---:|
| Solar charger `sensor.basement_tbb_solar_charger_` | Solar output power | `output_power` | 0 |
| | PV voltage | `pv_voltage` | 1 |
| | Battery voltage | `battery_voltage` | 2 |
| | Battery charging current | `battery_charging_current` | 2 |
| | Internal temperature | `internal_temperature` | 1 |
| | Maximum charge current | `maximum_charge_current` | 0 |
| | Rated battery voltage | `rated_battery_voltage` | 0 |
| Inverter `sensor.basement_tbb_inverter_` | AC input voltage | `ac_input_voltage` | 1 |
| | AC input frequency | `ac_input_frequency` | 2 |
| | AC output voltage | `ac_output_voltage` | 1 |
| | AC output frequency | `ac_output_frequency` | 2 |
| | Battery voltage | `battery_voltage` | 2 |
| Both | Last successful communication | `last_successful_communication` | timestamp |
| | Signal strength at connection | `bluetooth_signal_strength_at_connection` | 0 |
| | Session uptime | `session_uptime` | h min s |
| | Reconnect cycles | `reconnect_cycles` | 0 |
| | Communication failures (total) | `communication_failures` | 0 |
| | Consecutive communication failures | `consecutive_communication_failures` | 0 |

Units always come from the entity's `unit_of_measurement` in Home Assistant. A measurement left empty is shown as *Not set up*. **Use TBB Power default entities** puts the ids above back. Upgrading from 0.9.0 adds the inverter and the diagnostic entities automatically and keeps any entity id you had already set.

## Status

The device status comes from the state of its **last successful communication** entity (the time of the last valid telemetry frame), not from when Home Assistant last saw a value change:

| Status | When |
|---|---|
| Online | communication within **15 s** (*Online: device communicated within*) and no consecutive failures |
| Degraded | communication 15 to 45 s ago, or consecutive communication failures above 0 |
| Stale | no valid communication for more than **45 s** (*Stale: no communication for*) |
| Offline | the communication timestamp is unavailable, unknown or not a time |
| HA disconnected | Home Assistant itself cannot be reached or is not set up |

- While the device communicates, a value that does not change is current. It is not marked stale.
- A measurement Home Assistant reports as unavailable or unknown is shown as *Unavailable* (a dash) on its own, even while the device is online. For example, the inverter's AC input with no shore power.
- When the device is stale, offline or Home Assistant is disconnected, the last values stay visible, dimmed and marked stale.
- Total communication failures and reconnect cycles are history for diagnostics. They never make a device offline.
- A device without a communication entity falls back to the report time of each reading (*Devices without a communication entity: stale after*, 60 s).

The Home Assistant module reads these entities every **5 seconds** (*Read live entities every*, on the Home Assistant module). The cards count the communication age up between reads.

## History

- A sample per device is stored every **60 s** while the device is online or degraded, and kept for **365 days**. Only current numeric readings are stored; missing ones stay gaps, never 0.
- On first start for a device the module imports the last 10 days from Home Assistant's history. **Import history from Home Assistant** on the page does the same on demand, once per device.
- Charts: every charted measurement of the device (solar: production, PV voltage, battery voltage, charging current; inverter: AC input and output voltage and frequency, battery voltage) for 6 h, 24 h, 7 d and 30 d.

## Future integration releases (for developers)

Device kinds live in `apps/api/rvcc/modules/tbb_power/devices.py`. A kind lists its measurements: label, decimals, role (`live`, `rating` or `diagnostic`), whether it is charted, and the value type (`number`, `text` or `timestamp`). When a later TBB Power release adds solar energy harvest, charging stage, inverter operating mode, shore power detection or more electrical measurements, add them there with their default entity suffix **once the integration really provides them**. Text values such as a charging stage or operating mode already work end to end. Settings, the API, history, the page and the settings screen follow automatically; the cards show the measurements they name, so add a line there for a new one. A new data migration (like `0008`) can add the new default entity ids to existing setups.

API (read-only, signed-in users): `GET /api/tbb/kinds`, `GET /api/tbb/current`, `GET /api/tbb/history?device=inverter&range=24h`. Admins: `POST /api/tbb/import-history`.
