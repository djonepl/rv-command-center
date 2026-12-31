# Home Assistant and propane

Home Assistant (the **Argus** VM on TrueNAS) is the hardware layer: it talks to Bluetooth, Zigbee, Matter and other devices. RV Command Center reads from it and handles the screens, alerts, history and RV logic. Reading uses GET requests. Since 0.11.0 the only thing it can send is a short allow-list of service calls (`light.turn_on`, `light.turn_off`, `switch.turn_on`, `switch.turn_off`), and only after the Compass Connect module has checked the request against its equipment settings. Since 0.14.0 admin-made alert actions can also flash or switch a light or switch and start a script (`script.turn_on` with `variables`); see Alerts in [CONTROL-CENTER.md](CONTROL-CENTER.md). Since 0.15.0 the Shopping lists module can read and change items on the Buy Me a Pie todo lists (`todo.*` item services and the `buymeapie.*` services) and the Security & Cameras module can ask a Blink camera for a snapshot (`blink.trigger_camera`) and read camera images through `/api/camera_proxy`; see [SHOPPING-AND-CAMERAS.md](SHOPPING-AND-CAMERAS.md). Since 0.17.0 the Announcements module can play a spoken text-to-speech message on a media player (`media_player.play_media` with `announce: true`, only a `media-source://tts/...` URL and a volume of 0–100); see [ANNOUNCEMENTS.md](ANNOUNCEMENTS.md). Since 0.33.0 that call may also play a clip from the Atlas renderer configured on the server, and no other address; see [ATLAS.md](ATLAS.md). Since 0.45.0 the Notifications module can send a message to phones with the Home Assistant app (`notify.mobile_app_*`, no phone commands); see [NOTIFICATIONS.md](NOTIFICATIONS.md). Since 0.62.0 it can start and cancel the timer that pauses the schedule of the stair lights (`timer.start`, `timer.cancel`). Nothing else can be switched or changed in Home Assistant (no arming or disarming). See [COMPASS.md](COMPASS.md).

## Set up the connection

1. In Home Assistant, sign in as the non-admin `rvcontrol` user, open the profile page, go to **Security** and create a **long-lived access token**. Copy it.
2. In RV Command Center, go to **Modules › Home Assistant › Settings**.
3. **Home Assistant address:** `http://10.100.0.20` (the default). Switch to `http://argus.home` later, once local DNS resolves it. Leave `/api` off the end.
4. Paste the token into **Long-lived access token** and click **Save settings**. The field shows `********` afterwards. To replace the token, type a new one over it.
5. Click **Test connection**. You should see something like *API running. Argus, version 2026.12.x, N entities visible to this user.*
6. Click **Discover entities**. The entity list below fills in, and you can search it by name or entity id and filter it by domain, device class and unit. Tap an entity id to copy it.

### How the token is protected

The token is stored on the RV server in the module's secret settings, apart from the other settings. The API never returns it (browsers only ever see `********`). It is not written to the logs, and it never appears in error messages. Browsers never talk to Home Assistant: the server reads Home Assistant and screens get the cached values.

### How data flows

- Every **30 seconds** (the *Read all of Home Assistant every* setting) the server reads all states with one `GET /api/states` request and keeps them in its own cache. Each request has a **5 second** timeout (also a setting), with one retry.
- After 3 failed reads in a row it waits longer between attempts, up to 5 minutes, and raises a **Home Assistant not reachable** alert. The alert clears by itself when reads work again.
- The settings panel shows the connection status, the last successful read, the last error, the entity count and the Home Assistant version.
- Live screens can also ask for a few entities to be read faster. Every **5 seconds** (the *Read live entities every* setting) the server reads just those entities, one `GET /api/states/<entity id>` each. The TBB solar charger and inverter use this. The full read and the fast read take turns writing the cache.
- **Live updates (0.11.0):** the server keeps one WebSocket open to Home Assistant (`ws://<address>/api/websocket`), authenticates with the same token and subscribes to `state_changed`. Changes, including a light switched at the wall, reach the cache and the screens in about a second. A non-admin user like `rvcontrol` is allowed to subscribe. While the WebSocket is up the 5 second read is skipped. The 30 second full read keeps running as a safety net. If the WebSocket drops, the server reconnects (5 s, then longer up to 2 minutes), does a full read to catch up, and polling covers the gap. Turn it off with the *Live updates over WebSocket* setting. The settings panel and the Compass page show whether updates are live or polled.
- Modules (propane, TBB Power, Compass Connect) read the cache and are told when it changes.

**Never sent:** commands for slide-outs, leveling, landing gear, stabilizers and awning motors. One guard in the server refuses them for every module ([AWNINGS.md](AWNINGS.md#what-rvcc-refuses)).

### Any Home Assistant sensor on the existing cards

The **Power** and **RV sensors** modules have a provider called `homeassistant`. With it selected, each item under **Control Center › Readings** reads the Home Assistant entity whose id is in its **Source key** field. Values are converted for the cards (°F to °C, kW to W, on/off to true/false). Use this for water tanks, temperatures, humidity, leak and door sensors as they get added to Home Assistant.

## Propane

The **Propane** module is the first module built on Home Assistant. Turn it on under **Modules** (it needs Home Assistant). It adds a **Propane** card to the dashboard and wall display and a **Propane** page.

### Tanks and entities (Modules › Propane › Settings)

Tanks are settings, not code. The defaults are this RV's two 30 lb vertical cylinders with Mopeka Pro Check sensors:

| | DRV Side Tank | PSG Side Tank |
| --- | --- | --- |
| Fill percentage | `sensor.drv_side_tank_percentage` | `sensor.psg_side_tank_percentage` |
| Liquid height | `sensor.basement_pro_check_5b05_tank_level` | `sensor.basement_pro_check_0d31_tank_level` |
| Temperature | `sensor.basement_pro_check_5b05_temperature` | `sensor.basement_pro_check_0d31_temperature` |
| Battery | `sensor.basement_pro_check_5b05_battery` | `sensor.basement_pro_check_0d31_battery` |
| Reading quality | `sensor.basement_pro_check_5b05_reading_quality` | `sensor.basement_pro_check_0d31_reading_quality` |

Each entity box suggests Home Assistant sensors as you type, and shows the entity's current value underneath (or *Not found*). **Check the two percentage helpers there once you have created them in Home Assistant.** Their ids above are the expected ones and may differ. You can add tanks (up to 8), remove them, and change names, location labels and capacities.

### Spare tanks without a sensor

A spare 20 lb tank is set up from the start. Rename it, add more (up to 8) or remove them under **Modules › Propane › Spare tanks**. On the Propane page, members set a spare to **Full**, **Partly used** or **Empty**. Until somebody does, it says *Not set*. A spare shows in words on the Propane card and in TV Mode, never as a percentage, and it is **not** counted in the combined total, the forecast or the alerts.

### Refills and prices

**Log a refill** on the Propane page (adults and admins) keeps the tank, date, total price, gallons, place and notes. Only the tank and date are required.

- The price per gallon needs both a price and gallons. The average uses only refills that have both.
- Logging a refill marks a spare as full, unless its state was changed after that date.
- When a sensor saw a tank rise to 50% or more in the last 30 days and no refill of that tank is logged within 2 days of it, the page offers **Add price** with the tank and date filled in and the gallons estimated from the rise.
- Logged refills are kept until someone deletes them, also when their tank is removed. They do not change the measured levels or the use figures.

### Where the numbers come from

- **Fill %** comes from Home Assistant's percentage template sensors, which are the source of truth for the calibration. If a tank has no usable percentage entity, the module calculates it from the liquid height with the same provisional formula, `clamp(height / 15 in × 100, 0, 100)`. The card and diagnostics say *calculated from height* when that happens. You can turn this fallback off, and the full height (15 in) is a setting.
- **Remaining pounds** = fill % × capacity. **Combined** = the sum of the tanks, as a percentage of the total rated capacity (60 lb). All pounds are marked as estimates.
- **Reading quality** is the quality of the ultrasonic measurement, not Bluetooth signal strength.
- **Freshness** uses the sensor's *last reported* time, which Home Assistant updates even when the value stays the same.

### Status and alerts

Colours: green is normal, amber is a warning, red is critical, and gray is offline, unavailable or unknown.

| Condition | Default | Setting |
| --- | --- | --- |
| Low propane | 20% | Low propane (%) |
| Critical propane | 10% | Critical propane (%) |
| Low sensor battery | 20% | Low sensor battery (%) |
| Critical sensor battery | 10% | Critical sensor battery (%) |
| Poor reading quality | below 50% | Poor reading quality below (%) |
| Stale sensor | 10 minutes without a report | Stale after (minutes) |
| Home Assistant polling | 30 seconds | Home Assistant module: Read all of Home Assistant every (seconds) |
| Live entities (solar charger) | 5 seconds | Home Assistant module: Read live entities every (seconds) |

- An unavailable sensor is **never** shown as an empty tank. The tank turns gray and keeps its last known reading, marked with its age.
- If a tank has never had a reading, the combined total says **Incomplete** and shows *at least* the known pounds. It never counts the missing tank as zero.
- Alerts go to the **Alerts** card and page. Each condition is raised once and stays until it clears. A small margin (2% for level and battery) stops sensor noise around a threshold from clearing it and raising it again. If a sensor drops out while a tank is low, the low alert stays rather than clearing. A move to a worse level (low to critical) notifies again. Once a tank has gone critical, that alert is held until the tank reads the refill level (*After a critical alert, alert again only once refilled to*, default 80 %): an empty tank's reading jumps around, and this stops it from clearing and re-announcing the alert. Since 0.26.1.

### History, use and days remaining

- A reading per tank is stored every **5 minutes** and kept for **400 days**, so the 30 and 90 day views work (Home Assistant itself keeps 10 days by default). On first start the module imports the last 10 days from Home Assistant's history. **Import history from Home Assistant** on the Propane page does the same on demand. It only fills the time before the first stored reading.
- The Propane page has charts for each tank's level, the combined level, estimated daily use, tank temperatures, sensor batteries and reading quality, for **24 h, 7 d, 30 d and 90 d**. Hover or touch a chart to read values. Tap a tank on the card to open the page for that tank.
- **Refills** are rises of 15% or more (a setting). They are listed, shown hatched on the daily-use chart, and left out of the use figures.
- Use is calculated from hourly medians, which smooth ultrasonic noise and short temperature swings. Each stretch between refills counts only its overall drop.
- **Days remaining** is shown only when there are at least 3 days of readings (a setting), the readings have few gaps, at least 1 lb has been used, and every tank has a reading. Otherwise the page says why there is no forecast yet.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Test connection: *rejected the access token (HTTP 401)* | Create a new long-lived token for `rvcontrol` and paste it again. |
| *not reachable* or *did not answer in time* | Is the Argus VM running? Can the RV server reach `10.100.0.20` on port 80? Try a longer timeout. |
| A propane measure shows *Not found* | Copy the right id from the entity list (Discover entities first). The `rvcontrol` user must be able to see the entity. |
| Tank shows *Stale* | The Mopeka sensor has not reported for 10 minutes. Check Bluetooth range and the sensor battery. |
