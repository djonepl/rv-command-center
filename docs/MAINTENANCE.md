# Maintenance

Keep track of what each vehicle needs and when. Open **Maintenance** in the menu.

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

## Service log

Tap **Done** on an item (or **Log service** on the vehicle) to record work: the date, odometer, hours, who did it, cost and notes. One entry can cover several items (for example an annual service). The items it covers count as done on that date and reading. Editing or deleting an entry recalculates them. **Service log** shows the history with the total cost.

## Reminders

- The **Maintenance** page lists what needs attention at the top.
- The **Maintenance** dashboard and wall display card shows overdue and due-soon items, or the next item coming up.
- Overdue items also appear on **Alerts**. Under **Modules > Maintenance**, "Show on Alerts" can be `overdue` (default), `due_soon` (due soon as info, overdue as warning) or `off`.

Due dates are checked every hour (a setting), and right away whenever you change a vehicle, item, reading or service.

## For notifications later (Home Assistant and others)

Nothing extra is needed in this module to send notifications:

- Each time an item becomes due soon or overdue, the server emits one `maintenance.due_soon` or `maintenance.overdue` event, and `maintenance.ok` when it is serviced. The payload has `item`, `vehicle`, `status`, `detail`, `due_on`, `days_left`, `distance_left`, `distance_unit`, `hours_left` and a ready-to-send `message`, for example "Oil change for Tow car: Overdue by 300 mi."
- `GET /api/maintenance/reminders` (or `?level=overdue`) returns the current list in the same shape, for polling (for example a Home Assistant REST sensor).

## Roles

Everyone can view. Members can update the odometer and hours. Adults can add and edit vehicles, items and the service log. Admins can add and remove the demo vehicles.
