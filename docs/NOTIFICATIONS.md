# Notifications

Atlas tells people things on their phones, in RVCC and on the speakers. One service on the RV server (`rvcc/modules/notifications`) does this for every module, without a browser being open. Since 0.45.0.

## What it sends
- **Every RVCC alert** (tanks, propane, leaks, power, internet, weather, maintenance, water, awnings) at its own priority. Alerts are still shown and spoken as before; this adds phones.
- **Messages from modules**, such as progress while a tank fills. These also use the speakers from Modules › Announcements.

Modules decide what is true and how urgent it is. Atlas only words it. Info and warnings use his library and personality settings (Settings › Atlas). **Urgent and critical messages always keep plain words**, and never wait for Atlas or for AI. If Atlas has no fitting words, the plain ones are sent.

## Set up
1. The phone needs the Home Assistant app, signed in, with notifications allowed. No new account, port or service is needed.
2. **Settings › Notifications › Add a person**: choose the user, then *Add* next to the phone. If it isn't listed, tap *Look again*.
3. For alerts that sound on a silent iPhone: turn on *Critical alerts* for that phone, and on the iPhone allow Settings › Notifications › Home Assistant › Critical Alerts.
4. *Address that opens when you tap a notification*: the address of RVCC that also works away from the RV.
5. Tap **Test notification**, **Test critical** and **Test spoken announcement**. Repeat the first with Wi-Fi off on the phone.

The Home Assistant user of RVCC must be allowed to call `notify.mobile_app_*`.

## Accepted is not received
Home Assistant answers as soon as it took a message. It doesn't tell RVCC whether Apple or Google delivered it. The history therefore says **Accepted by Home Assistant, not confirmed by the phone**. It says **Opened on the phone** once somebody tapped the message, which needs the address in step 4.

## Rules
| | |
|---|---|
| Duplicates | One message per event. The same one isn't sent again within 10 minutes (setting); one that gets worse is sent at once. |
| Failures | Tried again after a growing pause, up to 6 times (setting). Restarting the server doesn't lose or double anything that waits. |
| Outdated | A message that is over, or was replaced by a newer one, is not sent any more. |
| Repeats | Urgent warnings of a module repeat every 60 seconds (setting) until the module says it is over. *Seen* is recorded, but doesn't stop them if the danger goes on: seen doesn't mean that the water stopped. |
| No internet | Push needs the internet, both in the RV and on the phone. Without it, RVCC and the speakers still work, warnings are said in the RV, and a message that is still true goes to the phone when the connection is back. |
| Quiet hours | Per person, for phones. Urgent and critical come through unless you choose otherwise. Speakers have their own quiet hours. |
| Categories | A lowest priority for the household, and per person if they want. |

Everybody can change their own preferences under **Notifications**. Only admins add phones.

## Limits
- An iPhone doesn't replace an earlier *critical* notification with a newer one, so repeats pile up there until they are cleared. If Home Assistant doesn't answer in time, a critical message may arrive twice.
- Removing a finished message from a phone is a request. It can fail if the app hasn't been used for a while.
- *Solar production* and *Travel checklists* are prepared categories; nothing reports to them yet.
- Not shown in TV Mode.
- RVCC cannot stop water or switch anything through notifications.

## For modules
```python
from rvcc.modules.notifications import Notice, notify, resolve
await notify(session, registry, Notice(module="water", key="water:fill:1:target", group="water:fill:1", severity="critical",
                                       title="Fill target reached", text="Shut off the water now.", repeat_seconds=60, ack_stops=False))
await resolve(session, "water:fill:1")
```
Both write in the caller's transaction, don't commit, don't raise and don't wait. A worker sends within about a second. Call `notify` again with the same key on every reading while it is still true: that refreshes it, and a repeating one ends by itself when nobody refreshes it. `own_alerts("water:fill_")` says that a module notifies for those alerts itself.

RVCC only calls `notify.mobile_app_*` with a title, a message and display options. Phone commands of the app (such as `command_*` or a location request) are refused.

## Deploying 0.45.0
Migration 0036 adds three tables (`notifications_recipients`, `notifications_items`, `notifications_deliveries`) and changes no existing one.
1. Back up the database first: *Backups* in [DEPLOYMENT.md](DEPLOYMENT.md).
2. Portainer: **Pull and redeploy**. The migration runs by itself.
3. Set up as above. No phone gets anything until one is added.

## Going back
**Quickest:** turn off *Atlas notifications* in Settings, or the Notifications module. Everything else goes on as before.

**Return to 0.44.0** (deletes the notification settings and history, nothing else). The older version doesn't start while the database is on migration 0036, so the order matters:
1. Make a database backup.
2. Revert the change on GitHub, but don't redeploy yet. Newer migrations must be undone first.
3. `docker exec rvcc-api-1 alembic downgrade 0035`. Don't restart the stack in between.
4. Portainer: **Pull and redeploy**.
