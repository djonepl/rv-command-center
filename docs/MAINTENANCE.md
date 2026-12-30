# Maintenance

Keep track of what each vehicle needs and when, plus general reminders around the RV such as the water softener, water filters or cleaning the ceiling vent fans. Open **Maintenance** in the menu.

## Vehicles

Add anything that needs servicing: the RV, a tow car, a trailer, a generator, a boat. For each one choose:

- **Odometer**: miles, kilometers, or none (a trailer or generator may have none).
- **Hour meter**: turn on for engine or generator hours.

Type the current odometer or hours on the vehicle's card and tap **Update** whenever you think of it (members and up can do this). The app uses recent readings to estimate how much you drive, so mileage items get an approximate due date.

## Maintenance items

An item repeats every so often: by time (days, weeks, months or years), by distance, by engine hours, or any mix. **Whichever comes first** decides when it is due. Examples:

| Item | Every |
| --- | --- |
| Engine oil and filter | 12 months or 5,000 mi |
| Generator oil | 1 year or 150 h |
| Roof and seal inspection | 6 months |
| Tires (age) | 6 years |
| Tire rotation | 7,500 mi |

When you add an item, fill in **Last done** (the date, and the odometer or hours) so the app knows when it is next due. Until then it shows "Set when it was last done".

Each item is **Due soon** within the reminder lead and **Overdue** once past. The default leads are 14 days, 500 miles (or km) and 10 hours; change them under **Modules > Maintenance**, or per item under "Remind earlier or later". Tick **Paused** to stop reminders for an item without deleting it.

## General reminders (not tied to a vehicle)

Tap **Add reminder** at the top of the page for anything that isn't a vehicle:

| Reminder | Every |
| --- | --- |
| Water softener salt / regenerate | 4 weeks |
| Replace water filters | 3 months |
| Clean ceiling exhaust vent fans | 3 months |
| Sanitize fresh water tank | 6 months |

They repeat by time only, and live together in one **Reminders** card above the vehicles. Fill in **Last done** so the app knows when the next one is due. Tap **Done** to mark one done today (it is logged in the card's **History**); use **Log done on another date** to pick the date or add notes. They show in Needs attention, on the dashboard card and on Alerts exactly like vehicle items, without a vehicle name ("Water softener salt: Overdue by 3 days.").

Unless you set it per reminder, a reminder becomes **Due soon** at most a quarter of its interval ahead (7 days for a 4-week reminder) instead of the 14-day default, so short household reminders don't sit in "due soon" half the time.

## Service log

Tap **Done** on an item (or **Log service** on the vehicle) to record work: the date, odometer, hours, who did it, cost and notes. One entry can cover several items (for example an annual service). The items it covers count as done on that date and reading. Editing or deleting an entry recalculates them. **Service log** shows the history with the total cost.

## Documents

Open a vehicle's **Service log** to add invoices, manuals or pictures: under the service they belong to, or at the top for the vehicle itself (registration, manuals). PDF, JPEG, PNG or WebP, up to 12 MB (pictures 8 MB). They are kept in the database, so the normal backup has them. Deleting a service entry keeps its documents with the vehicle. Members and up can open them, adults can add and delete.

## Reminders

- The **Maintenance** page lists what needs attention at the top.
- The **Maintenance** dashboard and wall display card shows overdue and due-soon items, or the next item coming up.
- Overdue items also appear on **Alerts**. Under **Modules > Maintenance**, "Show on Alerts" can be `overdue` (default), `due_soon` (due soon as info, overdue as warning) or `off`.

Due dates are checked every hour (a setting), and right away whenever you change a vehicle, item, reading or service.

## For notifications later (Home Assistant and others)

Nothing extra is needed in this module to send notifications:

- Each time an item becomes due soon or overdue, the server emits one `maintenance.due_soon` or `maintenance.overdue` event, and `maintenance.ok` when it is serviced. The payload has `item`, `vehicle`, `general` (true for a general reminder), `status`, `detail`, `due_on`, `days_left`, `distance_left`, `distance_unit`, `hours_left` and a ready-to-send `message`, for example "Oil change for Tow car: Overdue by 300 mi."
- General reminders are added with `POST /api/maintenance/general/items`; `POST /api/maintenance/items/{id}/done` marks any time-only item done today (or on `performed_on`).
- `GET /api/maintenance/reminders` (or `?level=overdue`) returns the current list in the same shape, for polling (for example a Home Assistant REST sensor).

## Roles

Everyone can view. Members can update the odometer and hours. Adults can add and edit vehicles, items and the service log. Admins can add and remove the demo vehicles.
