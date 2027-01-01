# Changelog

All notable changes are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- `integrations/onecontrol`: patch for the OneControl integration on Argus, with installation, rollback and a validation checklist. It only watches the motors and checks the identity of the awnings, and sends no motor command. Revision rvcc5 corrects the STOP confirmation for a later build and the configuration check before installing. Revision rvcc6 records the identities of this RV and waits for its real reporting rate. Revision rvcc7 reports an unacknowledged STOP after a fixed time, however slow Bluetooth is, and keeps sending it until it is confirmed. Revision rvcc8 adds the measurements with the factory switches and ends a hold that no report confirms. Revision rvcc9 no longer waits for answers to movement commands, which the gateway does not give while a motor runs. RVCC itself does not change. Revision rvcc10 records motor reports as received, with voltage and rest time, to find out whether they carry the motor current. Revision rvcc11 keeps each longer silence of the gateway with motor and direction, and gives the awning sensors their last runs. Revision rvcc12 records each motor report once and counts repeated messages, which came after lost connections.

## [0.64.0] - 2027-01-01
Automations pause while the RV is moving. Set-up: nothing when Location uses the router's GPS or Starlink. No migration.

### Added
- **No automation runs while the RV is moving**, whatever its trigger, and *Try it* says so too. They start again after 5 minutes of standing still, so a red light changes nothing. What was missed on the road is not caught up on.
- An automation that is running when the RV drives off is stopped: lights and plugs it had switched on go off, and its *Afterwards* is not done.
- Outlet schedules and timers that switch on are skipped on the road. A timer that switches off still runs.
- Alert rules below critical don't switch lights or plugs or start scripts on the road. Alerts themselves, spoken messages, and everything for critical alerts keep working.
- *Automations* says when they are paused, and when RVCC can't tell whether the RV is moving. *Settings › Location* turns the pause off or changes the 5 minutes.

## [0.63.1] - 2026-12-31
No migration.

### Fixed
- **Light dialog on the floor plan** (stair lights and color lights): the On/Off button no longer touches the close button above it.

## [0.63.0] - 2026-12-31
RV tires on the Equipment page. No migration.

### Added
- **Tires** on *Equipment › RV*: manufacturer, model, size, load range and index, speed rating, maximum load, cold pressures, number of tires and wheel diameter. Admins change them with *Edit*. The recommended pressure says *Pending verification* until somebody ticks that it was verified.

### Documentation
- [docs/TPMS.md](docs/TPMS.md): what is known about reading live tire pressures from the Tire Linc PRO, and a read-only check for Argus. RVCC does not show live tire pressures yet.

## [0.62.0] - 2026-12-31
The stair lights, in Lighting and for Atlas. Set-up: nothing when `light.stair_lights`, its three lights and `timer.stair_manual` exist in Home Assistant. Place them on the plan with *Lighting › Place icons*. See [docs/COMPASS.md](docs/COMPASS.md#stair-lights-0620). Migration 0043.

### Added
- **Stair Lights:** one light with a picture of the stairs, a switch and slider for all steps, and one for the top, middle and bottom step each. On the Lighting page, the dashboard, the phone list, the floor plan and the TV.
- The schedule stays in Home Assistant. RVCC shows whether it is active or overridden, with the time left. It starts the one-hour timer before every change it sends, and **Resume Automatic Schedule** cancels it. When the timer can't start, the light is not changed.
- Never above 50%, whoever sends the command: a person, a scene, an automation, an alert rule or Atlas. Switching on always names a brightness, so Home Assistant can't bring back an earlier, brighter one.
- **Atlas switches and dims the stair lights** and resumes the schedule: "Dim the stairs to 10 percent", "Turn off the bottom step". Only for people who may control them in the app. He still operates nothing else, and changes nothing when a request is unclear, for later, or also names other equipment.

### Changed
- The migration merges lights that were already added for the same Home Assistant entities. Separate entries for single steps go, also from scenes. An automation that used one needs the Stair Lights instead.

## [0.61.0] - 2026-12-31
Motor load of the awnings. Set-up: install rvcc11 of the OneControl test copy on Argus, see [integrations/onecontrol](integrations/onecontrol/README.md). Migration 0044. Still monitoring only.

### Added
- *Awnings › Motor load*: load and voltage of every run as graphs, with direction, compared with the run before. It shows whether the load rose at the end, and which runs were interrupted.
- The usual load lately against earlier runs, for maintenance. No alert, and no effect on the position.

## [0.60.0] - 2026-12-31
Awning calibration tells the first run after a rest from repeated ones. Set-up: open *Compare measurements* for each awning and press *Use … for the estimate* where it is offered. No migration, nothing is deleted. Still monitoring only.

### Added
- *Compare measurements* shows how long the motor had rested before each run, and how much longer first runs took.

### Changed
- A first run that differs by more than 5% from the repeated ones is kept apart instead of making the calibration *inconsistent*. The stated error covers the difference.
- First runs are compared with first runs before RVCC speaks of a slower motor.

## [0.59.0] - 2026-12-31
Awnings that run slower or faster than calibrated, after a day on which all four movements took 10 to 12% longer. Set-up: calibrate both awnings again, with two cycles each, see [docs/AWNINGS.md](docs/AWNINGS.md#when-the-motor-gets-slower-or-faster). No migration. Still monitoring only.

### Added
- RVCC compares every movement over the whole travel with the calibration. Two in a row that differ by 5% or more in the same way are shown as a change of speed, with the runs under *Compare measurements*.
- *Use only this calibration*: a calibration with two alike cycles can take the place of the earlier measurements. Those stay, and can be counted again.
- Travel times used so far say how much each differs from the one before.

### Changed
- While the motor still retracts at an estimated 0%, RVCC and Atlas say *Still retracting* and show no number. The awning is not drawn as retracted.
- The stated error of the estimate grows with the difference between recent full runs and the calibration.
- After a slow motor has stopped at an estimated 0%, it says *May not be fully retracted*, and wind warnings ask for a look.

### Fixed
- A new calibration after a change of speed was left out as an outlier, because the earlier ones outnumbered it.

## [0.57.0] - 2026-12-31
Weather along the route on travel days. Set-up: nothing new when the RV has a GPS position and Weather uses Open-Meteo, see [docs/CONTROL-CENTER.md](docs/CONTROL-CENTER.md#weather-along-the-route-on-a-travel-day). No migration.

### Added
- **Route weather:** on the day of a trip RVCC looks up the driving route from the RV to the next stay and shows the forecast for places along it, each at the time you are expected to pass: temperature, rain, gusts and whether they come from the side. Gusts, storms, ice, snow, heavy rain, fog and official US alerts on the way stand out at the top. It is renewed every 30 minutes, also while driving.
- It is on the Trips page, and in short on the Trip map card on the travel day. The leaving time is the check-out time and can be changed. For a trip in the coming week, look at it with a button.
- One message in the morning of a travel day, and another only if it gets worse. *Trips* settings turn it off.
- Atlas answers "What's the weather on the route?".
- The route is chosen for the RV's height and width from *Equipment*, from OpenStreetMap data. It does not replace RV navigation or signs.

### Changed
- The planned line on the trip map follows the road on the travel day.

## [0.55.0] - 2026-12-31
Awnings: how far off an estimated position may be, and how good the estimates were. Monitoring only, nothing here can move an awning. No migration.

### Added
- **Possible error** next to every estimated position. It grows with each push and with the distance, for extending and retracting separately, until somebody looks. When the awning may already be in, RVCC says so and asks for a look. It never calls an awning retracted by itself.
- **How good the estimate is** under *Awnings › Compare measurements*: every confirmation against the estimate, over time and by direction, also from the history so far. It widens the stated error when the awning proves less predictable, and says when the travel looks uneven.
- The history shows what the estimate was when somebody confirmed a position.

### Changed
- An estimate that may be off by more than 25 points counts as uncertain, also before 12 movements.
- *Partly extended* starts at 50% in the confirmation, no longer at the estimate, so that it does not suggest the answer.

### Documentation
- Awnings: what is confirmed about this RV's motor gateway, what is still unknown, and that faults are only tested with a lamp in place of the motor.

### Fixed
- A notification test depended on today's date and failed from December 31, 2026. The app itself is not affected.

## [0.54.0] - 2026-12-30
Household presence: Atlas knows when nobody is home. Also a look around after you leave, a welcome when you are back, and Pet Mode. Set-up: [docs/PRESENCE.md](docs/PRESENCE.md).

### Added
- **Household presence:** a page, a dashboard card and *Settings › Presence*. Choose whose phones count (enabled, optional, several per person). RVCC decides from the access points and the router lists it reads already, handles private Wi-Fi addresses, and says *Not sure* when the monitoring doesn't work. Home or Away can be set by hand for a while. Everybody can keep their coming and going private.
- **After everyone has left** RVCC checks awnings, weather, water, leaks, doors, shore power, temperature and urgent alerts, and sends one message if something needs attention. *Check now* does the same before you go.
- **Welcome home** (off by default) with what happened meanwhile, once per return.
- **Pet Mode:** watches temperature, shore power, inverter, battery and optionally the air conditioner, with alerts that repeat and escalate. It does not replace an independent temperature alarm.
- Notification categories *Pet Mode*, *Checks after everyone has left* and *Welcome home*.
- Migration 0042: new tables only.

### Changed
- Once a phone is set up under *Settings › Presence*, the speakers only say critical alerts while everyone is away or RVCC is not sure. Phones then also get information, unless somebody chose a level for that category. Without a phone nothing changes.

## [0.53.0] - 2026-12-30
Equipment: the truck, truck and RV hitched together, and scale weighings. Set-up: [docs/EQUIPMENT.md](docs/EQUIPMENT.md).

### Added
- **Equipment** replaces *RV info* in the menu, with four tabs. The RV tab has everything RV info had, plus the RV's axle rating.
- **Truck:** specifications, ratings, hitch, tires and a photo. Nothing is assumed: what nobody entered says "Not entered", and every number can say whether it comes from the label, a measurement or a brochure. VIN and plate are only shown to adults.
- **Combined Rig:** measured length and height when hitched, the weights of a weighing, and what is left of each rating. Missing information is named, never shown as 0, and RVCC never calls the rig safe.
- **Weight Records:** scale tickets with their weights, tank and fuel levels, notes and a photo or PDF, compared over time. Exceeded ratings are marked. The pin weight is only calculated when somebody confirms the same load in both weighings.
- **Truck in Maintenance:** its mileage, intervals, reminders and service log also show on the Truck tab. Services and vehicles in Maintenance can have **documents** (PDF or picture).
- **Atlas** answers questions about height, length, payload, weights, axle and other ratings, the last weighing, the weight of a full freshwater tank, and when a job such as the oil change is due.
- Migration 0041: new tables only.

### Changed
- The Control Center's *Equipment* tab, the list of dashboard readings, is now called **Readings**.
- Old links to `/rv-info` open Equipment.

### Fixed
- Dates in Atlas's written answers, such as "December 28th", no longer read "December 20eighth".

## [0.52.0] - 2026-12-30
Supervised awning controls, prepared and tried out with simulated awnings. **Real motors stay off:** RVCC has no code that could send them a command.

### Added
- **Awnings › Practice controls** (administrators): press and hold to retract the front or rear awning, a large STOP button, what the motor is doing, and the state of the connection. Everything on the page is simulated.
- **The server watches every press.** It stops the motor when it hears nothing from the button for 1.2 seconds, when contact to the motor is lost, or when the motor does not react or runs the wrong way. A press that has ended can never move anything again.
- **Practice failures:** a motor that does not react, a lost connection, and a motor that does not stop.
- **Command log** of every command, also refused ones, with who and how it ended. It is never deleted. Requests for a real awning are refused and logged.
- No migration.

## [0.51.0] - 2026-12-30
Awning calibration out of all sessions. Still monitoring only.

### Added
- **Awnings › Compare measurements:** every calibration measurement of an awning, side by side over all sessions, with the travel times used so far. Tick which ones count, or leave out a whole session. Nothing is deleted.
- **Outliers are flagged** for review, and so are runs that took more than one movement.
- **Calibration confidence and consistency** are shown apart from the confidence of the position.
- Migration 0040: one column each for the measurements and the travel times.

### Changed
- Travel times come from the measurements of **all sessions**: the median of three or more, the average of two. Uninterrupted runs count first, interrupted ones only when there are no others. A new calibration adds to the earlier ones.
- Travel times already in use stay until somebody presses **Use** on the new page.

## [0.50.0] - 2026-12-30
Awnings: where they are, wind warnings, and a look before travel. Monitoring only, RVCC cannot move them. Set-up: [docs/AWNINGS.md](docs/AWNINGS.md).

### Added
- **Awnings** page, dashboard card and Equipment entry for the front and rear awning: estimated extension, how sure that is, last movement, last look and history. Movements arrive live from Home Assistant, also very short ones and with no browser open.
- **Guided calibration** with a stopwatch, for each awning and direction. RVCC only watches the motor.
- **On the floor plan** the fabric extends from the RV as far as the awning is out, with its own layer on phones. An unknown position is a dashed outline.
- **Wind and storm warnings** while an awning may be out, from current wind, the forecast and official alerts, with your own limits. New notification category *Awnings and wind protection*, with Atlas's words, reminders and an all-clear. RVCC says so when it has no current weather.
- **Before travel** somebody has to confirm that both awnings are retracted. An estimate never counts.
- **Atlas** answers questions about the awnings, the wind, and whether you are ready to leave.
- Migration 0039: new tables only.

### Changed
- **The server refuses every command** to slide-outs, leveling, landing gear, stabilizers and awning motors, whoever asks: lights, outlets, scenes, automations, alert rules or scripts named after them. Alert rules and automations with them cannot be saved.

## [0.49.0] - 2026-12-30
Trips and Stays share one name.

### Added
- **Synced names:** a place in Trips within a mile of a stay, on matching dates, takes the stay's name. It follows when the stay is added, renamed or cancelled later, and renaming the place renames the stay. The distance is a setting of the Trips module.
- **Same name as the stay** switch when editing a place, to keep a separate name.
- Stay cards show when the RV really arrived and left, and ask for a map location when one is missing.

### Changed
- New look for **Trips** (where you are now, a timeline of places with the drives between them) and **Stays** (current stay on top with its nights, arrival dates at a glance). Past stays list the latest first.
- A stay now has to be within 1 mile instead of 5 km. Names already in the log are kept.

### Fixed
- On moving day a new place could take the name of the stay that ended that day, when that stay had no map location.

## [0.48.0] - 2026-12-30
Floor plan and lighting made for phones. Desktop, tablet, wall display and TV layouts do not change.

### Added
- **Floor Plan on phones** is a button that opens the plan full screen, lying on its side so it fills the long edge. Pinch, drag and double-tap to zoom, turn it by hand, and tap or hold markers as before. Markers no longer cover each other: icons at first, names and readings when you zoom in.
- **Layers** in the phone's floor plan: show or hide temperatures, lights, cameras, doors, leak sensors, tanks, propane and the rest. Remembered per person.
- **Favorite lights** on phones: up to five, picked and ordered under Customize. Migration 0038: one new column, nothing else changes.

### Changed
- **Lighting on phones** is a list with one light per row, a switch, and a sheet with brightness, color, white temperature and presets behind the three dots.
- On phones the Atlas button moves to the left while light switches are under it.

### Fixed
- The page could scroll slightly sideways on narrow phones.

## [0.46.1] - 2026-12-30

### Added
- **RVCC icon** in browser tabs and on the Home Screen (iPhone, iPad and Android). The Home Screen name is *RVCC*.

### Changed
- The old placeholder icon is gone. A shortcut added before this version may keep it until you add a new one.

## [0.46.0] - 2026-12-30
Water management: smart fills, freshwater left, more alerts.

### Added
- **Smart freshwater fill:** targets of 25 to 100%, your own percentage or gallons, a level entered by hand, time left and finishing time, pause, and changing the target while it runs. Migration 0037.
- **Fill messages** through Notifications: started, flowing, 75, 90 and 95% of the planned water, two minutes and one minute left, target reached. While water runs past the target a critical message repeats every 60 seconds until the flow stops. Marking it as seen does not end that.
- **Freshwater left:** estimated gallons, percent and days left, and the usual use per day from the tank.
- **Where it went:** city water used directly, tank fills and unclassified water, always adding up to the total. Water per place from Trips.
- **More alerts:** very high flow, water that keeps starting and stopping, a possible slow leak, contact lost while water ran, contact lost during a fill (critical), a counter that restarted or jumped, and out-of-date readings (off by default).
- **Meter diagnostics:** confirmed and estimated gallons, last confirmation, and a check of everything counted against the counter.

### Changed
- Water that runs past a fill's target is now a critical alert. It stays up until the water stops, also after *Finish fill*.
- The tank's capacity comes from RV info first, then from the tank's own settings.
- The setting *Announce the fill at (%)* is replaced by separate marks for progress and warnings.

## [0.45.0] - 2026-12-30
Atlas notifications. See [docs/NOTIFICATIONS.md](docs/NOTIFICATIONS.md).

### Added
- **Notifications on phones** through the Home Assistant app, for every alert and for messages from modules. Several people and phones, with their own categories and quiet hours.
- **Settings › Notifications**: people and phones, test buttons, categories, priorities, repeats, state of the connection, last accepted and last failed message.
- **Notifications** page: the history with what happened on each phone, speaker and screen, and everybody's own preferences.
- **Messages on the screen** in RVCC and on the wall display.
- Retries, repeats and outdated messages survive a restart. Without internet, warnings are said in the RV and sent to phones later if they are still true.
- Migration 0036: three new tables. No existing table changes.

### Changed
- Atlas uses the same words for an alert on phones and speakers, with digits on screens.
- Home Assistant may be asked to call `notify.mobile_app_*`, only with a title, a message and display options.

## [0.44.0] - 2026-12-30

### Added
- **Atlas for critical alerts.** A new switch, *Also for critical alerts and their reminders* (Modules › Announcements › Atlas Voice), lets Atlas say them too. They keep their plain words and still go first. If Atlas has no answer within 5 seconds, Piper says them. Off by default.

## [0.43.0] - 2026-12-29
Water usage, Phase 2: patterns and export.

### Added
- **Patterns** on the Water usage page: a heatmap by weekday and hour, today, this week and this month against the same point before, rolling 7- and 30-day averages, use by category, the highest day, and the average session.
- **Per person and day.** The number of people comes from Atlas's family list, or from a setting.
- **CSV export** of all sessions and days.

### Changed
- Averages leave out days on which the meter was not read for more than a tenth of the day.

## [0.42.0] - 2026-12-29
Water usage, Phase 2: alerts and Atlas.

### Added
- **Water alerts** through the existing alerts, each with its own switch and limits (Modules › Water meter): running for 10 minutes, still running after 20 (critical), running at night for 3 minutes, more than 20 gallons in one go, more than 75 gallons in a day, 50% above the average day, battery at 20%, meter disconnected for 15 minutes, and a freshwater tank that reached its target while water still runs. Migration 0035.
- **Pause** alerts about water use for 1 hour, 4 hours or a day from the Water usage page.
- **Atlas** has words for all of them, says once when a fill reaches 75%, and says when it is complete. He can address somebody by name if you enter one.

### Changed
- Usage alerts are silent during a freshwater fill. Stale readings never raise one, and an alert stays up while contact with the meter is lost.
- Pressing *Start freshwater fill* right after finishing one by mistake continues it.
- Atlas's phrase library loads much faster after an update.

## [0.41.0] - 2026-12-29

### Added
- **Start freshwater fill** on the Water usage and Tanks pages: gallons added, tank level, flow, what is left to a target you choose, and the time left once the tank sensor has stepped. Finish or cancel it by hand; a forgotten fill ends after 30 minutes without water.
- RVCC suggests a fill when the freshwater level rises while water comes in. You confirm or dismiss it. Finished sessions can also be made a fill afterwards.
- Water used directly and water into the freshwater tank are shown apart. Together they are the total.
- **Water on every stay** (Stays page, also past ones): total, direct use, tank fills, average and highest day, sessions, longest session and peak flow. Stays that began before the meter are marked.

### Safety
- RVCC cannot stop the water. The tank sensor reports in thirds, so the page warns early that the tank may be full and never relies on the sensor alone.

### Upgrade notes
- Migration 0034 (one new table, new columns). The tank's capacity comes from its own settings, else from RV info, and can be set under **Modules › Water meter**.

## [0.40.0] - 2026-12-29

### Added
- Water sessions can be given a category (shower, kitchen, laundry and so on) and a note, also afterwards. Without a choice they are general usage.
- **Refresh** on the Water usage page reads Home Assistant again at once.
- Settings for gallons or liters, and for the number of decimals.

### Changed
- Sessions, days and flow show two decimals. The database keeps every digit.
- Running water is included in every total at once: today, month, year, lifetime, this stay and the graphs. The estimated part is named, and estimates are marked with ≈.
- A running session uses the meter's own session reading, checked against the flow. A finished session is checked against the counter, and a difference is shown.
- Short sessions now have an average flow, marked as approximate. When there is none, the session says why.

### Fixed
- Water could be shown twice for up to an hour when one counter update covered two sessions. Stored totals were not affected.

### Upgrade notes
- Migration 0033 (four new columns on water sessions). Existing history is kept. No new variables.

## [0.39.0] - 2026-12-29

### Added
- **Water usage**: the flow meter in the wet bay, through Home Assistant. Live flow, the current and last session, today, yesterday, 7 and 30 day averages, month, year, lifetime, this stay, and the meter's connection and battery. On the dashboard, the wall display, next to the holding tanks, and on the TVs. See [docs/WATER.md](docs/WATER.md).
- Graphs by hour, day, week and month, and a list of sessions with length and peak flow. History is kept in RVCC's own database.
- The Home Assistant entity for every reading can be changed under **Modules › Water meter**.

### How it counts
- Only the meter's cumulative counter adds gallons. Resets, battery changes, reconnections and restarts do not lose or double water, and unavailable is never counted as zero.
- Water that ran while the meter was out of contact is counted, without an invented session or time.
- Holding tanks work as before. Water drawn from the freshwater tank is not counted again.

### Upgrade notes
- Migration 0032 (six new tables). No new variables, containers or subscriptions. The module is on after the update; counting starts with the first reading.
- To undo: turn the module off, or follow *Going back* in [docs/WATER.md](docs/WATER.md).

## [0.38.1] - 2026-12-29

### Fixed
- **Settings › Atlas › Talk to Atlas** was a blank screen when Atlas's settings had last been saved before 0.38.0. Settings pages now always get every setting, with the default for those a newer version added.
- A mistake in one page no longer empties the whole screen. The page says that it could not be shown, and the menu keeps working.

## [0.38.0] - 2026-12-29

### Added
- **Talk to Atlas**: a microphone button on every page. Tap, ask in English or Polish, and Atlas answers from live readings, in his voice, on this device or on a speaker. Follow-ups such as "And the bunkroom?" work, and questions can be typed. See [docs/ATLAS.md](docs/ATLAS.md).
- He knows tanks, propane, battery, shore power, temperatures, humidity, weather, doors, leaks, alerts, lights, internet, location, stays and maintenance, and gives a status report. Everything is worked out by built-in rules, without AI or the internet.
- **Settings › Atlas › Talk to Atlas**: state and speed of the speech recognition, language, who may use it, silence detection, playback, how long conversations are kept, and separate tests for microphone, recognition and voice.
- Family profiles can be linked to an account (**Signs in as**), so Atlas can greet that person by name.

### Safety
- Atlas can only look. Conversations have no way to operate equipment.
- Recordings are never stored, and questions are never logged. Conversations are forgotten after half an hour unless an admin chooses to keep them.
- Missing or old readings are said to be missing or old, never guessed.
- Critical alerts are unchanged.

### Upgrade notes
- Migration 0031 (one new table, one new column). No new variables are needed when Atlas's voice already works.
- Speech recognition needs the separate `atlas-stt` service and its token in `/opt/rvcc-secrets/atlas_stt_token`. Without it the button is gray and questions can be typed.
- The microphone needs HTTPS. The button is hidden on TVs and wall displays.

## [0.37.0] - 2026-12-28

### Added
- **RV height and length** at the top of the dashboard and the wall display. Tap them for the new **RV info** page with the width, weights, tank sizes, slideouts and sleeping capacity.
- Every value can be edited by an admin, on the page or under **Modules › RV info**. They start as Grand Design's published figures for the 2027 Influence 3904BH. The page says so until you tick that you measured the height yourself.

### Upgrade notes
- No migration and no new variables. To hide the height and length, turn off *Show height and length* in the RV info settings.

## [0.36.0] - 2026-12-28

### Added
- **Spare propane tanks without a sensor**, with a spare 20 lb tank to start. Set it to full, partly used or empty on the Propane page. It shows on the Propane card and in TV Mode. Spares are not counted in the total, the forecast or the alerts.
- **Refill log with prices** for every propane tank: date, total price, gallons, where and notes, with the price per gallon, the average and what was spent this year. Logging a refill of a spare marks it full.
- When a sensor sees a tank being refilled, the Propane page offers to add the price.
- Email reports list the refills logged in the period and what they cost.

### Upgrade notes
- Migration 0030 (two new tables). No new variables are needed. Rename the spare, add more or remove it under **Modules › Propane**.

## [0.35.0] - 2026-12-26

### Added
- **Atlas's personality**: on speakers with Atlas's voice, info alerts, warnings and cleared messages are said in Atlas's own words with current readings, instead of the technical alert text. Everything works without the internet. See [docs/ATLAS.md](docs/ATLAS.md).
- **Settings › Atlas**: intensity, humor, curiosity, enthusiasm, greetings, the announcement library (371 built-in phrases to edit, turn off, listen to or add to), family profiles, the voice, and a history of what Atlas chose to say and instead of what.
- **Family messages**: Dinner is ready, Time to leave, Bedtime and more under Announcements, for everybody or for some.
- **Optional phrase generation with OpenAI**, off by default: a $5 monthly budget reserved before every request, a daily limit, and approval by an admin before anything is spoken. OpenAI never gets readings, names, places or alert texts.
- Optional announcements for shore power and good morning, off by default.

### Safety
- Critical alerts and their reminders skip the personality, OpenAI and Atlas's voice. They keep their original words and Piper.
- Quiet hours, cool-downs and filters are unchanged. If choosing words fails or takes over 1.5 seconds, the original words are spoken.
- Phrases are text only: they can't operate equipment or change automations.

### Changed
- When Atlas's voice is not available, Piper says Atlas's words. The announcement history shows the original ones too.
- Messages people wrote (typed, in rules, automations and speaker templates) stay as written.

### Upgrade notes
- Migration 0029 (six new tables, three optional columns). No new variables are needed. Personality is on for speakers that already use Atlas for routine announcements; turn it off under Settings › Atlas.

## [0.34.0] - 2026-12-26

### Added
- **Gray tanks left open**: a switch per gray tank on the Tanks page for when you leave its valve open on full hookups. The tank shows **Left open** on the Tanks page, the dashboard and the TV. While it is on, "approaching full" is not raised, and dumps and fill times are not tracked, so the usual averages stay right. A full reading still raises its alert, because an open tank should never be full.
- The switch goes back to closed by itself at the check-out time of the stay, or when the RV leaves. The travel checklist's RV status and the email reports say when a tank is still marked open.

### Upgrade notes
- Migration 0028 (one new table). All tanks start as closed.

## [0.33.0] - 2026-12-26

### Added
- **Atlas voice**: announcements can be spoken with Atlas, our own offline voice, instead of Home Assistant's Piper. Choose the voice per speaker under **Modules > Announcements**. It is off until it is set up on the server and turned on. See [docs/ATLAS.md](docs/ATLAS.md).
- **Atlas Voice settings**: connection and renderer status, the last voice made (time, cache, last failure), a connection test that plays nothing, and a voice test with your own message.
- **Voice column in the announcement history**: which voice spoke, how long it took to make, whether it came from the cache, and why Piper stepped in.

### Safety
- Critical alerts and their reminders never use Atlas and never wait for it: they go to Home Assistant's text-to-speech straight away, also while Atlas is still generating another message.
- When Atlas is offline, busy, slow or answers something unexpected, Piper says the original message. Nothing is sent a second time once Home Assistant has been asked to play it.
- Atlas starts with messages typed by a person and tests. Info alerts, warnings and automations have their own switch, off by default.

### Changed
- "Say again" on a critical announcement keeps it critical (it was logged as info), so it is also spoken at once.

### Upgrade notes
- Migration 0027 adds five empty columns to the announcement history. Existing speakers keep Piper and their volume.
- The API container gets a new read-only folder mount, `/opt/rvcc-secrets` on the host. Docker creates it empty if it is missing, and nothing changes until you set up Atlas.

## [0.32.0] - 2026-12-25

### Added
- **Email reports** through your own Mailgun account: a weekly report (Monday 8:00 by default) and a report for each stay at check-out time on the day you leave. They cover internet use, solar energy, propane, tanks, temperatures, alerts, maintenance and the next stays. See [docs/EMAIL-REPORTS.md](docs/EMAIL-REPORTS.md).
- **Email reports page** for adults and admins: when the next reports go out, previews that send nothing, and the list of emails. Admins can send a report at once or send a failed one again.
- Sending is tried again for three days when there is no internet.

### Changed
- **Leak sensors and doors are grouped**: the "Leaks & doors" card on the dashboard and wall tablet lists the leak sensors together and the doors and hatches together, each under its own heading. The device list in Settings and the TV's Protection page keep them together too; on the TV, anything wet, offline or open still comes first.

### Upgrade notes
- Migration 0026 (two new tables). Nothing is sent until the Mailgun key, the sender and the recipients are entered under **Modules > Email reports**.

## [0.31.3] - 2026-12-23

### Fixed
- **Tank alerts no longer repeat when a tank sits between two sensor steps** (a black tank flipping between 1/3 and 2/3 was announced again and again). A raised tank alert now stays one alert until a dump or refill is recorded, the tank has read two steps better (2/3 to empty) for 10 minutes, or the lower reading has lasted 12 hours (3 hours for fresh water). Getting worse, such as 2/3 to full, is still announced.
- A tank sensor dropping out for a moment doesn't end and repeat its alert either.

### Upgrade notes
- No migration.

## [0.31.2] - 2026-12-22

### Fixed
- **Tanks page on phones**: the dump and refill list no longer runs off the side of the screen (which also shrank the whole page). The tank details and the event list are stacked rows, the gauges are centred, the log form fits, and "Empty" isn't shown twice under a gauge.
- **Dumps show up right away**: a dump or refill the sensor has just seen is listed at once as *Confirming*, with the time it will be recorded.
- **Dumps are recorded sooner**: a grey or black tank going from 2/3 or full to empty counts after 10 minutes of empty instead of the 20-minute setting. A tank that started filling again within 20 minutes of a dump was missed before; such dumps in the last 45 days are added on the first run.
- A dump logged by hand is not added a second time by detection within an hour of it.

### Upgrade notes
- No migration.

## [0.31.1] - 2026-12-22

### Changed
- **TV floorplan fills the screen**: 94% of the width instead of 59%, and a little taller. The picture is stretched to fit; markers keep their size, shape and place on it. An alert banner doesn't cover it. Only TV mode changes.

## [0.31.0] - 2026-12-22

### Added
- **TV mode** at `/tv`, with `/tv/living-room`, `/tv/bedroom` and `/tv/bunkroom` for each TV: Home with nine live tiles, Lights with rooms and scenes, an interactive floorplan, Climate, Utilities, Media, alerts, and detail pages for weather, power, tanks, propane, protection and internet. Everything works with a remote's arrows, OK and Back. See [docs/TV-MODE.md](docs/TV-MODE.md).
- **Ambient screen** after a time you choose per TV, with the clock, place, weather and main readings. Critical alerts appear on top of it. An optional folder of pictures on your own web server can change it by state and time of day (**Modules > Control Center > TV ambient pictures**).
- **Settings for each TV**: start screen, ambient delay, page rotation, room, edge margin, text size, light buttons and view only.

### Changed
- A screen that wakes from sleep reconnects at once when its live connection has died, instead of waiting for the next retry. This applies to the dashboard and the wall tablet too.

### Upgrade notes
- No migration and no new container or environment variable.

## [0.30.0] - 2026-12-21

### Added
- **Device status from the collector's `neighbor_presence` table**: Online = MAC-matched REACHABLE under 150 s; Recently active = nonzero traffic in the last 7 minutes; Offline only on a current FAILED entry; otherwise Unknown (STALE alone isn't offline). MAC-less FAILED entries are credited only to a device that currently holds the IP.
- **Edit alias, group and notes** right in the device list. Default groups (Personal, Computers, Gaming, Media, IoT, Security, Infrastructure, Guests) plus custom names; *Ungrouped* for the rest. Group filter next to Group by.
- Last activity (traffic) is shown separately from the last time the device was seen (identity observation).
- **Device list**: MAC vendor (local lookup), randomized MAC detection, notes, group by device / owner / category / group with totals, status filters, *hide zero usage*.
- **Connections tab**: history of connection changes (from, to, duration, reason, stay, automatic or manual) and the share of time each connection was in use. Recording starts with this version.
- **Overview**: live 15-minute download/upload graph, today's top 5 devices, connected devices, current stay, connection uptime and recent changes. The six health cards moved to Diagnostics; a compact monitoring line shows warnings only when something is wrong.
- **History periods**: last hour, 6 hours, 24 hours, this stay and last stay, with resolution that adapts to the period. Unmonitored time is shown as missing, not zero.
- **Plans**: monitored daily average, 7-day average, peak day, % of time in use, monthly cost and cost per GB (also for unlimited plans), usage entered from before monitoring began, and a billing time zone per provider.

### Fixed
- Projections and averages divide by monitored time, not calendar days, and say *insufficient history* until 24 hours are monitored. Partial cycles are flagged.
- The unusual-device alert's 14-day average counts only monitored days.
- History for periods of 2 days or less failed with a server error (number type mix-up in the speed series).

### Upgrade notes
- Migration 0025 adds presence fields, hourly monitoring coverage (backfilled from existing WAN samples), the connection history table and plan fields. No data is changed or removed. SQLite retention on the archive is still not enabled by RVCC.

## [0.29.1] - 2026-12-21

### Fixed
- **Archive retention is now safe.** The traffic import followed SQLite row ids, which `VACUUM` can renumber after the archive deletes old rows (the traffic table has no INTEGER PRIMARY KEY), so new records could be skipped. It now follows the interval time and re-reads a window before it (2 hours every run, 48 hours once an hour), so late rows are still picked up and repeats are skipped. Deleting or vacuuming the archive never deletes anything from RVCC, and an emptied or replaced archive doesn't stall the import.
- **Usage days follow the RV's time zone.** Days, months and billing cycles were in the server's `TZ` (UTC on Osiris). They now follow the zone from the Location module's GPS fix (or a fixed zone set under Modules › Network). When the RV crosses into another zone, the change applies from that hour on and past days keep their totals. The day of the change is an hour shorter or longer, so nothing is lost or counted twice. Days already built in UTC are rebuilt once in local time.
- **Diagnostics times** are shown in the RV's time zone, as the footer says. Before, they were in the viewing device's zone.

### Added
- **Archive diagnostics say what's wrong:** *Database missing*, *Permission denied* (also when the folder can't be searched, which used to look like a missing file), *SQLite connection failed*, or *stale* (readable, but the collector stopped writing). There's also a warning when `-wal`/`-shm` aren't readable. The *Network archive unavailable* alert clears after the next successful import.
- **Import status** on Diagnostics: last successful import, latest imported WAN sample and device interval, synchronization lag, record counts in RVCC next to the archive's, imported totals, and the time zone history.
- docs/NETWORK-USAGE.md: the permissions used on Osiris (folder `rx`, database and WAL files `r`, default ACL), and a section on archive retention.

### Upgrade notes
- Migration 0024 adds `net_usage_zones` and converts the traffic checkpoint (`traffic` rowid → `traffic_ts` interval time). Nothing is re-imported twice.
- Give uid 10001 read access to `traffic.sqlite-wal` and `traffic.sqlite-shm` too, with the default ACL (docs/NETWORK-USAGE.md step 2). Otherwise the newest rows wait for the collector's checkpoint.

## [0.29.0] - 2026-12-21

### Added
- **Network usage tracking** (Internet page, new tabs Overview / Usage history / Devices / Data plans / Diagnostics). RVCC now imports the existing **rvcc-archive** collector's SQLite read-only every 30 seconds into PostgreSQL. It never runs SSH, never holds the router key and never writes to the archive. See docs/NETWORK-USAGE.md.
  - **WAN usage** per connection (Starlink eth0, Cellular rmnet_mhi0) from cumulative counters: baseline first sample, reboots (boot id), counter resets, duplicates, out-of-order samples, glitches and 32-bit rollover handled without negative usage or spikes. LAN, guest and Tailscale are shown for information only and never counted.
  - **Usage history** for today, yesterday, 7 / 30 days, this and last month, billing cycle or a custom range: download, upload and total per connection, stacked daily chart (with a table view), throughput charts, provider comparison, CSV export.
  - **Devices**: per-device download/upload from BandwidthD interval totals (summed, never differenced, each interval stored once), identified by MAC with IP history so a reused IP never inherits old traffic. Sortable, searchable table, top consumers, detail view with daily history, IP history, rename, icon, category, owner, group, hide, merge and separate. Device numbers are labelled as estimates and never added to WAN totals.
  - **Data plans** for Starlink and Cellular: allowance or unlimited, cycle reset day, thresholds, cost and overage. Shows used, remaining, days left, daily average, projection and recommended daily use.
  - **Stays**: internet used per stay (Starlink, Cellular, combined, daily average, top devices) on past and current stays.
  - **Health**: six indicators (WAN collection, device collection, archive database, PostgreSQL sync, last import, latest traffic interval). If the archive is unreadable the history stays visible and is marked stale.
  - **Alerts**: plan thresholds (once per threshold per cycle), daily caps, unusual device use, collector offline, data stale, import failing. The existing failover alert can now be switched off.
  - **Retention** for RVCC's own copy: raw WAN samples 7 days, device intervals 30 days, hourly 12 months, daily forever.

### Upgrade notes
- Migration 0023 adds the usage tables.
- The stack now mounts `/opt/rvcc-archive/data` read-only into the API container at `/archive`. On SELinux hosts (AlmaLinux, Enforcing) set `RVCC_ARCHIVE_MOUNT_OPTS=ro,z`, and give uid 10001 read access to the directory (docs/NETWORK-USAGE.md, steps 2 and 3). Without the archive, everything else works and the Internet page says the archive is unavailable.
- The first import catches up on everything in the archive (about 5 minutes for 30 days).
- Tested with a generated 30-day archive and the real 10.100.0.137 sample (download 207,291,192 / upload 4,590,904 bytes), not yet against the live archive on Osiris.

## [0.28.0] - 2026-12-20

### Added
- **Automations** (new module, sidebar › Automations, admins): build your own rules in the app. *When* a sensor changes (a hatch opens, water is detected, a temperature goes above a value), at sunset or sunrise (with an offset), at a time of day or when an alert is raised; *only if* it's dark, it's daylight, it's between two times or a sensor is in a state; *do* turn lights on or off with brightness and color, flash a light (a number of times or until it ends, optionally in a color), run a scene, switch a plug, say something on the speakers, start a Home Assistant script or wait; *afterwards* (when the hatch closes, or after N minutes) put the lights back as they were, leave them, or run other actions. Sunset and sunrise come from the RV's own GPS position, worked out locally. *Try it* and *Stop* buttons, last result per automation. See docs/AUTOMATIONS.md.
- **Scenes with colors**: a new Scenes editor (Automations › Scenes) where color lights get a color (presets or any color) or a white temperature, next to on/off and brightness.

### Upgrade notes
- Migration 0022 adds the `automations` table. Existing scenes need no change.
- The Automations module is on by default and does nothing until you add an automation.
- Tested against a simulated Home Assistant only.

## [0.27.3] - 2026-12-20

### Fixed
- **Data used stayed empty while on cellular.** 0.26.0 waited for the router's per-SIM counter to grow and ignored device traffic on cellular, and on the GL-X3000 that counter did not move, so nothing was counted. Usage now always comes from the connected devices' traffic counters, credited to the link in use and, on cellular, to the SIM in use (AT&T or T-Mobile). Routers that give no byte totals get an estimate from current speeds, marked *estimated*. The Internet page says so if the router reports no device traffic at all.
- **Show raw device data** now includes `clients.get_list`, so the counters can be checked.

### Upgrade notes
- Counting starts after the update; the missed days cannot be filled in.

## [0.27.2] - 2026-12-19

### Changed
- **No automatic "left open" alert or announcement for doors and hatches.** The Outside Kitchen Hatch was raising (and speaking) an open alert by itself, again each time the sensor came back online. Smart devices now speak only water leaks by default; doors, hatches, offline sensors and batteries stay quiet unless the device is set to *Always* or a custom rule under Alerts › Rules uses *Say it on the speakers*. A left-open time can still be set per device (empty by default).
- Floor plan: temperature and humidity markers show the two values on two lines.

### Upgrade notes
- Migration 0021 clears any stored left-open time on smart devices.

## [0.27.1] - 2026-12-18

### Fixed
- **The red WATER LEAK DETECTED banner showed while every leak sensor read Dry.** It counted leak sensors instead of wet ones. It now shows only while a sensor reads wet (or went offline after reading wet).

## [0.27.0] - 2026-12-18

### Added
- **Smart devices module** (*Sensors*, *Device health*, Settings › Devices): temperature/humidity, water leak, door, window, hatch, compartment and refrigerator sensors from Home Assistant, any brand. Add device wizard with Home Assistant registry discovery and manual mapping; per-device thresholds, comfort, history (1h–30d, min/max/avg), events, battery, firmware (read only) and Identify. See docs/SMART-DEVICES.md.
- **Leak monitoring**: red banner on the dashboard and wall display while any sensor is wet, critical alert with Acknowledge, leak section on the Tanks page, spoken warning with repeats until acknowledged. A leak ends only on a dry reading.
- **Doors and hatches**: open time, left-open alert, Travel readiness (closed / open / unable to verify).
- **Floor plan**: markers for every smart device, + Add device from the plan, per-device marker size and style.
- **Color lights** in the lighting registry: color wheel, saturation, white temperature within the lamp's limits, fade, presets and favorites, colored bulb on the floor plan, power-on color temperature setting (0 = previous).
- **Custom alert rules can speak**: new action *Say it on the speakers* (speakers and message).
- Dashboard cards *Climate* and *Leaks & doors*.

### Upgrade notes
- Migration 0020 adds `smart_devices`, `smart_events`, `smart_samples`, seeds the five IKEA sensors and adds the desk lamp to the lighting registry (existing lights and placements are untouched).
- New sensors are not on the floor plan until placed with *Place icons*.
- Tested against a simulated Home Assistant only.

## [0.26.1] - 2026-12-18

### Fixed
- **An empty propane tank no longer alerts over and over.** With no liquid left, a Mopeka sensor's reading jumps around (0 %, then about 20 %, then 0 % again), which cleared the critical alert and raised it again, and announced it again. Now, once a tank has gone critical, RVCC keeps that one critical alert (acknowledged stays acknowledged, nothing is spoken again) until the tank reads **80 %** or more after a refill. Then it clears and the next drain alerts from the start (low, then critical). The alert's detail shows the latest reading.
- New setting under Modules › Propane: *After a critical alert, alert again only once refilled to (%)*, default 80. A freshly filled 30 lb cylinder holds about 80 % liquid, so set it a little below what your full tanks actually read.

### Upgrade notes
- No migration. If a tank's critical alert is open when you update, it is held from then on.

## [0.26.0] - 2026-12-18

### Added
- **Internet page** (menu › Internet, or tap the Internet card's title): every connection in the router's priority order, the data each one used, and a per-day chart.
- **Change the connection priority from RVCC** (admins): **Use first** makes a link the primary one, or reorder with ▲ ▼ and **Save order**. It writes the GL.iNet Multi-WAN order (`kmwan.set_config`, as the router's admin page does); the router restarts multi-WAN, which can pause the internet for a few seconds. Logged in the audit trail. Turn it off with *Let admins change the connection priority* under Modules › Network. Not offered in load balance mode. Two SIMs in one modem move together as Cellular; RVCC explains this instead of saving an order the router cannot follow.
- **Data used per connection and in total**: today, last 7 days and this billing cycle, with down/up where known. Cellular uses the router's per-SIM counter (`modem.get_traffic_config`), so AT&T and T-Mobile are counted separately even with one *Cellular* line. Other links get the growth of every device's traffic counter while they are in use. Kept hourly in the new `network_usage_hours` table (migration 0019).
- **Plan limits**: *Data usage: billing cycle starts on day* and *Data usage: plan limits* (`AT&T=100, T-Mobile=50`) under Modules › Network. A SIM data limit set on the router is used when not listed. The table shows a progress bar; the dashboard card warns from 80 %.
- Internet card: "Data used: today … · this cycle …" line.

### Changed
- The Internet card's "This month" (demo only) and per-SIM "GB used" are replaced by the data-used line.

### Upgrade notes
- Migration 0019 adds the usage table. Counting starts after the update; nothing is backfilled.
- Real-router answers for `modem.get_traffic_config` and `kmwan.set_config` are taken from GL.iNet's web UI and other open-source clients, not yet seen on this X3000. If numbers look off, send **Show raw device data**.

## [0.25.0] - 2026-12-18

### Added
- **Stats for every connection on the Internet card**, not only Starlink. Latency and loss come from a quick check this server makes on every poll (TCP connects to 1.1.1.1 and 8.8.8.8, port 443, three rounds), which the router sends out through whichever link is in use, so Cellular gets numbers too. Change or blank the targets in *Latency check* under Modules › Network. Starlink keeps the dish's own numbers when the dish answers.
- **Down / up now**: current traffic through the router, the sum of every connected device's rate from the GL.iNet client list (`clients.get_list`). It shows what the RV is using, not what the link could do. Turn it off with *show current down/up from the router's client traffic*.
- **Carrier in use**: the card shows the carrier and network type (for example "T-Mobile · 5G") under the connection name, and on each cellular line. The active SIM comes from the router's `current_sim_slot` or, on firmware 4.9+, from whichever `modem_0001_s1` / `_s2` interface is online. Naming each SIM as its own line (`modem_0001_s1=AT&T, modem_0001_s2=T-Mobile`) still works and shows each carrier.

### Changed
- Stats with no data are hidden instead of showing dashes.

## [0.24.1] - 2026-12-18

### Fixed
- **Internet card follows the router's own WAN priority.** When you move Cellular above Starlink in the GL.iNet admin page (Multi-WAN), the card now shows Cellular as **In use** and Starlink as **Standby** instead of always picking the first working link from *Interface names*. RVCC reads the router's multi-WAN settings (`kmwan.get_config`: failover/load balance and each link's priority) and health checks (`kmwan.get_status`), so a link the router says has no internet is shown as "No internet" and skipped. In load balancing mode every healthy link shows In use, with a **Load balancing** badge. The **Failover** badge and "Using backup internet" alert now mean "not on the router's top-priority link". If the router does not answer these calls, the *Interface names* order is used as before.

## [0.24.0] - 2026-12-16

### Added
- **One lighting system for every light**: lights from any Home Assistant integration (SONOFF relays over Matter, Zigbee bulbs, …) sit next to the Compass lights on the Lighting page, the dashboard card, the floorplan, room power buttons, scenes and **All lights off**, with the same tiles and icons. Adding a light needs no code change, rebuild or restart.
- **Master Bathroom Light**: the SONOFF MINI-D dry-contact relay behind the master bathroom wall switch (`switch.master_bathroom_master_bathroom_light`, Matter). Home Assistant calls it an outlet; RV Central treats it as an on/off light (bulb icon, no brightness slider). It follows the wall switch and Home Assistant, shows Unavailable when disconnected (commands are blocked then), and is placed on the floorplan in the master bathroom next to the master bedroom (drag it with **Place icons** if needed). It does not wait for the Compass gateway.
- **Settings › Lighting** (admins): the lighting registry. Every light has its entity, display name, room, manufacturer, model, integration, on/off or dimmable, icon, floorplan position, and switches for floorplan, lighting controls, dashboard card, All lights and enabled, plus display order. **Add a light from Home Assistant** lists discovered `light.*` entities as suggestions and `switch.*` entities only as possible lights: a switch becomes a light only after you confirm it (other switches run pumps, heaters and equipment). Entities already set up (in Compass or Smart Outlets) are marked so nothing is mapped twice. Edit or remove mappings at any time; removing also takes the light out of its scenes. API: `GET /api/compass/lighting/registry`, `GET /api/compass/lighting/discover`, `POST /api/compass/lighting/lights`, `PATCH`/`DELETE /api/compass/lighting/lights/{key}`.
- **Device details**: a light can show its firmware (`update.*`) and power-on behaviour (`select.*`) in settings, read-only. RV Central never installs firmware or changes relay configuration.

### Changed
- Commands use the service of the entity's own domain: `switch.turn_on/off` for `switch.*`, `light.turn_on/off` (with `brightness_pct` when dimmable) for `light.*`, whatever the light looks like in RV Central. An on/off light may now be a `light.*` or `switch.*` entity.
- **Room cards** on the Lighting page have a round power button aligned with the room name (amber while any light in the room is on) instead of the "Room on/off" text button.

- **Starlink "install pending"** is now an info notice titled "Starlink: firmware ready for update", with a line explaining that the dish installs it on its own (usually overnight, with a short reboot). Other dish alerts stay warnings.

### Fixed
- **Sonos popover on the floorplan**: the album art no longer covers the speaker name.

### Upgrade notes
- Migration 0018 marks the existing Compass lights as Compass hardware and adds the Master Bathroom Light. Names, rooms, positions, dimming and scenes are unchanged.

## [0.23.0] - 2026-12-16

### Changed
- **Dashboard and wall display layout**: cards now sit on a grid of equal columns (up to four on big screens and the tablet in landscape, two in portrait, one on phones) and are packed in your Customize order, each in the lowest free spot. Cards stretch down to meet their neighbours, so rows line up without the ragged holes the old masonry columns and Half rows left (for example Now Playing beside Starlink, Propane beside Holding tanks). A row with fewer cards than columns spreads them across the width, and empty cards take no space. The dashboard now uses up to 1680 px of a wide screen.
- **Card widths** in Customize are Normal (one column), **Wide** (two columns, replaces Half; saved Half cards become Wide) and Full.
- **Weather card**: drawn weather icons (sun, moon at night, clouds, rain, drizzle, snow, fog, thunder, wind) for current conditions and each forecast day, high/low, feels-like, wind with gusts, humidity and today's rain chance as small icon facts, and a five-day strip (was three). "No weather alerts" is a small line; real alerts still show as banners at the top.
- **Propane card**: one compact row per tank (small cylinder, location, fill bar, pounds and percent) and the total in one line with days left. Sensor battery, temperature and reading quality only appear when something needs attention; the full detail stays on the Propane page.

### Added
- **Sonos speakers on the floorplan**: place each speaker with Compass **Place icons** ("Speaker: …"). A playing speaker glows teal with pulsing rings and moving equalizer bars; tap it for the track and Play/Pause. Positions are saved with each speaker (`PUT /api/sonos/positions`, admin).

## [0.22.0] - 2026-12-16

### Added
- **Propane on the floorplan**: each propane tank (Propane module) can show its fill percent on the RV floorplan, like the holding tanks. Place them in Compass Connect's floorplan with **Place icons** (they are listed as "Propane: …"). Low and critical levels are coloured, and a last-known reading is shown dashed and dimmed, never as 0. Positions are stored with each tank in the Propane settings (`PUT /api/propane/positions`, admin).

### Changed
- **Easier-to-read floorplan values**: tank percentages are now white bold text on a dark pill with a light border and shadow, sized from the plan's width so they grow with the picture on the wall display. Light, camera and outlet icons get a dark halo so they stand out on a bright image.
- **Empty equipment cards are hidden**: the Tanks, Power and Climate & sensors cards (from the "RV sensors" and "Power" modules, fed by Control Center › Equipment) no longer show "No … set up yet" on the dashboard when nothing is configured; they come back once equipment is added.

## [0.21.0] - 2026-12-16

### Added
- **Sonos Now Playing card** (new module "Sonos", on by default, under RV systems & smart home): album artwork with rounded corners (music icon when there is none), song title, artist and playlist, the playback source with Spotify branding, the active speaker and the speakers grouped with it, an animated equalizer while playing, a progress bar with elapsed and remaining time, shuffle / previous / play-pause / next / repeat, mute and a 0–100% volume slider. Only controls the selected speaker supports (from `supported_features`) are enabled, and only for the control role (member by default).
- **Speaker selector**: Auto picks the playing speaker (a group's leader first); tapping a speaker, or using its controls, keeps it on the card until you tap Auto or leave the card alone for 15 minutes. Other speakers playing different music are listed under the player. A compact "Nothing playing" line when everything is idle.
- Only the speakers listed in Modules › Sonos are shown (default `media_player.kitchen_kitchen` Kitchen and `media_player.outside_outside` Outside), so TVs and other media players stay off the card.
- **Live without polling**: track changes come through the existing Home Assistant WebSocket feed; progress is counted forward in the browser from `media_position` and `media_position_updated_at` and freezes while paused. Volume and seek changes are debounced before they are sent.
- **Artwork proxy**: `entity_picture` is fetched by the server from Home Assistant's media player proxy and served at `/api/sonos/players/{entity}/artwork?v=…` (the address changes with the artwork). Neither the long-lived token nor the entity token reaches the browser.
- Reserved **Spotify account owner** setting (optional name shown next to Spotify). Accounts are not identified; `media_content_id` is never used for that.
- Home Assistant allow-list: `media_player.media_play_pause`, `media_next_track`, `media_previous_track`, `volume_set`, `volume_mute`, `shuffle_set`, `repeat_set` and `media_seek`, each for one player with checked values. Grouping, play_media (other than announcements), source selection and turning players off stay blocked, so announcements and Home Assistant automations are untouched.

## [0.20.0] - 2026-12-16

### Changed
- **Stays page cards**: each card lists Dates, Times, Site, Hookups, Address, Confirmation and Phone in labelled rows, so they line up from card to card; cards in a row are the same height with Edit and Cancel stay at the bottom. **Show past** dims the stays that are over (Edit only, no Cancel).
- **Hookups are switches**: Power, Water and Sewer on/off switches replace the comma-separated text box (amperage no longer matters). Existing stays are converted once: "30A"/"50A"/"electric" become Power, "full hookup" becomes all three, anything else is dropped (migration 0017). Cards show all three, with the missing ones struck through.
- **Find on map** handles exact addresses better: when the text as typed finds nothing, it retries without site/lot numbers, as a structured street/city/state/ZIP address, without the ZIP, on the street without the house number, and finally the town (one request a second, at most seven). Results from the street or town fallback say so, so you can fine-tune the coordinates.
- **Dashboard Stay card**: the "≈ … away" distance sits on its own line under "Next: …".
- **Dashboard order**: full-width cards now stay exactly where they are in Customize, so Floorplan then Holding tanks are stacked directly (before, column cards could slip in between).

### Added
- **Half-width dashboard cards**: Customize offers Normal / Half / Full for each card. Half-width cards next to each other in the order share a row 50/50 (on a phone they stack). Stored per user (`half` in `/api/control-center/layout`, migration 0017).

## [0.19.0] - 2026-12-16

### Changed
- **Demo mode is off by default** (`RVCC_DEMO_MODE=false` in the Compose file and `deploy/env.example`). Outside demo mode the simulators write nothing: a module still set to the "simulated" provider (Power, RV sensors, Network, Starlink, Wi-Fi, Location, Weather) shows "Not set up" instead of fake values, and simulator values already stored are removed and never shown as data. That ends the random demo alerts and their announcements. Real providers are unchanged. The "Add demo stay / places / equipment" buttons only appear (and the API only accepts them) in demo mode; "Remove demo places" still works. Tests and local development keep demo mode on.
- **Propane sensor not reporting**: Mopeka sensors report rarely while the level holds steady, so "Stale after" now defaults to 120 minutes (was 10; a saved 10 moves to 120 once), and a new setting "When a sensor stops reporting" (default **Info**) decides the alert level: Info shows it in Alerts without announcing it (speakers announce warning and critical by default), Warning restores the old behaviour, Nothing leaves it to the tank card's Stale badge. Propane low/critical and battery alerts are unchanged.
- **Module manager**: modules are listed A–Z, grouped (Apps, Alerts & notifications, Internet & Wi-Fi, Power & tanks, RV systems & smart home, Travel, Household) or in one A–Z list, with a search box. The choice is remembered on each device.

### Added
- **Speaker log**: everything the speakers said, kept after its alert clears (for the announcement history period, default 30 days): the words, when, which speaker, and the alert it came from (and when that cleared). In Alerts › "Spoken on speakers" for everyone signed in, at the top of the Announcements page, and as a "Last said …" line on the dashboard's Alerts card. "Say again" replays a line on the same speaker (same role as manual announcements, adult by default). API: `GET /api/announcements/spoken`, `POST /api/announcements/deliveries/{id}/repeat`.

## [0.18.0] - 2026-12-16

### Added
- **Maintenance: general reminders** not tied to a vehicle, such as the water softener, water filters or cleaning the ceiling exhaust vents. **Add reminder** on the Maintenance page; they repeat by time, sit in their own Reminders card with a one-tap **Done** and a history, and feed Needs attention, the dashboard and wall display card, Alerts ("Maintenance: Water softener salt") and the `maintenance.*` events (new `general` flag, message without a vehicle name). No database migration. See docs/MAINTENANCE.md.
- `POST /api/maintenance/items/{id}/done` marks any time-only item done today (or on a given date).

### Changed
- Maintenance module 0.8.0: a general reminder becomes "due soon" at most a quarter of its interval ahead unless set per reminder (7 days for a 4-week reminder instead of 14).

## [0.17.0] - 2026-12-16

### Added
- **Announcements** (menu: Announcements, adults): spoken alerts on Home Assistant speakers, using local Piper TTS (`tts.piper`) and Sonos announce mode on `media_player.kitchen_kitchen` (music ducks and resumes). A separate module that listens to the Alerts module's existing `alert.raised`, `alert.cleared` and `alert.acknowledged` events; alerts, rules, thresholds and their checks are unchanged. Off after installation. See docs/ANNOUNCEMENTS.md.
- Any number of speakers, each with its own media player and TTS entity (picked from the Home Assistant entity cache), volume, severity and module filters, quiet hours (across midnight, critical-only or silent), cool-down, optional "resolved" message when an alert clears, optional reminders for critical alerts nobody has acknowledged, and its own message. Message templates per severity with `{title}`, `{detail}`, `{module}`, `{entity}`... and full URL-encoding of the text.
- A priority queue (tests, critical, reminders, warnings, manual, info, recoveries) plays one announcement at a time per speaker. Escalations are announced again; repeats of the same alert are not (handled events and announced severity are stored, migration 0016). Nothing plays after its alert cleared or was acknowledged, alerts active before the module was turned on are never announced, and old events after a restart are ignored.
- Manual announcements ("Dinner is ready", role setting, default adult), a Test button per speaker (admin), and a delivery history with results. "Accepted by Home Assistant" means Home Assistant accepted the playback request, not that it was heard.

### Changed
- Home Assistant module 0.14.0: `media_player.play_media` added to the allowed services, with its values checked: one media player, only a `media-source://tts/...` message URL, `announce: true`, and `extra` limited to a volume of 0–100. No other media can be played and `tts.speak` / `volume_set` stay refused.

## [0.16.0] - 2026-12-15

### Added
- **Smart Outlets** (menu: Outlets): smart plugs of any make through Home Assistant, starting with the Wyze Outdoor Plug (WLPPO) and its two outlets, Blowups and Holiday Lights. Each physical plug has a card with its name, manufacturer and model, availability, a switch per outlet (names and icons configurable), the plug's shared energy (today and total), Wi-Fi signal (RSSI converted to dBm, Excellent/Good/Fair/Weak) with expandable network details, and an optional energy history chart. A compact dashboard widget lists the outlets with quick switches. Outlets can be placed on the RV floorplan; tapping one opens its controls and details. See docs/SMART-OUTLETS.md.
- Switching sends explicit `switch.turn_on` / `switch.turn_off` (never toggle). The outlet shows "Turning on…" until Home Assistant reports the new state over its WebSocket; a refused command shows "Command failed" and one Home Assistant does not confirm within 15 s shows "Not confirmed" with the real state. Unavailable outlets are marked and locked. Changes made in Home Assistant or the Wyze app show as soon as Home Assistant has them.
- Energy is shown once per physical device and never split between outlets. History comes from Home Assistant's long-term statistics (resets handled there), falling back to the recorder history with a reset-aware calculation; weekly and monthly totals appear once a full week or month exists. No watts, amps or volts are shown unless such sensors are configured. The energy counter reset button is hidden unless an admin turns it on in advanced settings, and then needs typing RESET.
- Any number of plugs and outlets of any make can be added in settings (switch, energy, power, current, voltage, reset button, network attributes or a signal sensor), all optional. Home Assistant switches are never imported automatically, and Compass Connect switches are marked so they are not mapped twice.
- Countdown timers (turn on or off in 15 min to 8 h), schedules (fixed time, or sunrise/sunset from the RV's GPS position, in the RV's local time zone, on chosen days) and groups. They run on the server and are stored in the database (migration 0015), so no screen has to stay open; nothing is created on installation and new schedules start paused. Missed schedules more than 10 min late are skipped after a restart, not run late.
- Departure checklist: outlets marked for the checklist appear in an "Outdoor outlets" panel on the checklist's Today page with a quick turn-off and the reminder that "off" does not mean unplugged or stored. Automatic turn-off at a checklist stage (default "Breakdown") happens only for outlets where it is explicitly turned on, once per trip. Outlets marked as critical equipment are never switched by groups or the checklist and ask before turning off.
- **Stay card**: the next stay shows the estimated distance from the RV's current GPS position (straight line, so driving is usually longer), for example "≈ 763 mi away". Needs coordinates on the stay.

### Changed
- Home Assistant module 0.13.0: `button.press` (button entities only) added to the allowed services, for the energy reset; recorder statistics read over a short separate WebSocket request.

## [0.15.3] - 2026-12-15

### Changed
- **Camera Capture waits longer for Blink.** Real testing showed Blink takes the picture but Home Assistant can need several minutes to receive it. RV Command Center now watches for up to 360 s (setting "Snapshot: wait for the new image"), checks the camera's thumbnail time every 10 s and downloads the image every 15 s (both settings). Only a different image (by hash) confirms the capture.
- After 30 s the tile says "Capture requested — waiting for Blink synchronization." If time runs out it says "Waiting for updated snapshot" instead of reporting a failure, and the regular 60 s image refresh keeps going; when the new image arrives later the capture is marked confirmed.
- The capture request is still sent only once, and `homeassistant.update_entity` is never sent. Blink's own polling in Home Assistant is unchanged.

## [0.15.2] - 2026-12-15

### Fixed
- **Camera Capture** no longer reports a failure when Home Assistant is slow to answer `blink.trigger_camera` (on the real system the camera took the picture and Home Assistant showed it, but RV Command Center said "Snapshot request failed" and kept the old image). Capture now runs in the background: the request is sent once with its own longer timeout (120 s, setting), and at the same time RV Command Center checks every 5 s, for up to 120 s (setting), for a new thumbnail time or different image bytes read straight from Home Assistant. A new image confirms the capture even if the request timed out. The request is never sent again automatically.
- **Images taken elsewhere** (Blink app, Home Assistant) now show up: besides reacting to Home Assistant's change events, each camera's image is re-read from Home Assistant every 60 s and compared by hash, because a picture can change without a new thumbnail time. This only reads Home Assistant's copy and never wakes a camera.

### Changed
- Capture states: Requesting capture…, Waiting for new image…, Request timed out — checking for new image…, Capture confirmed., No new image received within the verification period., Capture request rejected. The previous image stays visible and Capture is disabled while one is pending.
- When the image changed but Blink reported no new thumbnail time, the tile says **Received** (when it arrived) instead of claiming a capture time. Advanced details add the last confirmed capture, the request's answer and the image revision.
- The image URL carries the image's hash, images are served with `no-cache, must-revalidate`, and reads from Home Assistant ask for an uncached image.
- Each capture is logged (entity, request duration and outcome, thumbnail times and hashes before and after, image retrieval, cache replacement and revision). Tokens are never logged.

## [0.15.1] - 2026-12-15

### Fixed
- **Side menu**: the menu is now exactly one screen tall and its page list scrolls inside it, so Audit, Account and Sign out can always be reached. Modules, Users, Audit and Account are grouped under a **Settings** heading, and your name and Sign out stay pinned at the bottom.
- **Phones**: the bottom bar shows the first four pages plus **More**, which opens a sheet with every other page (including Propane, Solar, Lighting, Tanks, Cameras and Settings) and Sign out. Before, pages past the fifth could not be reached on a phone.
- **Page headers**: every page uses the same header, with the title on the left and its buttons on the right, evenly spaced. Users' **Add person** now sits on the right. Propane and Solar & inverter have a real **Settings** button instead of a plain link, and Lighting, Tanks, Compass and Cameras gained the same button for admins. On phones the buttons wrap under the title.
- **On/off switches** (Water & Utilities, Module manager, Stays "Show past") are drawn as sliding toggles instead of plain checkboxes.
- **Camera popup on the floorplan**: name with the picture's age and battery status, a larger snapshot, any capture message, and **Capture** and **Open in Cameras** buttons side by side. On phones it opens as a sheet above the bottom bar instead of squeezing onto the floorplan.
- Account page: the two cards line up again.

## [0.15.0] - 2026-12-15

### Added
- **Shopping lists** (menu: Shopping): the family's Buy Me a Pie lists through Home Assistant's Buy Me a Pie integration, synced both ways with the Buy Me a Pie apps. Lists are found automatically (todo entities with `source_list_id`, named by `source_list_name`); extra todo lists can be added and lists hidden in settings. List picker with items-to-buy counts, quick add with Buy Me a Pie product suggestions (250 ms after typing stops, with each product's category colour; new products can always be added) and the `Milk:2` shorthand or a separate quantity (`2`, `2 lb`, `1 gallon`), items grouped by category in Buy Me a Pie's own order with coloured left borders and A–Z inside each group, big checkboxes, a collapsible **Purchased** section where items can be put back, and an item menu to edit the name or quantity, change the category (colour picker, optionally remembered for future purchases) or delete. Purchased items are never deleted automatically. A dashboard card shows the default list with tap-to-check-off.
- Shopping sync: lists are read again whenever Home Assistant reports any change to the list entity (not only the item count), after every write, and every 2 minutes as a fallback. Changes show at once and are then replaced by what Home Assistant really has; if a step fails the screen says which part was saved. Adding an item is never retried automatically (it could be added twice) and a double tap is ignored. When Home Assistant is down the last list stays on screen marked **Stale**, never an empty list.
- **Security & Cameras** (menu: Cameras): the three Blink cameras and the Sync Module through Home Assistant. Sync Module header with connectivity and armed/disarmed shown separately (read only; no arming). Camera tiles with the last image at its own shape (widescreen or square doorbell), tap to enlarge, the picture's real age from Blink's thumbnail time (with date and time in the details), Blink's battery status with a low-battery warning, Wi-Fi or Sync Module signal, temperature and motion detection, and **Advanced details** (raw battery voltage and level, firmware, download and Home Assistant update times, last snapshot request). Missing values show as unavailable, never zero; no battery percentage is ever calculated.
- **Capture** per camera and **Capture all** (one camera after another): asks Blink for a new snapshot, keeps the old image on screen, checks Home Assistant every 5 s for up to 90 s, and only reports success when a new thumbnail or a different image arrives; otherwise "Capture requested — no new image received." Never repeated automatically, at most one request per camera per minute, one at a time. Who can capture and the timings are settings.
- Battery-friendly camera checks: Home Assistant's cached state is read every 60 s (and on every change it reports) without waking the cameras; images are downloaded only when the thumbnail time changes or no image is stored. No streaming, recording or clip downloads. Images are served by RV Central, so the browser never sees the Home Assistant token or Blink.
- **Cameras on the floorplan**: admins place camera icons on the RV floorplan (Cameras page); tapping one, there or on the Lighting floorplan and the dashboard floorplan card, shows its snapshot and status.
- **Security & Cameras** dashboard card: number of cameras, how many report a low battery, Sync Module connectivity and armed state.
- Alerts for a low camera battery and an offline Sync Module (can be turned off).

### Changed
- The Home Assistant module's allow-list now also covers shopping-list item services (`todo.get_items/add_item/update_item/remove_item`, `buymeapie.add_item/set_item_category/search_products/get_categories`) and `blink.trigger_camera`, and can read camera images through Home Assistant's camera proxy. Arming or disarming and anything else stay impossible.

## [0.14.0] - 2026-12-15

### Added
- **Alerts indicator**: while there are unseen alerts, a small "N new" button sits at the top of every screen and the wall display (red for critical, amber for a warning). Tapping it opens the Alerts page, marks them all seen, and it fades away until a new or worse alert comes in.
- **Custom alerts** (Alerts › Custom alerts & actions, admins): raise your own alert when a Home Assistant entity is above or below a number, is or is not a state, or is unavailable, optionally for some minutes first. They clear by themselves.
- **Alert actions**: when an alert is raised, flash a light (then put it back), turn a light or switch on or off, or run a Home Assistant script that gets the alert's title, detail and severity. Actions can belong to a custom alert or run for **any alert** at a chosen level or worse. Cool-down and **Test actions** included. The Home Assistant module may now start scripts (`script.turn_on` with `variables`) in addition to lights and switches.
- **Post an alert** (adults and admins): a manual note for everyone that stays until someone clears it. **Mark all seen** on the Alerts page, which now has Active and History tabs.
- **Starlink speed chart**: download and upload over the last hour, 24 hours or 7 days, with average and peak download, average latency, data used today and in the last 7 days, and the dish's power draw. **More dish details**: uptime, ping drop, pointing direction, signal, GPS, hardware and firmware.
- **Nearby** on the Wi-Fi card: name family phones and tablets by MAC address (or pick them from the devices on the Wi-Fi now) and they show as Nearby while connected, with a grace time for sleeping phones and "last seen" after. MAC addresses are only shown to admins.
- **Full-width cards**: the floorplan stretches across the whole row by default; any card can be made full width under Customize.
- **Customize** button on the wall display (adults and admins), and clearer hide controls: unticking a card only hides it from that dashboard.

### Changed
- **Location** card: no more GPS coordinates; sunrise and sunset have their own row so they fit on the tablet; "Open in Google Maps" link (not on the wall display).
- **Weather** card: an alerts banner at the top ("No weather alerts" when all clear) replaces the alerts list and the footer text.
- **Alerts** card: new alerts come first in full; alerts already seen shrink to one line.
- **Maintenance** card restyled as a service schedule (status bar, item, vehicle, due date and "12 days late" / "in 5 days") instead of looking like alerts.
- Form errors from the server now show their message instead of "[object Object]".

### Fixed
- Charts drew at half size when their data arrived after the page opened.

## [0.13.0] - 2026-12-15

### Added
- **Dumps, refills and usage** on the Tanks page. Grey and black dumps and fresh-water refills are inferred from the stepped level history (a change must hold for 20 minutes; bounces and unavailable gaps are ignored) and always labelled **Inferred**. Mark a wrong one as **Not a dump** / **Not a refill** and it stays dismissed. Members and up can log a dump or refill by hand with a time and a note. Each tank shows its last dump or refill, how long ago, the usual gap between them, and how long it took to reach each step afterwards. Detection can be turned off in the Compass settings.
- **Compass page** (menu: Compass): slides, awnings and the fifth-wheel leveler, read only and labelled as movement status (not position), the connection panel, and for admins **Advanced diagnostics** with every Compass entity's raw state and attributes, the unverified relay codes on their own filter, and `gd_compass_` entities that are not set up yet listed as **Discovered**. Nothing there pairs, clears faults, clears the lockout or resets the controller.
- **Slides & leveling** dashboard card (read only).
- **RV status** panel on the checklist's Today page during a travel cycle: slide/awning/leveler status, tank levels, pump and heater, lights on, gateway health and the in-motion lockout. For reference only; no checklist task is ever ticked from it.

## [0.12.0] - 2026-12-15

### Added
- **Floorplan**: upload your RV's floorplan image under Modules › Compass Connect › Floorplan (PNG, JPEG or WebP, up to 8 MB). It is stored on the RV server and can be replaced at any time. On the Lighting page, admins use **Place icons** to put each light (and optionally the tanks, water pump and tank heater) at its real spot, by dragging. Positions are stored as percentages, so they stay right when the image is replaced. Tap a light on the plan to switch it. Hold (or right-click) a dimmable light to get its name, switch, brightness slider and presets. Off lights are grey outlined bulbs, on lights glow amber with their brightness, unavailable lights are dashed with a red mark, and a command in progress spins. A **Floorplan** dashboard card shows the same plan once an image is uploaded.
- **Lighting scenes**: create them in settings, or use **Save current lights as a scene**. Each scene lists lights with on/off and, for dimmable lights, a brightness (or the previous one). Scene buttons are on the Lighting page and card. Scenes can only contain lights. Lights you may not control are skipped and named.
- **Lighting effects** (Blink and Swell, slow, medium and fast) under **Advanced** on each dimmable light on the Lighting page. They are never started automatically, and **Solid** goes back to a steady light.
- **Tank history**: 24 h, 7 d and 30 d stepped charts (levels hold until the next step, gaps mean no data, never 0), and the last observed level change for each tank. The last 10 days are imported from Home Assistant on first start. History is kept per tank for its *Keep history* days (90 by default).
- **Tank alerts** on the Alerts card and page: fresh water low or empty (warning), grey and black approaching full (warning) and full (critical), using each tank's thresholds. **Raise alerts for this tank** can be turned off per tank. An unavailable tank raises nothing. A lost or unauthenticated Compass gateway raises a warning. The unverified relay "fault codes" never raise alerts.
- **Water pump and tank heater** cards (dashboard card **Water & utilities**, and on the Tanks page): on/off switch, availability, last change, "on since" and run time over the last 24 hours, with on/off history charts. Adults and admins can switch them by default. They are never part of a scene or All lights off, and nothing turns them on by itself.
- The **Compass DC voltage** appears on the Solar charger card, labelled as a separate source. It never replaces the TBB battery voltage.

## [0.11.0] - 2026-12-14

### Added
- **Compass Connect** module (Phase 1): the Grand Design Compass Connect system (Lippert UNITY X270D) through the OneControl integration in Home Assistant. Home Assistant stays the only link to the controller: no Bluetooth or Lippert cloud connection from RV Central.
- **Lighting** (menu: Lighting, and a dashboard card): tap a light to switch it, brightness sliders and 10/25/50/75/100% presets for the four dimmable lights, lights grouped by room with Room on/off, and **All lights off**. A slider only sends its value when you let go (or pause), so dragging doesn't flood the Bluetooth link. Turning a dimmable light back on lets the integration restore its previous brightness, and the last brightness is shown while it is off. A command shows a small spinner until Home Assistant reports the new state; a failed or unconfirmed command says so.
- **Holding tanks** (menu: Tanks, and a dashboard card): five drawn tank gauges with level marks at empty, 1/3, 2/3 and full, blue fresh, slate grey and brown black water, a slowly moving surface (a cheap CSS transform that stops with reduced motion), the level in words ("About 2/3 full") and warnings. The sensors are stepped, and the screens say so. An unavailable tank shows a dashed tank with a question mark, never 0%. Gallons only appear when you enter a tank's own capacity, and are labelled estimates. Defaults: fresh water warns at 1/3 or below; grey and black warn at 2/3 (approaching full) and are critical when full. All thresholds are settings.
- **Compass health** (dashboard card, and on both pages): Connected and healthy, Connected but degraded, Disconnected, Authentication problem or Home Assistant unavailable, from the integration's own gateway connected, authenticated and data healthy entities, plus an expandable diagnostics panel (device count, table ID, protocol version, Bluetooth adapter, transport, last event age, in-motion lockout). An unchanged reading is never treated as stale. The card also shows the Compass DC voltage, kept separate from the TBB battery voltage.
- **Settings** (Modules › Compass Connect): eight submodules that can be turned on and off, and every device with display name, room, installed / not installed / unverified, enabled, dashboard, display order, who can see it, who can control it, notifications, and for tanks the type, capacity, thresholds and history retention. Seeded with all 27 entities from the 3904BH. The generator submodule is off by default. The Slide Ceiling Light is hidden and unverified until its function is known. The AC voltage and system temperature only show when they have data. Renaming never changes the Home Assistant entity. Settings only affect RV Central, never the Lippert controller.
- Home Assistant **live updates over WebSocket**: one subscription to `state_changed` feeds the shared cache within about a second (including wall switches), with automatic reconnect and a catch-up read. Polling stays as the fallback.

### Changed
- The Home Assistant module can now send commands, but only `light.turn_on/turn_off` and `switch.turn_on/turn_off`, only for entities of that domain, and only with `brightness_pct` or `effect` as extra data. The Compass module checks every request first: the device exists, is enabled, is not marked not installed, its submodule is on, your role may control it (lights: member and up; water pump and tank heater: adult and up), the gateway is healthy and the entity is available. Every command is written to the audit log. Slides, awnings, the leveler and the generator have no commands at all.

## [0.10.0] - 2026-12-14

### Added
- **Inverter** support in TBB Power for the NH2000L-LV-BYP (TBB Power integration v0.2.3): a new **Inverter card** next to the solar charger card shows AC input voltage and frequency, AC output voltage and frequency, battery voltage and the 2,000 W nominal capacity (a setting from the nameplate). AC output power and operating mode are not shown because the integration does not provide them yet.
- **Communication diagnostics** for both devices, expandable on each card and open on the page: last successful communication, Bluetooth signal strength at connection (measured when the session connects, not live), session uptime (as hours, minutes and seconds), reconnect cycles, total communication failures and consecutive failures.
- History charts for every available electrical measurement of each device. A missing measurement (for example AC input without shore power) is a gap, never 0.
- The page (menu: **Solar & inverter**, now at `/tbb-power`; `/solar` still works) switches between devices and lists every mapped entity with its value and status.
- Device kinds can now have text and timestamp measurements, ready for future integration releases (solar energy harvest, charging stage, inverter operating mode, shore power detection). None of those are invented now.

### Changed
- **Device status now comes from the integration's `last_successful_communication` entity**: Online (communication within 15 s), Degraded (15 to 45 s, or consecutive communication failures above 0), Stale (more than 45 s), Offline (no valid communication timestamp), and HA disconnected (Home Assistant itself not reachable). Both thresholds are settings. A value that does not change is no longer marked stale while the device keeps communicating. Unavailable or unknown measurements are still shown per measurement. Total failure counts are diagnostics and never make a device offline.
- Existing setups are upgraded automatically: the inverter and the twelve diagnostic entities are added, and entity ids you already set are kept.
- Maximum charge current and rated battery voltage show 0 decimals.
- A dashboard card from a newly added module now appears next to related cards in your saved order instead of at the end.

## [0.9.0] - 2026-12-14

### Added
- **TBB Power** module: the TBB SF100-50 MPPT solar charger, read from the TBB Power v0.1.0 integration in Home Assistant through the existing Home Assistant connection. The token stays on the server. Monitoring only: nothing is ever sent to the charger.
- **Solar charger card** for the dashboard and wall display: solar output, PV voltage, battery voltage, charging current (also as a share of the maximum charge current), internal temperature, device status and time since the last update.
- **Solar page**: live values, Home Assistant connection status and last successful update, rated battery voltage and maximum charge current, and charts for solar production, PV voltage, battery voltage and charging current over 6 h, 24 h, 7 d and 30 d. A table lists each mapped entity with its value, status and report time.
- Devices and the Home Assistant entity for each measurement are settings (Modules › TBB Power), seeded with the seven TBB Power entities. Devices have a kind, so other TBB devices such as the NH2000L inverter can be added as new kinds once their entities exist.
- Battery voltage and charging current show 2 decimals, PV voltage and temperature 1. Units come from each entity in Home Assistant.
- Unavailable, unknown, missing, stale (no report for 60 s, a setting) and disconnected readings are shown as such and never as 0. A stale value stays visible, dimmed and marked stale. History leaves gaps instead of storing zeros.
- History is stored every 60 s and kept for 365 days. The last 10 days are imported from Home Assistant's history on first start, or with **Import history from Home Assistant**. See docs/TBB-POWER.md.
- Home Assistant module: **Read live entities every** (5 s by default). Modules can ask for a few entities to be read this often on top of the 30 s full read.

### Fixed
- A propane test depended on the time of day.

## [0.8.0] - 2026-12-14

### Added
- **Home Assistant** module: reads every sensor from Home Assistant (Argus, `http://10.100.0.20` by default) through its REST API every 30 seconds into a server-side cache, with a 5 second timeout, a retry, and longer waits after repeated failures. It is monitoring only and never sends commands. Settings: address, long-lived access token (stored on the server, shown as `********`, never sent to browsers or written to logs), read interval, timeout and retries.
- **Test connection**, **Discover entities**, and a searchable **entity browser** filtered by domain, device class and unit. Connection status shows the last successful read, the last error and the entity count. A **Home Assistant not reachable** alert is raised after 3 failed reads in a row.
- **Propane** module, the first to use Home Assistant: real levels for the two 30 lb Mopeka-equipped tanks, replacing the simulated propane tank. Tanks, capacities and the Home Assistant entity for each measurement are settings, seeded with the Argus entity ids. The fill % comes from Home Assistant's percentage helpers. If a tank has no percentage entity, the % is calculated from liquid height (15 in = full, as a setting).
- **Propane card** for the dashboard and wall display: two tank graphics with %, estimated pounds, capacity, battery, temperature, reading quality, availability and last report, plus the combined %, pounds, a bar and the system status. Tap it for the detail page.
- **Propane page**: tank level, combined level, estimated daily use, temperature, battery and reading quality charts for 24 h, 7 d, 30 d and 90 d. Also detected refills, average use and days remaining (only once there is enough reliable history), and sensor diagnostics with each entity's state and report time.
- Propane **alerts** (low 20%, critical 10%, sensor battery 20% and 10%, reading quality below 50%, no report for 10 minutes), all configurable. They are raised once and not repeated, with a margin so noise near a threshold does not repeat them. An unavailable sensor is never treated as empty: the last reading is kept and marked stale, and a total with a missing tank is shown as incomplete.
- Propane history is stored every 5 minutes for 400 days. The last 10 days are imported from Home Assistant on first start, or with **Import history from Home Assistant**.
- **Power** and **RV sensors** can use the new `homeassistant` provider: each equipment item reads the Home Assistant entity in its Source key.
- See docs/HOME-ASSISTANT.md.

### Changed
- **Tidier dashboard and wall display:** cards stack in columns with no empty gaps, keeping your card order. Card headers line up, and cards without a Live badge (Alerts, Checklist, Stay) show a › link instead. **Customize** moved up next to Wall display.
- **Location card:** sunrise and sunset no longer wrap, the coordinates and map link share one footer line, and the "open over HTTPS" hint is gone. The phone button still appears on HTTPS.
- **Internet card:** lists each connection (in use, standby, down) with this month's data. When Starlink is in use, its speeds stay on the Starlink card instead of showing twice.
- While the Propane module is on, propane equipment is left off the Tanks card and its threshold alerts, so the simulated tank no longer shows next to the real ones.

## [0.7.0] - 2026-12-14

### Added
- **Maintenance** module: add your vehicles (RV, tow car, trailer, generator, boat...) with an odometer in miles or km and/or an engine hour meter, and the maintenance each one needs. Items repeat by time (days, weeks, months, years), distance and/or engine hours, whichever comes first. Nothing is built in; everything is your own list.
- **Due soon and overdue reminders** on the Maintenance page, on a new dashboard and wall display card, and (overdue by default) on Alerts. Reminder leads are settings (14 days, 500 miles, 10 hours by default) and can be changed per item. Mileage items get an estimated date from your recent driving.
- **Service log**: record what was done, when, at what mileage or hours, by whom and what it cost. One entry can cover several items, and logging it resets them. Edit or delete entries; history per vehicle with total cost.
- Quick **odometer and hours update** on each vehicle card (members and up).
- Events `maintenance.due_soon`, `maintenance.overdue` and `maintenance.ok` with a ready-made message, and `GET /api/maintenance/reminders`, ready for Home Assistant or other notifications later. See docs/MAINTENANCE.md.
- Demo vehicles for admins to try the page, removable with one button.

## [0.6.0] - 2026-12-10

### Added
- **Trips**: a log of every place the RV has stayed, filled in automatically from the GPS. Parking in one spot for 2 hours makes a place (named from the Location card, or from the matching reservation), and driving away records when you left. All distances and times are settings.
- **Trip map** (Trips page, plus a dashboard and wall tablet card): places stayed, the routes driven between them, where the RV is now, and upcoming reservations as a dashed planned route. Uses OpenStreetMap with no API key; the tile server is a setting. The map is darkened on dark screens.
- **Route log**: route points are saved while driving, so the map follows the roads you took. Each place shows the distance and time on the road to get there, plus totals for places, nights and distance. Without route points the map draws straight lines.
- Add, rename, annotate or delete places by hand, including past trips. **Find on map** looks up an address or place name.
- **Stays** can have coordinates (with **Find on map**), so reservations show on the trip map.
- Demo places for admins to try the map, removable with one button.

## [0.5.0] - 2026-12-09

### Added
- **Place names for the GPS position**: the Location card shows the town and state (or the campground or park you're in), the road and county, elevation, local time, and sunrise and sunset, from OpenStreetMap and Open-Meteo. Lookups are cached and only repeated after the RV moves, so the card keeps a nearby place name offline.
- **Open in Google Maps** link on the Location card (Apple Maps or OpenStreetMap are options).
- The **time zone follows the RV**, looked up from the position.
- **Real weather from Open-Meteo** at the RV's current position: conditions, feels-like, humidity, wind direction and gusts, today's high and low, and a three-day forecast. Kept on the card with its age when offline.
- **weather.gov severe weather alerts** for the current position (US), shown on the Weather card with their instructions and raised as Control Center alerts.

## [0.4.1] - 2026-12-09

### Added
- Location from **gpsd**, for the GL-X3000's built-in GPS (no extra hardware). Includes speed and heading from the receiver, a **Test connection** button, and a fallback to the last phone position until the first fix. Setup steps are in docs/CONTROL-CENTER.md.
- UniFi: sign in with a **view-only admin's username and password**, for classic self-hosted controllers (port 8443) without API keys.
- Network: name each SIM slot separately (for example AT&T and T-Mobile). The Wi-Fi repeater is in the default list.

## [0.4.0] - 2026-12-09

Phase 4: real, read-only integrations for this RV's network.

### Added
- **Starlink** module: dish state, latency, speed, obstructions, firmware and dish alerts from the dish's local API. It can also provide the RV's GPS position.
- **Network** module reads a **GL.iNet firmware 4.x router** (GL-X3000): which connection is in use, failover to cellular, carrier, network type and signal. Starlink's latency and speed are filled in for the Starlink line. Admins can view the router's raw answers, with SIM, phone and MAC details hidden.
- **Wi-Fi (UniFi)** module: access points online and clients per access point, from a UniFi controller with an API key (works with an off-site controller).
- Location from **Starlink GPS** (with moving/parked detection), or from a phone with **Use this phone's location** (HTTPS only).
- Alerts for internet failover, no internet, Starlink dish alerts and offline Wi-Fi access points.
- Each real integration has **Test connection**, and shows "Not set up yet" as its health until its address and password or key are entered.

## [0.3.1] - 2026-12-09

### Fixed
- **Sign out** now returns to the sign-in screen. Before, the session ended on the server but the screen kept showing the old user until a reload.
- Phones and tablets in portrait mode now have a **Sign out** button too (under Account), since the sidebar is hidden there.

## [0.3.0] - 2026-12-09

Phase 3: Control Center with simulated data, designed for a wall-mounted tablet.

### Added
- A telemetry store with an explicit data state on every reading (live, demo, stale, offline, not set up), 7 days of history, and live push to every screen. A missing value is never shown as zero.
- Configurable equipment: tanks, batteries, power flows, voltages, temperatures, humidity, leak and door sensors, and status text. Nothing about the RV is hardcoded. Admins manage it under Control Center > Equipment, with optional alert thresholds in °F or °C, and a one-click demo set.
- New modules, each of which can be turned off without losing data: **Power**, **RV sensors**, **Location**, **Weather**, **Network / internet**, **Alerts** and **Reservations**. Power, sensors, location, weather and network use simulators for now.
- Dashboard cards: alerts, checklist progress, power, tanks, climate and sensors, location, weather with a 3-day forecast, internet with failover, and the current or next stay. Each person can hide and reorder cards.
- Alerts raised and cleared automatically from equipment thresholds and weather warnings, with **Seen** acknowledgement and a history page.
- Stays: campground reservations with nights, check-in and check-out countdowns in the campground's own time zone (correct across daylight saving changes), site, hookups, confirmation and notes.
- The wall display (`/kiosk`): full screen, always dark, large clock, night dimming, screen wake lock, and automatic return from other pages when the device is marked as the wall display.
- [docs/CONTROL-CENTER.md](docs/CONTROL-CENTER.md), including a Fully Kiosk Browser setup guide.

### Changed
- Sessions now slide: each use extends them, so the wall tablet stays signed in.
- Module settings show choices as drop-downs, and optional number fields can be left empty.
- Module polling intervals can be changed in each module's settings.

## [0.2.1] - 2026-12-09

### Fixed
- Portainer's **Pull and redeploy** now rebuilds the images. Before, it reused the images from the first deploy, so updates never reached the server. Images are now named `rvcc-api:local` and `rvcc-web:local` and rebuilt on every deploy.
- Browsers and the kiosk tablet now pick up new versions on their own. The app shell is never cached by the browser, and the app checks the server version every five minutes (and when the screen wakes) and reloads once when it changes.

### Added
- **Account** shows both the server and the app version.
- A test that keeps the API and web versions in step.

## [0.2.0] - 2026-12-09

Phase 2: Checklist MVP.

### Added
- Checklist templates with stages, parallel groups (for example Interior and Exterior) and tasks. Each task has instructions, a group, an assignment (a role or a person), required and safety-critical flags, a completion policy and "must wait for" dependencies.
- A template editor: reorder, add and remove stages and tasks, save drafts with live validation (circular or invalid dependencies, empty stages, safety rules), publish numbered immutable versions with notes, copy an old version back into the draft, duplicate, archive, and set a default.
- Travel cycles that pin a template version. Only one cycle runs at a time, and editing a template never changes a running or past cycle.
- Task states (not started, in progress, done, skipped, blocked), with reasons for skip and block, and a record of who and when.
- Safety-critical tasks that only an adult can confirm and a sensor never can.
- Reopening a task resets the tasks that depended on it, and the reset is logged.
- Stage completion once all required tasks are done, then an explicit **Finish and archive** that returns the checklist to camped. Admins can cancel a cycle with a reason.
- A Today screen with the current stage, next stage, progress, blockers, a filter by person or group, and large touch checkboxes.
- Live sync across devices, and a "first change wins" conflict check with an automatic reload.
- History of finished and cancelled cycles, with durations, a per-task record, a timeline, and CSV or JSON export.
- Four editable example templates (full hookup, overnight, boondocking, storage). They are clearly labelled as examples and are not approved procedures.
- `docs/CHECKLIST.md` user guide and ADR 0002.

## [0.1.0] - 2026-12-09

Phase 1: shared foundation.

### Added
- First-run setup that creates the admin account, sign in and out, and password change.
- Household users with roles (admin, adult, member, viewer), colours, and deactivation that keeps history. The last active admin is protected.
- Module registry: enable and disable at runtime, dependency checks with an optional cascade, per-module settings validated against a schema, secrets stored apart and redacted, a health status and a "Test connection" hook. Disabling a module keeps all of its data.
- Control Center and Checklist registered as two independent apps (placeholder pages until Phases 2 and 3).
- An audit log of logins, user changes and module changes.
- Typed events with a transactional outbox, retries and idempotent delivery.
- Live updates over WebSocket, with a connection indicator and a "server unreachable, nothing saved" banner.
- A responsive web app (PWA): sidebar on desktop and tablet, bottom navigation on phones, and dark, light or device theme.
- Docker Compose deployment (Postgres, API, web) that publishes a single HTTP port (default 8088), so it fits behind an existing reverse proxy such as Nginx Proxy Manager. It can be deployed as a Portainer stack straight from the repository. Standalone HTTPS with Caddy's local CA is optional. There is also an optional MQTT profile.
- Sign-in cookies are marked Secure automatically when the browser uses HTTPS, including behind a reverse proxy.
- `make backup` and `make restore`, plus a demo user seed.
- Backend tests (pytest), front-end tests (Vitest) and a GitHub Actions CI workflow.
- Documentation: architecture, modules, deployment, development and decision records.
