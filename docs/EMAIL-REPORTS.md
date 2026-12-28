# Email reports

RV Command Center can email two reports through your own [Mailgun](https://www.mailgun.com) account:

| Report | When | Covers |
| --- | --- | --- |
| Weekly | Monday 8:00 by default, in the RV's local time. The day and time are settings. | The seven full days before |
| Stay | At the check-out time of a stay (11:00 when none is entered) on its departure date | Arrival to departure, as the GPS saw them when the trip log linked the place to the stay, otherwise check-in to check-out |

Both show internet use, solar energy, propane, tanks, temperatures, warnings and critical alerts, and the next stays. The weekly report adds where you were, the distance driven and the maintenance to do. A section is left out when its module is off or recorded nothing for the period. A value that was not measured is shown as "no data", never as zero. Propane refills logged in the period are listed with their price.

## Set up Mailgun

The free plan allows 100 emails a day and one custom sending domain, which is plenty for this.

1. In Mailgun, add your domain under **Sending › Domains**. If the domain already receives email, a subdomain such as `mg.example.com` keeps Mailgun's DNS records apart from your mailboxes. You can still send from an address at the main domain.
2. Add the DNS records Mailgun shows (SPF and DKIM) where your domain's DNS is managed, and wait until Mailgun shows the domain as verified.
3. In the domain's settings, open **Sending API keys** and add a key. It can only send, and only for this domain. Mailgun shows it once.
4. In RV Command Center, open **Modules › Email reports**, enter the sending key, the address to send from and, when it differs from the part after `@`, the Mailgun domain. Save.
5. Enter who gets the reports, save, and press **Send test email**.

Choose region `eu` only if the domain was created in Mailgun's EU region.

The key is stored as a secret: it is never shown again and never logged. The reports contain place names and dates, and pass through Mailgun.

## Sending

- **Email reports** in the menu (adults and admins) shows when the next reports go out, previews them without sending, and lists every email. Admins can send a report at once.
- A report that was due while the server was off is still made within 48 hours. Reports from before you turned them on are never sent.
- Without internet, for example while driving, sending is tried again for three days, with the same content.
- When Mailgun refuses an email (wrong key, unknown domain), it is marked failed, shown as an info alert and under Modules, and can be sent again from the list.
- "Sent" means that Mailgun accepted the email. Mailgun's own log shows whether it was delivered.
- Extending a stay before check-out moves its report. Extending it afterwards sends a new one on the new day.

## Adding a section

Sections are functions in `rvcc/modules/email_reports/data.py`. Write one that takes the period and returns a `Section` (rows, daily bars or a list), or `None` when there is nothing to show, and add it to `WEEKLY` or `STAY`.
