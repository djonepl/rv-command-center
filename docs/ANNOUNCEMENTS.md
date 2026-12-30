# Announcements

The **Announcements** module (0.17.0) speaks alerts on Home Assistant speakers. It is "Option D"
of the alert architecture: a separate module that listens to the Alerts module's events. It does
not change how alerts are raised, escalated, cleared or acknowledged, and it adds no rules or
thresholds of its own.

It is **off after installation**. Turn it on under **Modules › Announcements** once the speakers
are set up. Turning it on never announces alerts that were already active.

## What is verified on Argus

| | Value |
|---|---|
| Home Assistant | Argus, `http://10.100.0.20` (address and token from the Home Assistant module) |
| Text-to-speech | `tts.piper` (Piper, fully local) |
| Speaker | `media_player.kitchen_kitchen` (Sonos) |

The call RV Command Center sends, the same one tested by hand in Home Assistant:

```yaml
action: media_player.play_media
target:
  entity_id: media_player.kitchen_kitchen
data:
  announce: true
  media_content_type: music
  media_content_id: "media-source://tts/tts.piper?message=Attention.%20Your%20gray%20water%20tank%20is%20full."
  extra:
    volume: 40
```

With `announce: true` the Sonos lowers the music, speaks the message at the announcement volume and
then resumes the music. The kitchen speaker with Piper is the default destination; all of it is
editable.

> A successful answer from Home Assistant means it **accepted the playback request**. It does not
> prove that the speaker played it or that anyone heard it. History says "Accepted by Home
> Assistant", never "played".

## Set-up

1. **Modules › Home Assistant**: address and token set, entities discovered (the speaker and TTS
   pickers read the entity cache).
2. **Modules › Announcements**:
   - **Speakers**: add one per media player. Pick the media player and TTS entity from the list
     (typing works too), optional language, volume (or "keep the speaker's volume"), which
     severities to announce, optional module filter, quiet hours, cool-down, "say when an alert
     clears", repeats for critical alerts, and an optional message of its own.
   - Press **Test this speaker** (after saving). A test also works on a speaker that is turned off,
     so it can be tried first.
   - The fields above the speakers are the message templates and general settings.
3. Turn the module on.

## Messages

Templates can use `{title}`, `{detail}`, `{severity}`, `{module}`, `{entity}`, `{destination}`
(and `{message}` for manual announcements). Unknown placeholders are refused when saving; nothing in
a template is evaluated. Empty parts are tidied up ("Attention. Gray tank full." when there is no
detail), control characters are removed, and messages are cut at 300 characters. The text is
fully URL-encoded into the media-source URL.

| Template | Default |
|---|---|
| Info alert | `{title}.` |
| Warning | `Attention. {title}. {detail}` |
| Critical | `Warning! {title}. {detail}` |
| Reminder (repeat) | `Reminder. {title}. Please acknowledge the alert.` |
| Cleared (recovery) | `Resolved. {title}.` |
| Manual | `{message}` |

A speaker's own message, when set, replaces the severity template for new and escalated alerts.

## When something is announced

- **New alert** (`alert.raised`): every enabled speaker whose severity and module filters match.
- **Escalation** (the alert gets worse, `alert.raised` again): announced again, even inside the
  cool-down.
- **Same alert again at the same level** (a repeated check, or the outbox delivering an event twice):
  nothing. Handled event ids and the highest severity announced per alert and speaker are stored.
- **Cool-down** (default 10 min, per speaker): an alert that clears and comes straight back (same
  alert key) is not announced again within the cool-down. Shown in history as skipped.
- **Nobody home:** only critical alerts are spoken ([PRESENCE.md](PRESENCE.md)).
- **Quiet hours** (per speaker, local time of the RV, may run across midnight such as 22:00–07:00):
  only critical alerts and their reminders play (or nothing, if set so). Skipped ones are recorded
  and not played later.
- **Cleared** (`alert.cleared`): anything still waiting for that alert is dropped. With "say when an
  alert clears", speakers that actually had the alert accepted say "Resolved. …". Nothing is said for
  an alert nobody heard.
- **Acknowledged** (`alert.acknowledged`, "Seen" or the bell): anything still waiting for that alert
  is dropped and reminders stop.
- **Reminders**: with "repeat critical alerts until acknowledged" a critical alert is repeated every
  N minutes (default 5) up to M times (default 3) while nobody has acknowledged it.
- Right before playing, the alert is checked once more, so nothing plays after it cleared or was
  acknowledged.

Never announced: alerts that were active before the module was turned on, events older than
**max_event_age_seconds** (120 s, for example after a restart or an outage), and anything to do with
browsers (a browser reconnecting changes nothing; browsers never trigger announcements).

## The queue

One announcement at a time per speaker. The waiting order is: tests, critical alerts, reminders,
warnings, manual announcements, info alerts, recoveries; oldest first within each. Home Assistant
does not report when speech ends, so the speaker is kept reserved for an estimate (2 s + 0.45 s per
word + 2 s pause, both settings). Entries waiting longer than **queue_timeout_seconds** (180 s) are
dropped, and at most **max_queued_per_destination** (10) wait per speaker (a more important one
pushes out the least important). Adults can clear the waiting queue on the Announcements page.

## Manual and test announcements

- **Announcements page › Say something**: type a message and press Announce (all speakers that are
  on, or only the ticked ones). Manual announcements ignore filters and quiet hours. Who may do this:
  setting **manual_role** (default adult).
- **Test**: admins, per speaker, on the Announcements page or in settings.

## History

Every announcement is a row in `announcements_deliveries`: speaker, kind (alert, reminder, cleared,
manual, test), alert, severity, message, result and reason. Results: Waiting, Sending, Accepted by
Home Assistant, Failed (with Home Assistant's reason), Cancelled (alert cleared or acknowledged
first, or cleared by a person), Dropped (waited too long, queue full, or from before the module was
turned on), Skipped (quiet hours, cool-down, speaker turned off). Kept for **history_days** (30).

### Speaker log (0.19.0)

The speaker log lists only what was played (result Accepted by Home Assistant), newest first, and
keeps it after the alert clears: the words, when, the speaker, and the alert it came from (with
when that alert cleared). It is in **Alerts › Spoken on speakers** (everyone signed in), at the top
of the Announcements page, and as a "Last said …" line under the dashboard's Alerts card.
**Say again** queues the same words on the same speaker as a manual announcement.
API: `GET /api/announcements/spoken?limit=50`, `POST /api/announcements/deliveries/{id}/repeat`.

## Roles

| What | Who |
|---|---|
| Announcements page: speakers, queue, history | adult and admin |
| Speaker log (Alerts › Spoken on speakers) | everyone signed in |
| Manual announcement, Say again | `manual_role` (default adult) |
| Clear waiting queue | adult and admin |
| Test a speaker, change settings | admin |

## Safety

- Playback goes through the Home Assistant module's server-side client and token. The browser never
  sees the token and cannot send Home Assistant commands.
- The Home Assistant allow-list gained exactly one service, `media_player.play_media`, and its
  values are checked, not only its field names: one `media_player.*` entity; `media_content_id`
  must be a `media-source://tts/tts.<engine>?message=<URL-encoded text>` URL (optional
  `&language=`) or, while Atlas is on, `<RVCC_ATLAS_MEDIA_URL>/clips/<48 hex digits>.wav`, so no other media, files or URLs can be played; `media_content_type` music or
  audio/mpeg; `announce` must be `true`; `extra` may only hold `volume`, a whole number 0–100.
  `tts.speak`, `media_player.volume_set` and everything else stay refused.
- Speaker and TTS entities are validated when saving (`media_player.*`, `tts.*`) and must be in the
  entity cache when playing.
- Announcement problems are isolated: event handlers run in their own database session and never
  raise, so the outbox (and therefore alerts on every screen) is never held up, and a Home Assistant
  failure only marks that delivery as failed.

## Later: wall tablet

Each speaker has a `type` (`ha_media_player` today). A Fully Kiosk tablet destination can be added
as another type with its own player function, without changing the queue, filters or history.

## Tables (migration 0016)

- `announcements_deliveries`: queue and history.
- `announcements_alert_state`: per alert and speaker, highest severity announced, reminders sent,
  when it cleared.
- `announcements_events`: handled event ids (deduplication), kept two days.

## Since 0.27.0
- Alert rules have a **Say it on the speakers** action (speakers + message, or the alert title when empty). A rule with
  that action is not also spoken by the normal alert path, so it is said once.
- Modules can shape their own announcements: Smart devices uses a device's spoken location ("under the kitchen
  cabinet"), its own speakers and message, *Never* to stay silent, and repeats leak warnings until acknowledged.
  See docs/SMART-DEVICES.md.

## Since 0.33.0
- Each speaker has a **voice**: Home Assistant Piper (default) or Atlas, our own offline voice, with Piper as the fallback.
  Critical alerts use Piper unless Atlas is turned on for them (since 0.44.0). See [ATLAS.md](ATLAS.md).
- On Atlas speakers the Atlas module rephrases info alerts, warnings and cleared messages. The history shows the original words too.
- **Say something** has buttons for family messages such as Dinner is ready, for everybody or for some.
- History shows the voice that was asked for, the one that spoke, the time to make it, cache use and the fallback reason
  (migration 0027).
