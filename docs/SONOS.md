# Sonos Now Playing

The **Sonos** module adds a *Now Playing* card to the Control Center dashboard. It works only through the
Home Assistant module; RV Command Center never talks to Sonos or Spotify directly.

## Setup
1. Modules › Sonos is on by default. Under **Speakers on the Now Playing card**, keep or change the list
   (default: `media_player.kitchen_kitchen` Kitchen, `media_player.outside_outside` Outside). Only listed
   speakers are shown, so TVs and other media players never appear.
2. Optional: **Who can use the playback controls** (default member) and **Who can see Now Playing** (viewer).
3. Optional: **Spotify account owner** — a name shown next to Spotify. This is a reserved field: RV Command
   Center does not identify accounts (Spotify ids in `media_content_id` change between playback sessions).
4. Customize the dashboard to place the card (Normal, Wide or Full width all work; it also fits phones).

## How it works
- States and attributes (`media_title`, `media_artist`, `media_album_name`, `media_playlist`, `media_duration`,
  `media_position`, `media_position_updated_at`, `entity_picture`, `source`, `volume_level`, `is_volume_muted`,
  `shuffle`, `repeat`, `group_members`, `supported_features`) come from the shared Home Assistant cache, kept
  current by its WebSocket subscription (polling while that is down).
- Progress is computed in the browser while playing (corrected for the screen's clock) and frozen while paused;
  there are no requests for progress.
- **Auto** shows the playing speaker (a group's leader first). Choosing a speaker, or using its controls, keeps it
  selected until Auto is tapped or the card is left alone for 15 minutes.
- Controls call `media_player.media_play_pause`, `media_next_track`, `media_previous_track`, `volume_set`
  (percent ÷ 100), `volume_mute`, `shuffle_set`, `repeat_set` and `media_seek`, only when the speaker's
  `supported_features` offers them. Volume is per speaker, also in a group.
- Artwork: the server fetches `entity_picture` through Home Assistant's `/api/media_player_proxy/<player>` with
  its token in the header and serves it at `/api/sonos/players/<player>/artwork?v=<version>`. The version changes
  when the artwork does. Neither token is sent to the browser.

## On the floorplan

Each listed speaker can be placed on the RV floorplan (Compass Connect): open the Compass page's floorplan, tap **Place icons**, pick "Speaker: Kitchen" and tap its spot. While a speaker plays, its icon turns teal, pulses and shows small moving equalizer bars; paused, idle or unavailable speakers stay grey (dashed when unavailable). Tapping the icon shows what it plays and, for people with the control role, a Play/Pause button. Positions are stored with each speaker in the Sonos settings (`PUT /api/sonos/positions`, admin), as percentages, so they survive a replaced floorplan image.

## What it never does
Play media, group or ungroup speakers, change the source or turn players off. Spoken announcements (Announcements
module, `play_media` with `announce: true`) and Home Assistant automations keep working as before.

## API
- `GET /api/sonos/current` — the listed speakers with what they play, `can_control`, `server_time`.
- `POST /api/sonos/players/{entity_id}/command` — `{"action": "play_pause|next|previous|volume|mute|shuffle|repeat|seek", "value": …}`.
- `GET /api/sonos/players/{entity_id}/artwork?v=…` — the current artwork image.
