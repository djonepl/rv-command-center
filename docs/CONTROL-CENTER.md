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

## Setting up equipment

Admins open **Control Center > Equipment**. Nothing about your RV is built in: add only the tanks, batteries and sensors you have.

- **Add demo equipment** fills the list with a typical set (house battery, solar, shore power, four tanks, temperatures, a leak sensor and a door) so you can see the dashboard working. Edit or delete them freely.
- **Type** decides how the value is shown: tank, battery, power flow, voltage, temperature, humidity, leak sensor, door sensor, or status text.
- **Alert thresholds** are optional. Enter them in your display units (°F or °C, set under Modules > Control Center). For example, a black tank might warn at 75% and be critical at 90%; a fridge might warn at 41°F.
- **Source** is for later. When a real integration is added, it reads the value from this address (for example a Home Assistant entity id).
- Use the arrows to set the order equipment appears in on cards.

## Stays

**Stays** (in the main menu) holds campground reservations. Adults and admins can add, edit and cancel them; everyone can see them.

Check-in and check-out times are entered **in the campground's own time zone**, which you pick for each stay. Countdowns are then right even when the RV crosses a time zone on the way, or the server's clock is set to another zone. The dashboard card shows nights left and the check-out countdown during a stay, and the next stay otherwise.

## Alerts

Alerts are raised automatically from equipment thresholds and weather warnings, and clear themselves when the condition goes away. Tap **Seen** to acknowledge one; if it gets worse (warning to critical) it needs acknowledging again. **Control Center > Alerts** keeps the history.

Weather alerts are supplemental. Never rely on them as your only severe weather warning.

## Your dashboard

**Customize** on the dashboard lets each person hide cards and change their order. Layouts are saved per account, so the wall tablet's account can have its own.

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
