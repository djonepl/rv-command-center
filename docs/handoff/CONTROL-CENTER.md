# Application 1 — RV Control Center
Purpose: at-a-glance RV status, local monitoring and travel information. Home Assistant is an optional equipment integration layer, not the application's database or workflow engine.

| Module | Display / capabilities | Candidate integration |
|---|---|---|
| Location | GPS coordinates, city/state, stationary/moving, timezone, last fix | USB GNSS/gpsd or existing GPS |
| Weather | Temperature, forecast, wind/gusts, severe weather alerts, last refresh | Weather API, location module or manual location |
| Reservations | Current/next stay, site, arrival/departure, nights remaining, checkout countdown, hookups, notes | Local CRUD, optional CalDAV/Google Calendar |
| Network | Active WAN/ISP, failover, latency, loss, throughput, signal, data usage | Router-specific API/SNMP, Starlink adapter |
| Power | SOC, solar, AC input, consumption, inverter, generator, energy history | Victron GX local MQTT/Modbus TCP or HA |
| RV sensors | Configurable tanks, temperature, humidity, leak, door, equipment status | HA, ESPHome, MQTT, Zigbee |
| Alerts | Active alerts, severity, acknowledgment, history | Local rules, optional ntfy |
| Maintenance (later) | Service intervals, manuals, inventory | Local database |

Dashboard layout: header with operating mode and connectivity; location/weather; current reservation and next stop; internet status; power summary; tank bars; alerts; optional checklist progress card. Each card hidden if its module disabled. Settings page exposes enable/disable, provider selection, configuration, health and test connection. Support demo mode with explicit labels.

Telemetry contract: entity ID, source, value, unit, observed_at, received_at, quality, freshness threshold. Normalize units; retain raw source when useful. Active WAN must come from routing/failover status, not merely public IP lookup. Calendar events are not assumed to be reservations unless explicitly mapped. Store reservation timestamps with IANA timezone, calculate nights from local dates and countdown from actual checkout timestamp. Manual entry must work without calendar integration. Cache last successful external data and mark stale.

Safety: read-only adapters initially. No remote or automatic slide, awning, jack, propane or other physical actuation. Actual factory control interfaces and Victron/network hardware must be verified before implementation. Weather alerts are supplemental, not sole emergency warning system.
