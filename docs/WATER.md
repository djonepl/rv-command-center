# Water usage

RVCC reads a water flow meter (RESTMO, Bluetooth) through Home Assistant and keeps its own history. It only watches: it never talks to the meter and cannot open or close anything.

## What is measured
The meter sits in the wet bay and sees **all water that enters the RV**: city water used on hookups, and water that fills the freshwater tank. It does not see black tank flushing, or water the pump draws from the freshwater tank. So:

- Water used from the freshwater tank is not added on top. It was counted once, when the tank was filled.
- Nothing is concluded about the gray or black tanks. The tank gauges work as before.

## Where to find it
- **Tanks › Water usage** (or **Water usage** in the menu): live flow, the current and last session, today, yesterday, averages, month, year, lifetime, this stay, meter health and the graphs.
- The **Water usage** card on the dashboard and the wall display. Hide it with *Customize*.
- **Utilities › Water usage** on the TVs.

## Setting up
1. The Home Assistant module must be connected ([HOME-ASSISTANT.md](HOME-ASSISTANT.md)).
2. Open **Modules › Water meter › Settings** (admin). The entities of the meter are filled in. Under each one you see what Home Assistant reports right now; change any that differ.
3. That is all. Counting starts with the first reading of the cumulative counter. Water from before that is not included.

| Reading | Default entity | Used for |
| --- | --- | --- |
| Live flow | `sensor.eb06ce622ix5zfcp_flow_velocity` | The flow indicator, and when a session starts and ends |
| Cumulative counter | `sensor.eb06ce622ix5zfcp_total_usage_after_reset` | **Every gallon counted** |
| Current or last session | `sensor.eb06ce622ix5zfcp_water_once` | Gallons shown while the water runs |
| Daily counter | `sensor.eb06ce622ix5zfcp_day_usage_after_reset` | Comparison only |
| Battery | `sensor.eb06ce622ix5zfcp_battery` | Meter health |
| Water use data, day water usage | `..._water_use_data`, `..._day_water_usage` | Diagnostics only (they report unknown today) |

The meter's datapoints are DP5 (flow), DP107 (cumulative), DP2 (session), DP108 (day) and DP4 (battery). Its own seven-day and 36-month records (DP103 and DP104) are not used yet.

Units come from Home Assistant. Liters are converted once (1 gallon = 3.785411784 liters); a reading already in gallons is left alone.

## How the counting works
- **The cumulative counter decides.** It was seen to move only when the water stops, so its rise is given to the session that just ended. If the water ran across an hour or midnight, the flow readings decide how to divide it. Until the counter moves, the water is **estimated**, from the meter's own session reading or else from the flow. Estimates are included in every total on screen, named as such, and replaced when the counter moves. If it never does, the estimate is dropped after an hour.
- **Two checks on every session.** ≈ marks an estimate. Without it, the counter has confirmed the gallons. Tap *Used for* on a session to see whether the meter's session reading agrees. A difference of up to 0.15 gallons or 10% counts as agreeing.
- **Average flow** is the gallons divided by the time water ran. Readings arrive every few seconds, so it is approximate below 30 seconds. It is left out when the flow was seen in one reading only, or when more water passed than the flow explains.
- **Unavailable is not zero.** Missing readings leave a gap. Hours and days in which the meter was not seen are marked in the graphs.
- **Lost contact.** RVCC asks Home Assistant's recorder what happened meanwhile (up to 9 days back). When it cannot tell, the water is counted as *recovered*: it is in the totals, without an invented session or time. If the outage spans days, it is shown separately on the day the meter reported back.
- **Resets and battery changes.** A counter that starts again must stay low for a minute before it is accepted, then counting continues from there. Totals never go down.
- **Impossible jumps** are not counted. They are listed under the diagnostics on the water page.
- **Averages** use complete days only: not today, not the day tracking began, and not days on which the meter was not read for more than a tenth of the day.
- **This stay** starts when Trips saw you arrive, else at the reservation's check-in time.
- **Days** follow the RV's own time zone (from its position), or the one in the module's settings. Days already recorded keep the zone they were recorded in.

## Categories and notes
Tap what a session was used for to change it or add a note (family members and up). RVCC never picks a category by itself: without a choice a session is general usage. Gallons cannot be edited.

## Filling the freshwater tank
1. Press **Start freshwater fill** on the Water usage or Tanks page (family members and up). Choose how far: 25 to 100%, your own percentage, or a number of gallons. Enter the level now if you know it better than the sensor. Without any known level, use gallons.
2. Open the water, and **stay near the tank**. RVCC only measures. It cannot close the water, and it cannot see an overflow.
3. Close the water, then press **Finish fill**. Gallons that the meter reports a little later are still added.

While it runs you can **change the target**, correct the level, and **pause** (progress messages and the automatic end wait; the water still counts as part of the fill, and the warnings stay on). **Cancel** ends only the monitoring: the water keeps running, and what came in so far stays in the totals as general usage. After 30 minutes without water a fill ends by itself. A fill survives a restart of RVCC.

**How the level is worked out:** the tank sensor reports in steps of a third, so 33% means "at least a third". The level at the start plus the meter's gallons gives the level now. When the sensor steps up, the level is known exactly at that moment and the estimate is corrected. The page says how sure it is, and when the sensor and the estimate disagree. The time left comes from the flow of the last minutes. All of it is an estimate until the counter confirms the gallons.

The capacity comes from **Equipment › RV**, else from the freshwater tank's own settings. **Modules › Water meter** can override it.

### Messages during a fill
| Message | Default | Priority |
| --- | --- | --- |
| Monitoring started, water is flowing, fill complete | on | Info |
| Share of the planned water | 75% (50% can be added) | Info |
| Share of the planned water | 90% and 95% | Warning |
| Time left | 2 minutes | Warning |
| Time left | 1 minute | Urgent |
| Tank may already be almost full, water stopped before the target | on | Warning |
| Target reached | at once | Critical |
| Water still running after the target, or after *Finish fill* | every 60 seconds until the flow is seen to stop | Critical, or urgent when the target was not reached yet |
| Contact with the meter lost | after 2 minutes, repeated for 10 minutes | Critical |

They go to phones, screens and speakers through **Settings › Notifications**. **Seen** does not stop the repeats: only a reading without flow does. A small or fast fill skips the messages that would come too close together. The percentages are shares of the planned water, not the level of the tank. If notifications are switched off, the speakers under *Announcements* get the progress, and each warning once.

Everything runs in the RV: without internet the speakers and screens still work, phones may not.

**Suggestions:** when the tank level went up during a session of at least 5 gallons, RVCC asks whether it was a fill. Nothing changes until someone says yes. A finished session can also be set to *Freshwater tank filling* by hand.

## Freshwater left
The **Freshwater** tile estimates what is in the tank: from the sensor's last step or the last finished fill, minus what the pump has usually used since. It shows gallons, percent, the last fill, the average use per day from the tank and the days left, each only when there is enough to go on. Days on city water are left out of that average. Nothing here changes the meter's numbers: water drawn from the tank was already counted when it went in.

## Where it went
**Where it went** divides the intake into city water used directly, tank fills, and *Unclassified* (it came in while contact with the meter was lost, or in a session that looks like a fill and waits for your answer). The three always add up to the total. Changing what a session was used for moves gallons between them, never the total. **Places** shows the water for each stop that Trips recorded.

**Readings and counter events** (at the meter, bottom of the page) shows the raw and the converted readings, how much is confirmed and still estimated, the last confirmation, and whether everything counted agrees with the meter's counter.

## Water per stay
Each stay on the Stays page shows its water, from the arrival Trips saw (else check-in) to the departure (else check-out). If the meter was added during the stay, it says so and counts from then. The average needs a full day. Water recovered after an outage of several days is in the total, but not in the highest day.

## Alerts
They appear with all other alerts and on the Water usage page. **Modules › Water meter › Alerts** has a switch and the limits for each.

| Alert | Raised when (default) | Severity |
| --- | --- | --- |
| Water running | 10 minutes without a break | Warning |
| Still running | 20 minutes | Critical |
| Running at night | 3 minutes between 23:00 and 06:00 | Warning |
| Much water in one go | 20 gallons in one session | Warning |
| Much water today | 75 gallons, without tank fills | Warning |
| More than usual | 50% above the average day, and at least 10 gallons | Warning |
| Meter battery low | 20%. Not judged while the meter reports no battery level | Warning |
| Meter disconnected | 15 minutes without readings | Warning |
| Contact lost while water ran | 5 minutes without a flow reading. Nobody knows whether it stopped | Warning |
| Very high flow | 6 gallons per minute for 30 seconds | Warning |
| Water keeps starting and stopping | 12 runs of less than a minute and half a gallon, within an hour | Warning |
| Possible slow leak | No hour without water for 24 hours, or the counter creeps up without any flow seen | Warning |
| The counter restarted or jumped | Shown for a day | Info |
| Out-of-date readings | No report for the hours under *Mark the meter as quiet*. Off by default: without water use that can be normal | Warning |
| Freshwater fill | Target reached, or the fill was finished, with water still running; contact lost during a fill | Critical |
| Very long fill | 2 hours | Warning |

- **The average day** is made of the last 30 days, needs 7 days that the meter was read all day, and leaves tank fills out.
- **Fresh readings only.** A flow that was not confirmed lately raises nothing. When contact is lost while an alert is up, it stays up: nobody knows whether the water stopped.
- **During a freshwater fill** the ones about long, fast or heavy use are silent. The fill's own warnings, the target and the contact with the meter are never silenced, also not by a pause.
- **Pause** (Water usage page, family members and up) silences the alerts about water use for 1 hour, 4 hours or a day. The meter's own alerts and the fill alert stay on.
- **Seen** on an alert stops its announcements until it gets worse.
- **Speakers, quiet hours, cool-downs and "all clear" messages** are the ones under **Modules › Announcements**. A warning at night is not spoken on a speaker with quiet hours. The critical alert is, unless that speaker is set to stay completely silent.

**Atlas** words the warnings and all-clears on his speakers. Critical alerts keep their plain text. During a fill he tells the progress, which can be turned off; urgent and critical messages always use plain words. If you enter a name under *Atlas may address*, he uses it now and then.

## Patterns
Below the graphs, for the last 30 days, 90 days or year. Tank fills are left out unless you tick **Include tank fills**.

- **A usual day** and **per person** come from complete days. The number of people is the adults and children in Atlas's family list, or the one under **Modules › Water meter**.
- **Compared with before** stops at the same moment: this week until Tuesday 14:00 is compared with last week until Tuesday 14:00.
- **Hour of the week** shows the average gallons in that hour. A dashed field was never monitored. A tank fill is spread evenly over the time it ran.
- **What it was used for** depends on the categories you choose. *Without a session* is water recovered after an outage.
- **Show table** gives the same numbers as tables.
- **CSV:** all sessions (with category and notes), or all days (direct use, tank fills, and how much of the day was monitored).

## Refresh
The button reads the entities from Home Assistant again. It cannot make the meter report: nothing is sent to it. The page says when the meter itself last reported.

The meter may not notice very small leaks. This is not a leak detector.

## Deploying
1. Make a database backup ([DEPLOYMENT.md](DEPLOYMENT.md#backups)).
2. In Portainer, open the stack and click **Pull and redeploy**. Migrations run by themselves and only add tables and columns. There are no new variables, containers or subscriptions.
3. Check that **Account** shows the new version, then open **Water usage**. The meter should say *Online*.
4. Run a tap for a minute. The flow should appear within seconds. After it stops, the session should show the same gallons as the meter's app.

## Going back
**Just switch it off:** turn off **Water meter** under **Modules**. The page and the card disappear, everything else is unchanged and the recorded history stays. This is usually enough. Water that ran while it was off is picked up when it is turned on again, as described under *Lost contact*.

**Return to an earlier version** (keeps the water history): the steps below with another number in step 3. 0.45.0: `alembic downgrade 0036`, loses only the fill targets and start levels. 0.44.0 and 0.43.0: `alembic downgrade 0035`, also loses the history and recipients of notifications. 0.42.0: `alembic downgrade 0035`. 0.41.0: `alembic downgrade 0034`, loses nothing but a running pause. 0.40.0: `alembic downgrade 0033`, loses the fills. 0.39.0: `alembic downgrade 0032`, loses categories and notes too.

**Return to 0.38.1.** This deletes the recorded water history. The older version does not start while the database is still on migration 0032, so the order matters:

1. Make a database backup.
2. Revert the changes since that version on GitHub, but do not redeploy yet.
3. On the server: `docker exec rvcc-api-1 alembic downgrade 0031` (removes only the water tables). Do not restart the stack in between, or the migration is applied again.
4. In Portainer, click **Pull and redeploy**.

If step 3 was missed and the server does not start, restore the backup made **before** the update, or bring the newer version back and repeat.
