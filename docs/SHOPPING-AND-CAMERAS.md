# Shopping lists and Security & Cameras

Both modules (0.15.0) work only through Home Assistant (Argus). They use the Home Assistant module's
address, token, REST client and WebSocket. RV Central never connects to Buy Me a Pie or Blink
itself, and the browser never sees the Home Assistant token. Each module can be turned on or off
in **Modules**, and its dashboard card can be hidden under **Customize**.

## Shopping lists

Needs the custom **Buy Me a Pie** integration (v0.1.4) in Home Assistant.

**Which lists.** Every `todo.*` entity with a `source_list_id` attribute is a list, named by
`source_list_name` (today: `todo.buymeapie_groceries`, `todo.buymeapie_thing_to_fix`,
`todo.buymeapie_home_depot`). Under **Modules › Shopping lists › Settings** you can hide lists,
choose the default list (opens first, shows on the dashboard), add other todo lists by entity id,
choose who may edit (default: members and up) and how many items the dashboard card shows. Each
device remembers the list last opened on it.

**Reading.** A list is `todo.get_items` (needs_action and completed) joined by uid with the
entity's `item_metadata` (`group_id`, `amount`, `color`). Quantities are text (`2`, `2 lb`,
`1 gallon`). The category palette comes from `buymeapie.get_categories` in Buy Me a Pie's own
order (7, 6, 5 … 1, 8 … 28, then 0 = uncategorized, without a colour). Items are grouped in that
order and sorted A–Z inside each group.

**Staying in sync.** The integration polls Buy Me a Pie about every 30 s. RV Central reads a list
again whenever Home Assistant's WebSocket reports any change to the list entity (renames and
category changes do not change the count), after every write, and every `refresh_seconds`
(2 minutes) as a fallback. The last list read is kept in the database: when Home Assistant is down
the screen keeps it, marked **Stale**, never empty.

**Writing.** Add: `buymeapie.add_item` with `Name:quantity` (category chosen by the integration,
or the one picked with "remember"). Check off / put back, rename and quantity: `todo.update_item`
by uid (`status`, `rename`, `description`). Category: `buymeapie.set_item_category`. Delete:
`todo.remove_item`. The screen changes at once, then shows the list Home Assistant returns. If an
edit has two steps and the second fails, the message says which part was saved. Adding is never
retried automatically, and the same tap sent twice is added once. Purchased items are never deleted
automatically.

**Autocomplete** uses `buymeapie.search_products` 250 ms after typing stops; picking a suggestion
uses its own spelling. With no suggestions (or Buy Me a Pie unreachable) a new product is still added.

## Security & Cameras

Needs Home Assistant's **Blink** integration.

**Entities** (Modules › Security & Cameras › Settings): Front `camera.outside_front`, Back
`camera.outside_back`, Front Door `camera.outside_front_door`, Sync Module
`alarm_control_panel.blink_rv_home`. Names, entities, order, dashboard counting and low-battery
alerts are editable. Other cameras whose `brand` is Blink are shown too (turn off "Also show other
Blink cameras" to stop that) and can be added to the list.

**What is shown.**
- Sync Module: connectivity from its `status` attribute and armed/disarmed from its state, kept
  apart, plus firmware and local storage. Read only: arming and disarming are not available.
- Camera tiles: last image at its own aspect ratio (tap to enlarge), the picture's age, `battery`
  (`ok`/`low`) as the battery status with a low-battery warning, Wi-Fi (dBm) or Sync Module signal,
  temperature and motion detection.
- **Advanced details**: raw `battery_voltage` (looks like hundredths of a volt, scale not verified)
  and raw `battery_level` (the doorbell's `1` is not 1 %), firmware, last recording, number of
  recent clips, image size and every time below. No battery percentage is calculated anywhere.
  Null attributes show as unavailable, never 0. An idle camera state is not taken as "online".

**Times kept apart.** Picture taken = the `ts` in the `thumbnail` URL (the only capture time shown
as such). Also: when RV Central last downloaded the image, when the image bytes last changed, when
Home Assistant last updated the entity, and the last manual snapshot request. Home Assistant's
`last_updated` is never used as the capture time.

**Battery-friendly defaults.** On every change Home Assistant reports for a camera, the cached
thumbnail time is compared with the stored image's and the image is downloaded from
`/api/camera_proxy/<camera>` when it changed. In addition, every `check_seconds` (60 s) each camera's
image is re-read from Home Assistant and kept if its SHA-256 differs, because a picture taken in the
Blink app or Home Assistant can arrive without a new thumbnail time. Both only read Home Assistant's
copy: no camera is woken. The last good image is kept in the database (a failed download keeps it)
and served with its hash in the URL (`/api/cameras/<key>/image?v=<hash>`, `no-cache`). No automatic
captures, no streaming, no recordings or clip downloads.

If the image changed but the thumbnail time did not, the screen says **Received** with the time the
new image arrived instead of claiming a capture time.

**Capture (request and verify, 0.15.3).** RV Central notes the thumbnail time and image hash and
answers at once. A background task sends `blink.trigger_camera` once, with its own timeout
(`capture_request_timeout_seconds`, 120 s). Meanwhile it reads the camera's state from Home Assistant
every `capture_metadata_poll_seconds` (10 s) and downloads the image every `capture_image_poll_seconds`
(15 s), or at once when the thumbnail time changes, for up to `capture_timeout_seconds` (360 s). Only a
different image (SHA-256) confirms the capture, even if the request timed out; a new thumbnail time
with the old picture keeps it waiting. Real testing on 2026-12-15 showed Home Assistant can take
several minutes to receive the new thumbnail from Blink, and HA has no Blink polling setting in its UI.
States: Requesting capture… → Waiting for new image… (request accepted) or Request timed out —
checking for new image… → after `capture_sync_notice_seconds` (30 s) Capture requested — waiting for
Blink synchronization. → Capture confirmed. / Waiting for updated snapshot (time ran out; not a
failure) / Capture request rejected. (Home Assistant refused it). After the window the regular 60 s
refresh keeps reading the image, and if it changes the capture is marked confirmed then. Neither
`blink.trigger_camera` nor `homeassistant.update_entity` is ever sent again automatically. One request
per camera at a time, at most one per `capture_min_interval_seconds` (60 s). **Capture all** asks one
camera after another. Members and up may capture by default (`capture_role`); `view_role` decides who
sees the cameras. Every step is logged under `rvcc.cameras` (no tokens).

**Floorplan.** The cameras page shows the RV floorplan uploaded for Compass Connect. Admins use
**Place cameras** to put the icons; positions are percentages in the camera settings. Tapping an icon
(also on the Lighting page and the dashboard floorplan card) shows the snapshot and status.

**Dashboard card** "Security & Cameras": cameras counted, low batteries, Sync Module connectivity,
armed state.

**Alerts** (setting `alerts`): a camera reporting `battery: low`, and a Sync Module whose status is not online.
