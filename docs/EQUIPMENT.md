# Equipment: RV, truck and scale weights

Open **Equipment** in the menu. It has four tabs.

## RV

The RV's sizes, weights, tanks and notes, as before in *RV info*. They start as Grand Design's published figures. An admin can change all of them with **Edit**. Tick "I read the GVWR and axle rating from the RV's own label" once you have.

**Tires** starts with the tires that were on the RV when it was added, and is changed with **Edit** too. "Pending verification" next to the recommended cold pressure goes away once you tick that you verified it. These are entered figures. What is in the tires right now is not shown yet, see [TPMS.md](TPMS.md).

## Truck

Tap **Edit** and fill in what you know. An empty field is shown as "Not entered" and is never guessed. Next to every number you can say where it comes from:

| Source | Use it for |
| --- | --- |
| From the label | the sticker on the door frame, the hitch's own plate |
| Measured | tape or scale |
| Published | brochure, website |

Atlas says so when a rating is not confirmed from a label. VIN, plate, registration state and purchase date are only shown to adults and admins.

**Maintenance** at the bottom connects the truck to the Maintenance module. Pick the truck if it is already there, or add it. Maintenance keeps the mileage, intervals (by miles or time), reminders, service log and documents, and both pages show the same data.

## Weight Records

**Add weighing** takes one scale ticket. Leave out what is not on the ticket. "Fill in the tank levels from now" copies the tank sensors.

For the **pin weight**, weigh twice with the same fuel, passengers and cargo in the truck:

1. Hitched, with separate steer, drive and trailer axle weights.
2. The truck alone. Enter it on the same record ("Truck alone, same visit"), or as its own weighing and pick that one.

Then tick that the load was the same. RVCC does not calculate a pin weight without that, or when the fuel levels of two weighings differ by more than 10 points.

## Combined Rig

- **Size when hitched** is only what you measured. The two lengths are never added, because the RV overlaps the truck's bed.
- **Weights** of the latest hitched weighing, or another one you pick.
- **Remaining capacity** compares them with each rating.

| Figure | How it is calculated |
| --- | --- |
| Truck, hitched | steer + drive |
| Pin weight | truck hitched − truck alone |
| Trailer | trailer axles + pin weight |
| Remaining | rating − weight |

"Nearly full" starts at 95% of a rating. "Can't tell" names what is missing. RVCC never says that the rig is safe: it only compares one weighing with the ratings you entered.

## Asking Atlas

"How tall is our rig?", "How long are we when hooked up?", "How much payload do we have left?", "How much does our truck weigh?", "What is our rear axle rating?", "When is my next oil change?", "How much did we weigh at the last CAT Scale?", "How much additional weight would a full freshwater tank add?", "Are we overweight?", "What's our pin weight?"

The remaining payload is the truck's GVWR minus what its axles carried at the last hitched weighing. A gallon of water counts as 8.34 lb. For the oil change, Atlas looks for the word in the names of your maintenance items.

## Who can do what

Everybody who signs in can look. Members and up can open scale tickets. Adults add and change weighings. Admins edit the RV, the truck, its photo and the rig's measurements.

Pictures are made smaller before upload, which also removes the location a phone stores in them. Everything is in the database and part of the normal backup.
