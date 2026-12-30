# Household presence and Pet Mode

RVCC can tell from the Wi-Fi whether somebody is in the RV. While everyone is away, Atlas uses the iPhones and keeps the speakers quiet, except for critical alerts. After you leave he looks around the RV once, and if you like he welcomes you back. **Pet Mode** watches the temperature and power while an animal is alone.

Nothing here can operate equipment. Presence has no automation trigger and makes no Home Assistant service call, so a phone that loses its Wi-Fi can never move an awning or switch anything.

## Set-up
1. **Settings › Presence › Add a person.** Choose their phone from the network list. Until somebody is set to *Enabled* with a phone, Atlas speaks as before.
2. On each iPhone: **Settings › Wi-Fi › (i)** next to the RV's network, **Private Wi-Fi Address: Fixed** (or Off), not Rotating. Connect once afterwards.
3. Choose how each person counts:

| | At home | Gone |
|---|---|---|
| **Enabled** | somebody is home | needed for "everyone is away" |
| **Optional** | somebody is home | nobody waits for this phone |
| **Not followed** | ignored | ignored |

Only phones chosen here count. TVs, tablets, appliances and network equipment never do. One person can have several phones, and a phone several addresses (one for each Wi-Fi name). When a phone comes back with a new private address, RVCC recognises it by its name, if that name is unique, counts it, and asks an admin to confirm it.

## How it decides
RVCC reads what its other modules stored already. It sends no pings and does not ask the router or the UniFi controller more often.

| Evidence | Meaning |
|---|---|
| Associated with an access point (UniFi) | here |
| Online in the GL.iNet client list | here; ignored for phones on the access points when UniFi reports and disagrees |
| Router reached it in the last 150 seconds | here |
| Home Assistant tracker you chose says *home* | here; *not home* proves nothing |
| Recent traffic | only moves "last seen" |
| DHCP lease, stale neighbor entry, no answer to a ping | nothing |

- **Home:** at least one phone was seen for 30 seconds.
- **Away:** all *Enabled* phones were gone for 10 minutes, and the monitoring worked all that time. When only the router can tell it takes 20 minutes, because it notices sleeping phones less reliably.
- **Not sure:** neither the access points nor the router report, or an *Enabled* phone was never seen. Atlas then behaves as when everyone is away.
- **By hand:** adults can set Home or Away on the Presence page. It ends by itself (4 hours unless you choose differently).

After a restart or an outage the waiting time starts again, so neither looks like a departure. All times can be changed.

**Limits.** A phone that is switched off or has Wi-Fi turned off looks like a phone that left. Somebody without a listed phone is not noticed: set Home by hand. A Home Assistant tracker that uses GPS is only right while the RV is at the place Home Assistant calls home.

## Where Atlas speaks

| Message | Home | Away | Not sure |
|---|---|---|---|
| Information, warning, urgent | Sonos + iPhone | iPhone | iPhone |
| Critical | Sonos + iPhone | Sonos + iPhone | Sonos + iPhone |
| Good morning, welcome home | Sonos | silent | silent |

- Screens and the history always go on. Critical alerts repeat and escalate as before.
- Who gets what on a phone is still set under Settings › Notifications. While away, phones also get *information*, because nobody can hear it. This only applies to categories nobody changed: a level chosen for the household or by a person stays.
- A phone that can't be reached does not make the speakers talk to an empty RV. Only critical alerts do.
- Tests, typed announcements, *Say again*, automations started by hand and talking to Atlas always work.

## When everyone has left
RVCC checks: leaks, running water, a running freshwater fill, open urgent alerts, open doors, shore power, the temperature inside, awnings, and wind and storms. If something needs attention, one message goes to the phones. Otherwise nothing is sent, unless *Also say so when all is well* is on. The history also shows what could not be checked. Shore power only counts as a problem when it was there within the last day, so camping without hookups does not cause a message.

*Check now* on the Presence page does the same before you go and tells nobody else.

## When somebody is back
*Welcome home* is off by default. It is said once per return, after at least an hour away, and waits a minute so that a family arriving together is greeted once. It mentions shore power that dropped and warnings that came up. The speakers' quiet hours apply. Names of people are not said, apart from the one name you enter for Atlas to use.

## Privacy
Everybody can keep their coming and going private on the Presence page. Every screen then only shows the name, also on the wall display and in the history. Admins still see the state of the phone under Settings › Presence. Nothing about presence is sent to OpenAI or any other service.

## Pet Mode
> **Pet Mode does not replace an independent temperature alarm.** RVCC, Home Assistant and the internet connection all have to work for an alert to reach you. If the RV loses all power, nothing arrives. Use a separate monitor with its own battery and cellular connection as well.

An adult turns it on and off, on the dashboard card or the Presence page. It never turns itself off, also not when you come home. Every minute it looks at:

| Problem | Alert |
|---|---|
| 80 °F or more, or 50 °F or less, in any room | urgent |
| 85 °F or more, 40 °F or less, or too warm without shore power | critical |
| Temperature climbs 4 °F within half an hour and nears the limit | warning; critical without shore power |
| No temperature for 5 minutes | urgent; critical without shore power |
| Shore power off, no power from the inverter, battery at or below 12.0 V | urgent |
| Shore power can't be read | warning |
| Air conditioner off or not reporting, if you entered its entity | warning; urgent when it is warm |

Urgent alerts repeat every 5 minutes until somebody marks them as seen. If nobody does within 15 minutes they become critical. Critical alerts repeat every 2 minutes until the problem is over, on phones and speakers. When all is well again you get one message. All numbers are under Settings › Presence. Without an air conditioner entity, only the temperature shows whether it cools. RVCC can't turn it on.

The Pet Mode tile lists what is missing, for example a phone without critical alerts. **Test it before you rely on it:** turn it on, set *Too warm* below the current temperature for a moment, and check that the alert arrives on the phone while it is on cellular.

## Deploying
The migration adds four tables (`presence_people`, `presence_devices`, `presence_state`, `presence_events`) and changes no existing one.
1. On Osiris: `rvcc-update`. The migration runs by itself.
2. Set up as above. Then leave with all phones, or set Away by hand, and check that a warning stays off the speakers.

## Going back
**Quickest:** turn off *Quiet speakers while nobody is home*, or the Household presence module under Settings › Modules. Atlas then speaks as before. Turning the module off also stops Pet Mode.

**To an older version:** make a backup, undo the presence migration with `docker exec rvcc-api-1 alembic downgrade <the migration before it>`, then deploy the older version. This deletes the presence settings of people and phones and the presence history, nothing else.
