# Control Center

The Control Center shows the RV's status at a glance: alerts, the current stay, power, tanks, climate, location, weather and internet. It only reads data and never operates equipment.

Until real integrations arrive (Phase 4), the values come from **simulators**. Every card says where its data comes from:

| Badge | Meaning |
| --- | --- |
| **Live** | A fresh reading from a real device or service. |
| **Demo** | A fresh value from the simulator. Not your RV. |
| **Stale · 12 min ago** | The last reading is older than expected. The old value is still shown, with its age. |
| **Offline** | The source reported a bad reading. No value is shown. |
| **Not set up** | Nothing provides this value, or its module is turned off. |

A missing value is never shown as zero, and alerts are never raised from stale or missing values.

## RV height, length and other specs (since 0.37.0)

The RV's height and length show at the top of the dashboard and the wall display. Tap them, or open **Equipment** in the menu, for the width, weights and tank sizes.

An admin can change every value with **Edit**. The first values are Grand Design's published figures for the 2027 Influence 3904BH. Measure the height to the highest point on the roof, enter it, and tick *I measured this height*: anything mounted on the roof and how the RV sits on the truck changes it. Sizes are rounded up, never down. The app does not check routes for low bridges.

## Connecting real devices

Each integration is a module with a **Provider** setting. It starts on *simulated*; switch it to the real device under **Modules**, fill in the address and password or key, then click **Test connection**. Everything is read-only: nothing on your devices is changed.

### Starlink (module "Starlink")

1. The RV server must be able to reach the dish at `192.168.100.1`. This works when the Starlink router is in **bypass mode** and plugged into the GL-X3000's WAN port. Check by opening http://192.168.100.1 from a laptop on the RV network.
2. In the Starlink app, open **Settings > Advanced > Debug data** and turn on **Allow access on local network** near the bottom. Without it, the dish does not share its GPS position (everything else still works).
3. Under **Modules > Starlink**, set **Provider** to *dish* and click **Test connection**. It reports the dish state, latency and whether GPS is shared.

The Starlink card shows the state (Connected, Searching, Obstructed…), download, upload and latency now, and a chart of the traffic through the dish over the last hour, 24 hours or 7 days, with the average and peak download, average latency, data used today (and in the last 7 days), obstruction percentage, the dish's power draw and dish alerts. **More dish details** shows uptime, ping drop, where the dish points, whether the signal is above the noise floor, GPS, hardware and firmware. Dish alerts also appear under Alerts.

The speeds are the traffic actually flowing through the dish (what the dish reports), not a speed test. Data used and power draw come from the dish's own 15-minute history and are counted from the first read after a restart. Charts keep 7 days.

### Internet and failover: GL.iNet GL-X3000 (module "Network / internet")

1. Under **Modules > Network / internet**, set **Provider** to *glinet*.
2. **Router address**: the address you open the router's admin page on, for example `http://192.168.8.1`.
3. **Username** `root` and the router's **admin password**. It is stored as a secret. RVCC only reads status, except when an admin changes the connection priority (below).
4. **Interface names** map the router's interfaces to names, in your failover priority order. The default `wan=Starlink, modem=Cellular, wwan=Wi-Fi repeater` means the Ethernet WAN (where Starlink is plugged in) is primary, then the 5G modem, then the repeater. With two SIMs, name each slot: `modem_0001_s1=AT&T, modem_0001_s2=T-Mobile`. Only one SIM is active at a time, and the card shows the carrier actually in use.
5. Click **Test connection**.

The order and the link in use follow the router's own Multi-WAN settings when it reports them (since 0.24.1): change the priority in the GL.iNet admin page and the card follows on the next poll. *Interface names* is only the fallback order.

Latency and loss for the connection in use come from a check this server runs on every poll (*Latency check* targets, default `1.1.1.1:443, 8.8.8.8:443`); "Down / up now" is the router's current client traffic. Both follow whichever link is in use, cellular included (since 0.25.0).

The Internet card then shows which connection is in use, a **Failover** badge when the backup is active, the carrier, network type and signal bars, and Starlink's latency and speed for the Starlink line. "Using backup internet" also appears under Alerts.

#### Internet page: priority and data used (since 0.26.0)

Open **Internet** in the menu (or tap the Internet card's title).

- **Connections** lists the links in the router's priority order. Admins can tap **Use first** to make a link the primary one, or reorder with ▲ ▼ and **Save order**. RVCC writes the order to the router's Multi-WAN (`kmwan.set_config`, the same call the GL.iNet admin page makes). The router restarts its multi-WAN service, which can pause the internet for a few seconds; the card updates within about 15 seconds. Turn this off with *Let admins change the connection priority* under Modules › Network. Every change is in the audit log.
  - In load balance mode there is no order to change.
  - Two SIMs in one modem are a single *Cellular* link to Multi-WAN, so the order can move Cellular as a whole but not put one SIM ahead of the other. Which SIM is used is the router's **Cellular › SIM switching** setting.
- **Data used** shows today, the last 7 days and the current billing cycle for each connection, and the total. Set the day your plans renew in *Data usage: billing cycle starts on day* and plan sizes in *Data usage: plan limits* (`AT&T=100, T-Mobile=50`, in GB, by connection name) to get a progress bar; above 80 % the dashboard card says so. A SIM with a data limit set on the router uses that limit when not listed.
- **Per day** stacks each connection's daily use for 7, 30 or 90 days.

How it is counted (since 0.27.3): every connected device's byte counter (`clients.get_list` `total_rx`/`total_tx`) is compared on each poll, and the growth is credited to the link in use; on cellular, to the SIM in use, so AT&T and T-Mobile get separate lines even with one *Cellular* line. If the router gives no totals, amounts are estimated from current speeds (marked *estimated*). Traffic of the router itself is left out, so carriers will show a little more, and hardware acceleration can make the router undercount. The router's per-SIM counter is no longer used: on the X3000 it did not move, so 0.26.0 counted nothing on cellular. Nothing is backfilled. The Starlink page keeps showing the dish's own numbers. **Show raw device data** includes `clients.get_list` so the counters can be checked.

If a value looks wrong, click **Show raw device data** in the module settings and send me the output. SIM, phone and MAC details are hidden from it.

### Wi-Fi: UniFi (module "Wi-Fi (UniFi)")

1. Choose how to sign in:
   - **API key** (UniFi Network 9.0 or later): create one under **Settings > Control Plane > Integrations**.
   - **Username and password** (works on every self-hosted controller, including the classic ones on port 8443): create a local admin with the **View Only** role under **Settings > Admins & Users** and use that account. Avoid an account with two-factor sign-in.
2. Under **Modules > Wi-Fi (UniFi)**, set **Provider** to *controller*, enter the **controller address** (for example `https://unifi.example.com:8443`), pick **Sign in with**, fill in the key or the username and password, and the **site** name (usually `default`). Leave certificate checking off for a self-signed controller.
3. Click **Test connection**.

The Wi-Fi card shows how many devices are connected and each access point's state and clients. An access point that goes offline raises an alert.

**Nearby devices.** Under the Wi-Fi settings, **Nearby devices** lists family phones and tablets by name and MAC address. Add them by MAC address, or open **Pick from devices on the Wi-Fi now** and tap **Add**. While a device is connected it shows as **Nearby** on the Wi-Fi card; after it leaves, it stays Nearby for the **Keep a device Nearby** minutes (phones drop off Wi-Fi while asleep), then shows when it was last seen. On iPhone and iPad, open the RV network in **Settings > Wi-Fi**, tap ⓘ and set **Private Wi-Fi Address** to **Off** (Android: **Privacy > Use device MAC**), or the address changes and the device is not recognised. MAC addresses are only shown to admins. Because the controller is off-site, Nearby needs the internet connection too. Your controller is off-site, so it is only reachable while the RV has internet; during an outage the card shows **Stale** with the last values.

### Location

Under **Modules > Location**, choose the **Provider**:

- **gpsd** (recommended with a GL-X3000): the router's built-in GPS, see below. If there is no fix yet, the last phone position is used.
- **starlink**: the dish's GPS, updated continuously, with "moving" detected from the change in position. If the dish has no GPS yet, the last phone position is used.
- **phone**: the position last sent with **Use this phone's location** on the Location card. Adults and admins see the button. Phones only share their position with HTTPS pages, so open the app at `https://control.home` for this.
- **manual**: coordinates typed into the settings.

#### Place name, time zone and map link

With internet, each new position is looked up once:

- **Place name**: the town and state (for example *Buda, TX*), or a campground or park when the position is inside one, plus the road and county. From [OpenStreetMap Nominatim](https://nominatim.org/).
- **Time zone, elevation, sunrise and sunset**: from [Open-Meteo](https://open-meteo.com/). The time zone follows the RV across zones; turn off **Set the time zone from the position** to always use the **Time zone** setting. Elevation comes from the GPS receiver when it reports one, otherwise from terrain data.
- **Map link**: **Open in Google Maps** on the Location card. **Map link opens** can switch it to Apple Maps or OpenStreetMap.

The answer is saved, and the next lookup only happens after the RV has moved **Look up again after moving** (1 km by default), at most once a minute. Offline, the card keeps the last place name while the RV is within about ten times that distance, shown as "Near …"; farther away it shows coordinates only, never a wrong town. A typed **Place name** always wins. Turn off **Look up place name, time zone and elevation online** to keep everything local. Only the coordinates are sent; the app identifies itself as "RV-Command-Center" with no personal details.

Starlink no longer offers "Allow access on local network" in every app version, so its GPS may not be available.

#### GPS from the GL-X3000

The X3000's 5G modem has a GNSS receiver that uses the regular cellular antennas, so no extra GPS hardware is needed. It is off by default and has no switch in the admin panel. Set it up once:

1. **Turn the receiver on.** In the router's admin page, open the cellular modem's **AT command** tool (under the modem/cellular settings) and send, one at a time:
   - `AT+QGPSCFG="autogps",1` (start GPS automatically after a reboot)
   - `AT+QGPS=1` (start it now; `+CME ERROR: 504` means it is already running)
2. **Install gpsd.** Under **Applications > Plug-ins**, install `gpsd` (and `gpsd-clients` if you want to check it).
3. **Point gpsd at the modem and let the LAN use it.** Connect with SSH (`ssh root@<router address>`, same password as the admin page) and run:
   ```sh
   uci set gpsd.core.device='/dev/mhi_LOOPBACK'
   uci set gpsd.core.listen_globally='1'
   uci set gpsd.core.enabled='1'
   uci commit gpsd
   /etc/init.d/gpsd enable
   /etc/init.d/gpsd restart
   ```
   Check with `gpspipe -w -n 5`. Lines with `"class":"TPV"` and `"mode":3` mean there is a position. The first fix can take a few minutes outdoors.
4. Under **Modules > Location**, set **Provider** to *gpsd*, **gpsd address** to `<router address>:2947`, and click **Test connection**.

gpsd only serves the LAN side of the router. The guides this is based on are on the [GL.iNet forum](https://forum.gl-inet.com/t/howto-gl-x3000-gps-configuration-guide/30260).

### Weather (module "Weather")

Under **Modules > Weather**, set **Provider** to *open_meteo* and click **Test connection**. Weather comes from [Open-Meteo](https://open-meteo.com/) (free, no account or key) for the RV's current position from the Location module, refreshed every 10 minutes: temperature, feels-like, humidity, wind direction, gusts, today's high and low, and the next three days.

- **US severe weather alerts** come from the National Weather Service ([weather.gov](https://www.weather.gov/documentation/services-web-api)) for the same position, and appear in a banner at the top of the Weather card ("No weather alerts" when there are none) and as Control Center alerts (Extreme and Severe are critical, Moderate a warning). Outside the US there are none. If weather.gov can't be reached, the last known alerts stay instead of silently disappearing.
- Without a position yet, it uses **Latitude/Longitude when there is no GPS position**.
- Offline, the last forecast stays on the card with its age, and the module health shows why.

### Example: this RV's settings

| Module | Setting | Value |
| --- | --- | --- |
| Network / internet | Router address | `http://10.100.0.254` |
| Network / internet | Interface names | `wan=Starlink, modem_0001_s1=AT&T, modem_0001_s2=T-Mobile, wwan=Wi-Fi repeater` (check the SIM slots under **Show raw device data**) |
| Location | gpsd address | `10.100.0.254:2947` |
| Location | Map link opens | `google` |
| Weather | Provider | `open_meteo` |
| Wi-Fi (UniFi) | Controller address | `https://control.ctswifi.com:8443` |
| Starlink | Dish address | `192.168.100.1:9200` (default) |

## Setting up equipment

Admins open **Control Center > Readings**. Nothing about your RV is built in: add only the tanks, batteries and sensors you have.

- **Add demo equipment** fills the list with a typical set (house battery, solar, shore power, four tanks, temperatures, a leak sensor and a door) so you can see the dashboard working. Edit or delete them freely.
- **Type** decides how the value is shown: tank, battery, power flow, voltage, temperature, humidity, leak sensor, door sensor, or status text.
- **Alert thresholds** are optional. Enter them in your display units (°F or °C, set under Modules > Control Center). For example, a black tank might warn at 75% and be critical at 90%; a fridge might warn at 41°F.
- **Source** is for later. When a real integration is added, it reads the value from this address (for example a Home Assistant entity id).
- Use the arrows to set the order equipment appears in on cards.

## Stays

**Stays** (in the main menu) holds campground reservations. Adults and admins can add, edit and cancel them; everyone can see them.

Check-in and check-out times are entered **in the campground's own time zone**, which you pick for each stay. Countdowns are then right even when the RV crosses a time zone on the way, or the server's clock is set to another zone. The dashboard card shows nights left and the check-out countdown during a stay, and the next stay otherwise.

Each stay can also have **coordinates**, so it shows on the trip map as a planned stop. Click **Find on map** to look up the campground's address or name (OpenStreetMap, needs the internet), or type the latitude and longitude.

## Trips: places stayed and the travel map

**Trips** (in the main menu, module "Trips") keeps a log of every place the RV has stayed and draws it on a map with the routes between them. The **Trip map** card shows the same map on the dashboard and the wall tablet.

How places are logged, from the GPS position (module "Location"):

- When the RV has been parked in one spot for **2 hours** (setting "Count as a stop after parked for"), that spot becomes a place. Its arrival time is when the RV stopped, and its name is the place name from the Location card.
- When the RV moves more than **1 km** away (setting "Stop ends after moving away"), the place gets its departure time. Coming back within 6 hours (for example after a trip to the dump station) reopens the same place rather than adding a second one.
- A place within **1 mile** of a reservation under **Stays** (setting "Use a stay's name within"), on matching dates, shares its name. See below.
- While driving, a route point is saved every **0.5 km** (setting "Route: save a point every"). These points draw the route you actually drove. They are rough on purpose: they follow the road closely enough for a map, but are not turn-by-turn.
- Only real GPS positions are logged. The demo location is never added to your history.

Routes between places use the saved route points. Where there are none (places added by hand, or before this feature was installed), the map draws a dotted straight line. Set "Draw routes as" to *straight* for straight lines everywhere. Upcoming reservations with coordinates are drawn as a dashed yellow **planned** route from where the RV is now.

Adults and admins can **add past places by hand** (find them by name, use the RV's current position, or type coordinates), and rename, add notes to, or delete any place. Admins can add a few **demo places** to try the map, and remove them again with one button.

### Weather along the route on a travel day

Since 0.57.0. On the day of a trip, RVCC works out the drive from the RV's position to the next stay and shows the weather along it at the top of **Trips**, and in short on the **Trip map** card.

It needs a real GPS position, a next stay with a place on the map, and the Weather module set to *open_meteo*. Nothing else has to be set up.

- **Which day:** the arrival day of the next stay, the day you leave the current stay for one that starts within two days, or any time you are on the road to it. For a trip in the coming week, **Check the route weather now** shows it earlier.
- **Leaving time:** the check-out time of the current stay, otherwise 10:00. Change it under *Leaving at*. Once that time has passed it counts from now, and on the road from where the RV is.
- **When you pass each place:** driving time at up to 65 mph, plus a 15-minute break after every 2 hours. Both are settings. Traffic and fuel stops are not known.
- **What is pointed out:** gusts from 30 mph (serious from 40), and whether they come from the side; thunderstorms, freezing rain, snow, heavy rain, fog; and official US weather alerts that apply where and when you pass. These limits are a help, not a statement that less wind is harmless.
- **The message:** one in the morning from 7:00 (or an hour before leaving, if that is earlier), another only when something worse shows up. It goes through **Notifications**, category *Weather warnings*. With the default levels, phones only get it when something stands out.

The report is renewed every 30 minutes. Without internet the last one stays, with its age.

**The route** comes from the public [Valhalla](https://valhalla.github.io/valhalla/) server of FOSSGIS, with OpenStreetMap data. It is asked for a truck route with the height and width from *Equipment*, so it avoids low bridges and weight limits that are on that map. Many are missing there. Follow the signs and your RV navigation, not this line. When there is no such route the report says that it shows a car route.

What is sent: the RV's position, the stay's position and the RV's size to the route server; places along the route to Open-Meteo, the National Weather Service and Nominatim. No names. Turn it off with **Travel day: weather along the route to the next stay**, or enter your own server under **Route server**.

### One name for a place and its stay

A place and a stay belong together when they are within a mile and the RV arrived during the stay (or the evening before), or slept there on one of its nights. The departure day does not count, so on moving day the new place never gets the name of the campground you just left.

- The place takes the stay's name and shows **Synced with Stays**. The stay shows when the RV really arrived.
- It does not matter which came first: adding, renaming or cancelling a stay updates the place at once. After cancelling, the place gets its earlier name back.
- Renaming the place in Trips also renames the stay. Turn off **Same name as the stay** while editing the place to keep a separate name.
- A stay **without a map location** can only be matched by its dates. It names one place at most (the one with the most nights) and never replaces a name you typed. Add its location with **Find on map**.

### The map

The map uses **OpenStreetMap** tiles by default, which are free and need no API key. You can use any tile server that has `{z}/{x}/{y}` URLs (setting "Map tiles URL", with its attribution). On dark screens and the wall tablet the map is darkened to match (setting "Darken the map").

Without internet, places and routes are always drawn because they come from the RV server. The map background only shows areas the browser has already loaded. Over HTTPS, the app keeps up to about 1,500 recently viewed map tiles for offline use.

Please keep within the [OpenStreetMap tile usage policy](https://operations.osmfoundation.org/policies/tiles/): a family's normal use is fine, but don't download areas in bulk.

## Alerts

Alerts are raised automatically from equipment thresholds, weather warnings, overdue maintenance (see [MAINTENANCE.md](MAINTENANCE.md)), propane levels and sensors, and a lost Home Assistant connection (see [HOME-ASSISTANT.md](HOME-ASSISTANT.md)), and clear themselves when the condition goes away. Tap **Seen** to acknowledge one; if it gets worse (warning to critical) it needs acknowledging again. **Control Center > Alerts** keeps the history.

While there are alerts nobody has seen, a small **N new** button sits at the top of every screen and the wall display (red for critical, amber for a warning). Tapping it opens the Alerts page and marks them all seen, and it fades away. A new or worse alert brings it back. The Alerts page has **Active**, **History** and, for admins, **Custom alerts & actions**.

**Post an alert** (adults and admins): a note for everyone, such as "Propane delivery at 3 PM". It stays until someone taps **Clear**.

**Custom alerts & actions** (admins):

- **A sensor or switch…** raises your own alert while a Home Assistant entity is above or below a number, is or is not a state (`on`, `open`…), or is unavailable, optionally only after it has stayed that way for some minutes. It clears by itself when the condition goes away. An unavailable reading never counts as above or below.
- **Any other alert is raised** runs actions whenever any alert at a chosen level or worse is raised (optionally only from some modules). It doesn't raise anything itself.
- **Actions** run when the alert is raised: **Flash a light** (on and off a few times, then back the way it was), **Turn on** (with a brightness for lights) or **Turn off** a light or switch, or **Run a Home Assistant script**. The script gets `title`, `detail`, `severity`, `key` and `module` as variables, so it can announce the alert on a speaker or send a phone notification. Actions don't repeat within the cool-down time (10 minutes by default), and **Test actions** runs them now. The Home Assistant user needs permission to run the script. For spoken alerts with filters, quiet hours and reminders, use the Announcements module instead ([ANNOUNCEMENTS.md](ANNOUNCEMENTS.md)).

Weather alerts are supplemental. Never rely on them as your only severe weather warning.

## Your dashboard

**Customize** (next to Wall display, and on the wall display itself for adults and admins) lets each person hide cards, change their order and pick each card's width: **Normal** (one column), **Wide** (two columns) or **Full** (the whole row; the floorplan is full width by default). Hiding a card only takes it off that dashboard: the module keeps running and its page stays in the menu. Layouts are saved per account, so the wall tablet's account has its own.

The board is a grid of equal columns: up to four on a big screen or the tablet in landscape, two in portrait, one on a phone. Cards are packed in your order, each into the lowest free spot, and stretch down to meet the card below or the end of their row, so neighbouring cards always line up without ragged gaps. A full-width card starts a new row; a row with fewer cards than columns spreads them across the whole width (two cards on a four-column board become two halves). Cards with nothing to show (an equipment card with no equipment) take no space.

### On a phone

Phones get their own Floor Plan and Lighting tiles. Tablets (from an iPad mini up), computers, the wall display and TVs keep the normal ones.

- **Floor Plan** opens the plan over the whole screen, on its side. Pinch or double-tap to zoom, drag to move. Tap a light to switch it, hold it for brightness and color, tap anything else for details. The round arrow turns the plan the other way or upright; turning the phone starts again from the automatic direction. On Android the screen itself is turned. iPhones don't allow that, so there the plan is turned instead.
- **Layers** picks what the plan shows. Icons that would cover each other move apart, with a line to their true spot. Names and readings appear as you zoom in.
- **Lighting** starts with your favorite lights. Pick up to five and their order at the top of **Customize** on the phone. Until you do, it shows the first five lights of the dashboard.

Favorites and layers are saved per account, apart from the dashboard layout (`GET|PATCH /api/control-center/mobile`).

Televisions have their own interface at `/tv`, see [TV-MODE.md](TV-MODE.md).

## Wall tablet (kiosk)

`/kiosk` is the wall display: full screen, always dark, a large clock, and the dashboard cards in big type. It:

- dims between the hours set under **Modules > Control Center** (default 22:00 to 07:00). A tap brightens it for a minute.
- updates live, and reloads itself within about five minutes after a server update.
- stays signed in: sessions extend themselves while in use.
- keeps the screen awake where the browser allows it (over HTTPS).

Tap **Menu** to use the rest of the app (for example to tick off the checklist). If the device is marked as the wall display, it returns to the kiosk after a period without touches (default 120 seconds, configurable).

### Suggested setup with Fully Kiosk Browser

[Fully Kiosk Browser](https://www.fully-kiosk.com/) is an Android browser made for wall tablets. The free version covers the basics; the PLUS licence adds full kiosk lockdown, motion detection and scheduled sleep. Menu names below may differ slightly between versions.

1. **Create an account for the tablet.** Under **Users**, add a user such as `wall` with the role **member** (can tick checklist tasks and acknowledge alerts, cannot change settings). Use **viewer** if it should be look-only.
2. **Install Fully Kiosk Browser** from the Play Store and open it.
3. **Start URL** (Settings > Web Content Settings): `http://10.100.0.11:8088/kiosk`, or `https://control.home/kiosk` once the tablet trusts your local certificate (step 4, "Trust the CA on each device", under Hostnames and HTTPS in [DEPLOYMENT.md](DEPLOYMENT.md)). HTTPS also lets the app keep the screen awake by itself.
4. Load the page once, sign in as `wall`, then go to **Account** and tick **This device is the wall display**. Return to the kiosk with **Wall display** on the Control Center page.
5. **Keep Screen On** (Settings > Device Management): on. Set the screen brightness to a comfortable daytime level; the app dims its own display at night.
6. **Reload on network reconnect** (Settings > Web Auto Reload): on, so the page recovers after Wi-Fi drops while the RV is moving.
7. **Optional, PLUS:** enable **Kiosk Mode** with a PIN so the tablet cannot leave the dashboard, and **Motion Detection** to wake the screen when someone walks past. A sleep schedule can turn the screen off completely overnight.
8. In Android settings, set the tablet to start Fully Kiosk Browser on boot and keep it charging. Consider the battery-protection or "charge to 85%" setting if the tablet offers one.
