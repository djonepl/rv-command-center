This page has three parts: [talking to Atlas](#talking-to-atlas-phase-3a), Atlas's personality (what Atlas says) and [the voice](#the-voice-phase-1) (how it sounds).

# Talking to Atlas (Phase 3A)

Since 0.38.0 there is a golden microphone button on every page. Tap it, ask, and Atlas answers from the RV's own readings, in his voice.

> What's the temperature in the bedroom?
>
> Master bedroom is seventy-five degrees.
>
> And the bunkroom?
>
> Bunk room is seventy-four degrees. Small humans sleep cooler.

**Atlas only looks, with one exception: the stair lights.** Asked to operate anything else, he says that he can't.

> Dim the stairs to 10 percent.
>
> Stair lights on, ten percent. The automatic schedule waits one hour.

"Turn on the stairs", "Turn off the bottom step", "Make the stairs brighter" and "Resume automatic stair lighting" work too, also in Polish. He never goes above 50%, and only people who may control these lights in the app can ask. A request that is unclear, for later ("at sunset"), or also names other equipment changes nothing. See [Stair lights](COMPASS.md#stair-lights-0620).

## Using it

- Tap the button to start. Listening stops when you stop talking, when you tap again, or after 30 seconds. **Cancel** throws the recording away.
- Your words appear above the answer. Tap the pencil to correct them, or type a question instead.
- Short follow-ups work: "And the bunkroom?", "And tomorrow?", "And the other one?".
- **Answers play on** chooses this device, a speaker from the Announcements module, or text only. Each device remembers its choice. Speakers need the role that may make manual announcements.
- If the browser refuses to play sound by itself, a **Play the answer** button appears.
- The clock at the top shows your earlier questions, and lets you forget them.
- English and Polish are recognized. **Answers are always in English**, because Atlas's voice only speaks English.

The microphone opens only after a tap and closes before the answer. Leaving the page or locking the phone stops it.

| Button | Meaning |
|---|---|
| Gold microphone | Ready |
| Blue wave | Listening |
| Turning golden ring | Working |
| Golden bars | Speaking, tap to stop |
| Gray microphone | Speech recognition is not available. Typing works |

TVs never show the button. Wall displays only do when an admin turns it on. Any device can hide it under **Account**.

## What he knows

Status report, fresh water, gray and black tanks (also one by number), propane, battery voltage, shore power, temperatures and humidity by room, weather today and up to a week ahead, doors and hatches, leak sensors, alerts, lights that are on, internet, location, stays, maintenance.

- Built-in rules work out what a question is about. No AI, no internet and no cost are involved. The same question always means the same thing.
- A sensor that doesn't report is said to be not reporting. An old propane or weather reading is only mentioned with its age. A module that is off is said to be off.
- The battery is known by voltage only, so Atlas gives no charge in percent.
- A place is given by name, never as coordinates.
- Everybody hears only about what their role may see.
- Remarks come from the phrase library and follow the settings under **General**. There are none about critical levels. At an intensity of 15% or less there are none at all.
- The first answer of a conversation uses the person's name when their family profile allows it. RVCC finds the profile by **Signs in as** under Family profiles, or by the same name.

He also knows the awnings and whether the RV is ready to leave ([AWNINGS.md](AWNINGS.md#asking-atlas)).

## Set-up on Osiris (Portainer)

Install the speech recognition service `atlas-stt` first. It is a separate container with its own package and README. RVCC works without it, with a gray button and typed questions.

1. **Check the token.** The `atlas-stt` installer puts RVCC's copy in place. If it is missing:

   ```sh
   sudo install -m 0400 -o 10001 -g 10001 /opt/atlas-stt/secrets/token /opt/rvcc-secrets/atlas_stt_token
   ```

2. **Variables.** None are needed when Atlas's voice already works. For other addresses:

   | Variable | Default | Meaning |
   |---|---|---|
   | `RVCC_ATLAS_STT_URL` | `http://atlas-stt:8767` | The speech recognition service |
   | `RVCC_ATLAS_STT_TOKEN_FILE` | `/run/secrets/atlas_stt_token` | RVCC's copy of its token, inside the container |
   | `RVCC_ATLAS_CLIP_URL` | the value of `RVCC_ATLAS_MEDIA_URL` | Where the RVCC server fetches Atlas's sound, if the speakers' address doesn't work from inside the container |

3. **Back up**, then **Pull and redeploy** the stack in Portainer ([how](DEPLOYMENT.md)). With SELinux and `ro,Z` this also gives the new token file its label. On the command line: `make backup && make up`.
4. **Check from inside the container:**

   ```sh
   docker exec rvcc-api-1 python -c "import os,urllib.request as u; print('token readable', os.access('/run/secrets/atlas_stt_token', os.R_OK)); print('health', u.urlopen('http://atlas-stt:8767/health', timeout=3).status)"
   ```

   It should print `token readable True` and `health 200`.
5. Open **Settings › Atlas › Talk to Atlas**. It should say **Connected**. Run the three tests there on the iPhone: microphone, speech recognition, voice.

The microphone needs HTTPS. Open RVCC with its `https://` address, also in the home-screen app.

`atlas-stt` is attached to `rvcc_default` like the renderer, so [the shared network](#the-shared-network) applies to it as well.

## Settings

**Settings › Atlas › Talk to Atlas**: speech recognition on or off with its state, model, languages and times; spoken language; the button and who may use it; how soon silence ends listening; where answers play; how long conversations are kept; and the tests. The recognition test shows the words and nothing else, so a wrong word and a wrong answer can be told apart.

The model is changed on the server, in `/opt/atlas-stt/.env`.

## Privacy and security

- Recordings go from the browser to RVCC over HTTPS and on to `atlas-stt` inside the server. They are never stored, and never leave the RV.
- Questions, answers and recordings are never logged. Another admin can't read them.
- A conversation is kept in memory for half an hour. It is stored in the database only when an admin chooses a number of days, and it is deleted after that. Backups made meanwhile contain it.
- **An answer sent to a speaker is an announcement**, so its text appears in the announcement log like every spoken message.
- Every request needs a signed-in user with the chosen role. Limits per person: 12 questions a minute, one recording at a time, 5 MB.
- Browsers never get a token or an internal address. RVCC fetches the sound itself, only from the configured server and only a clip path it was given.
- Critical alerts are unchanged. Conversations use one of the voice's two slots, so announcements always have one, and answers for speakers wait behind alerts in the queue.

## Turning it off or going back

1. **In the app:** turn off **Talk to Atlas**, or only **Speech recognition**.
2. **Back to 0.37.0:** make a backup, revert the pull request on `main`, run `docker exec rvcc-api-1 alembic downgrade 0030`, then **Pull and redeploy** straight away. This deletes stored conversations and the **Signs in as** links. `atlas-stt` can keep running; nothing uses it.

Migration 0031 adds the table `atlas_chat_turns` and the column `user_id` in `atlas_family`.

## If something is wrong

| You see | Check |
|---|---|
| Gray button, "not set up on the server" | Step 1: the token file is missing or not readable |
| "can't be reached" | `docker ps` for `atlas-stt`, and `docker network inspect rvcc_default` |
| "rejected the server's token" | The copy is out of date: repeat step 1 |
| "still starting" | The model is loading, or downloading the first time: `docker logs -f atlas-stt` |
| The microphone is blocked | iPhone: Settings › Apps › Safari › Microphone. Then reopen the app |
| Words right, answer wrong | Try the name of the room or tank as RVCC shows it |
| Text but no sound | **Test voice**. If it can't fetch the sound, set `RVCC_ATLAS_CLIP_URL` |

## For developers

- `rvcc/adapters/stt.py`: the client for `atlas-stt`. `AtlasClient.fetch` gets a clip.
- `rvcc/modules/atlas/chat.py`: the endpoints under `/api/atlas/chat`, conversations, limits, history.
- `intents.py` turns words into topics (English and Polish rules), `answers.py` turns topics into sentences from live readings, `speech.py` makes one WAV.
- `providers.py` is where OpenAI or a local model (Ollama, for example Qwen) can be connected later. A provider only returns topics from the known list. It never writes an answer and never sees a reading. OpenAI would use the existing key, prices and monthly budget. Neither is connected now, and nothing was installed for them.
- Web: `apps/web/src/modules/atlas/chat/`.

# Atlas's personality

Since 0.35.0 the **Atlas** module chooses Atlas's words. Settings are under **Settings › Atlas** (admins).

> Before: Attention. Grey Tank 1 approaching full. About 2/3 full (66%). The sensor reports in steps.
>
> After: Good morning, humans. Grey tank one is approximately two thirds full. Much washing happening, question?

The dashboard and the alerts keep all technical information. Only the spoken words change.

## How an announcement gets its words

1. A module raises an alert, and the Announcements module decides as before: severity, filters, cool-down, quiet hours, speaker. **None of these rules changed.**
2. A critical announcement keeps its original words and goes out first, with Piper or, when chosen, Atlas's voice. It never reaches the steps below.
3. For a speaker with Atlas's voice, the engine recognises the event (for example `tank.grey.approaching`) and reads the current values from the module that owns them.
4. It picks an approved phrase from the local database, fills in the values and stores the choice.
5. The Atlas renderer and Home Assistant do the rest, exactly as described in Phase 1 below.

Everything here works without the internet. The engine has 1.5 seconds. When it has no answer by then, or anything goes wrong, the original words are spoken.

### Where personality applies

| Announcement | Words |
|---|---|
| Info, warnings, cleared messages on Atlas speakers | Atlas's |
| Atlas can't speak (renderer offline, slow) | Atlas's words, said by Piper |
| Critical alerts and their reminders, on any speaker | Original, always |
| Speakers set to Piper | Original |
| Typed messages, Say again | Exactly as typed or said before |
| Messages written in rules, automations, device settings or a speaker's template | As written. A switch can add a word or two around those from rules, automations and devices |

It needs **Use Atlas** and **Also for info alerts, warnings and automations**. **Settings › Atlas › General** says what is missing.

### How much character

- News and good news may use the full intensity from the settings (75% by default). Warnings get 85% of it.
- The same alert again within 12 hours: at most 40%. From the third time on only plain phrases.
- Soon after another announcement, and for warnings while driving, Atlas is calmer.
- None of the last three phrases for an event is used again while there is another. Catchphrases heard in the last four announcements become unlikely.
- "Good morning, humans." comes once per part of the day, with the first alert, never at night.
- Several speakers say the same words.

### What Atlas knows

Time of day, parked or traveling, weather, internet, shore power, battery, doors, inside temperature, tanks and propane, as far as the modules report them **now**. Old or missing readings are left out: a phrase that needs a value nobody knows is not used. **Settings › Atlas › Personality** shows the current list.

## The library

459 built-in phrases for 71 events, at least five each. The 17 events under **Conversation** are for [talking to Atlas](#talking-to-atlas-phase-3a). In **Announcement library** an admin can edit, turn off, listen, add, generate, approve, reject and restore.

- `{tank}`, `{level}` and so on are filled in with current values. Unknown or missing placeholders are refused.
- Built-in phrases can be turned off or changed, not deleted. An RVCC update refreshes the ones nobody changed.
- An alert without phrases of its own uses those of its kind, or the general ones around its own text.

## Family profiles

Lukas, Erica, Oliver, Owen, Phoebe and Memphis are entered once by the update; after that they are ordinary profiles to edit or delete. Names are only used in messages for somebody (**Announcements › Say something**: Dinner is ready, Time to leave and so on). Atlas never says that a person caused something. A pronunciation only changes what the voice gets, not the logs.

## Optional announcements, off by default

- **Shore power stopped / is back**, from the inverter's input voltage, after two minutes.
- **Good morning** at a time you choose.

Both follow quiet hours.

## OpenAI (optional)

OpenAI can write new phrases. It is **off by default** and never needed to speak.

- **When:** an admin presses **Generate more with AI**, or a new kind of event was seen (up to five phrases, one event per five minutes at most, a failure is tried again after six hours).
- **Approval:** new phrases wait as "pending" and are never spoken before an admin approves them. Until then the existing ones are used.
- **Checks:** right placeholders, length, no numbers, addresses, names or words that wake another assistant.
- **It only returns text.** Nothing connects it to equipment, automations or settings.

### What is sent

The instructions for Atlas's style, a neutral description of the kind of event, the names and meaning of its placeholders, and up to twelve built-in or generated phrases that nobody edited. **Never** readings, alert texts, names, places, positions, tokens or your own phrases. Events you named yourself (alert rules) need a description you write for this purpose; it is refused when it contains a family name, address, position or entity id. Requests ask OpenAI not to store them (`store: false`).

### Set-up

1. Make a key at platform.openai.com, in a project of its own. Setting a low limit there as well is wise.
2. Either enter it under **Settings › Atlas › Intelligence**, or as a file on the server, which wins and is not in the database or its backups:

   ```sh
   sudo install -m 0400 -o 10001 -g 10001 /dev/stdin /opt/rvcc-secrets/openai_api_key
   ```

   Paste the key, press Enter and then Ctrl+D. The folder is the one from the voice set-up below. `RVCC_OPENAI_API_KEY_FILE` changes the path inside the container.
3. Press **Test connection**. It checks the key and the model and costs nothing.
4. Turn on **Generate phrases with OpenAI**.

A key entered in the app is stored like the other device passwords: in the database, never returned by the API or shown again.

### Spending limits

| Limit | Default |
|---|---|
| Monthly budget | $5.00 |
| Requests per day | 20 |
| Model | `gpt-6-luna`, $0.10 in and $0.50 out per million tokens |
| Most one request can cost with that model | about half a cent |

- Before a request, the most it could cost is reserved in the database under a lock, so two requests can't both spend the last cent. If it doesn't fit, nothing is sent.
- Afterwards the reservation becomes the real cost from the reported tokens, plus 10%. If the answer never arrives, the full reservation stays counted.
- Requests are never repeated by themselves.
- A model without a known price can't be used until you enter one. Prices are from [OpenAI's list](https://developers.openai.com/api/docs/pricing) on 2026-12-26; check them when you change the model.
- The month and day are UTC. A new month starts at zero.
- These are RVCC's estimates. OpenAI's bill is what counts.

## Deploying 0.35.0

1. Back up: `docker exec rvcc-db-1 pg_dump -U rvcc -Fc rvcc > ~/rvcc-backups/rvcc-$(date +%Y%m%d-%H%M%S).dump`
2. **Pull and redeploy** in Portainer. Migration 0029 runs on start. No new variable is needed.
3. Open **Settings › Atlas**. General should say **Active**.

## Rolling back the personality

1. **At once, in the app:** turn off **Personality**, or the whole Atlas module under Modules. Atlas's voice then says the original words again.
2. **Back to 0.34.0:** make a backup, revert the pull request on `main`, run `docker exec rvcc-api-1 alembic downgrade 0028`, then **Pull and redeploy** straight away. The downgrade deletes the library, the profiles, the activity and the spending record; the announcement history stays.

## For developers

- `rvcc/modules/atlas/`: `events.py` (occasions and placeholders), `library.py` (phrases), `facts.py` (values per alert), `context.py` (what is known now), `templates.py` (checks, filling, weights), `engine.py` (choice), `ai.py` (generation and budget). `rvcc/adapters/openai.py` is the only code that contacts OpenAI.
- The Announcements module knows nothing about Atlas's personality. It offers `register_wording()`: rewording, pronunciation, and a note that something was spoken.
- Migration 0029: tables `atlas_templates`, `atlas_activity`, `atlas_family`, `atlas_event_types`, `atlas_ai_requests`, `atlas_state`, and three columns that may be empty on `announcements_deliveries`.

### Prepared for later, not built

| Later | Builds on |
|---|---|
| Briefings, trips, campgrounds, maintenance, water and propane predictions | A source in `context.SOURCES`, an event in `events.py`, phrases in the library |
| Polish | `language` on templates and profiles. The voice speaks English only, so Polish can't be chosen as the primary language yet |
| Memories | A table of its own with approval per memory. Nothing is remembered about conversations now |
| Two-way voice, TV | The same engine and the voice providers in `voices.py` |
| Controlling equipment | Would go through the existing permission checks of each module, with a person's confirmation. Atlas has no such path today, except for the stair lights |

# The voice (Phase 1)

Atlas is our own text-to-speech voice (a custom-trained Piper model). It runs as a separate container, the **Atlas renderer**, on the same Docker host and works without the internet. Since 0.33.0 the Announcements module can speak with it.

RV Command Center only asks the renderer for audio. It never changes, rebuilds or restarts it, and it runs normally when the renderer isn't there.

## How a message is spoken

1. A message for a speaker set to **Atlas** reaches the front of the announcement queue.
2. RVCC sends the text to the renderer (`POST /v1/audio`, bearer token) in the background. The queue keeps running.
3. The renderer answers with a clip path. RVCC checks it and adds it to the configured media address.
4. RVCC checks the announcement again: not cancelled, cleared, acknowledged or too old, and no critical alert waiting for that speaker.
5. Home Assistant gets the usual `media_player.play_media` announcement with the clip's address, and the speaker fetches the clip from the renderer.

The clip is made just before playing because its address works for 180 seconds. If a speaker was busy so long that the clip is about to expire, it is generated again (the renderer's cache makes that quick).

### Which messages use Atlas

| Message | Voice on an Atlas speaker |
|---|---|
| Typed by a person, Say again, family messages, tests | Atlas |
| Info alerts, warnings, cleared messages, automations | Piper, until **Also for info alerts, warnings and automations** is on |
| Critical alerts, reminders, critical automations | Piper at once, until **Also for critical alerts and their reminders** is on |

### Critical alerts

- By default they never call the renderer and never wait for it. If Atlas is generating another message for the same speaker, the critical alert goes out first and the other message waits its turn.
- Since 0.44.0 **Also for critical alerts and their reminders** (Modules › Announcements › Atlas Voice, off by default) lets Atlas say them. The words stay the original ones. They still go ahead of everything else, but wait for the clip: 5 seconds at most, then Piper says them. After a timeout Piper is used at once for a minute.
- An alert that becomes critical while its voice is being made is spoken with Piper instead.
- As before, a speaker says one thing at a time: a critical alert waits for a message that is already playing.

### Fallback to Piper

Piper says the same text, with the speaker's volume, when Atlas is not set up, offline, busy or too slow, rejects the token, or answers something RVCC doesn't accept, and when the text is longer than 300 characters or has unprintable characters. The reason is in the history.

- The renderer gets one request per message. After a timeout it is skipped for a minute, so a hanging renderer doesn't slow down every message. A test always tries it.
- Fallback happens only **before** Home Assistant is called. If Home Assistant's answer is an error or unclear, the message is marked failed and not sent again, because the speaker may already have played it.

## Set-up on Osiris (Portainer)

You need the renderer running and attached to the `rvcc_default` network, as it is today.

### 1. Give RVCC its own copy of the token

The API container runs as user 10001. Make a folder only that user can read and copy the token into it:

```sh
sudo install -d -m 0700 -o 10001 -g 10001 /opt/rvcc-secrets
sudo install -m 0400 -o 10001 -g 10001 /opt/atlas-renderer/voice/token /opt/rvcc-secrets/atlas_token
```

Use a copy. Don't mount `/opt/atlas-renderer` into RVCC, and don't change its owner or SELinux label: that could lock the renderer out of its own files.

### 2. SELinux

Run `getenforce`. If it says **Enforcing**, use `ro,Z` in the next step. The capital `Z` gives the folder a label private to the RVCC API container, which is right here because nothing else uses the folder. No privileged container and no Docker socket is needed.

### 3. Stack variables

In Portainer, open **Stacks › rvcc › Environment variables** and add:

| Variable | Value for Osiris | Default |
|---|---|---|
| `RVCC_ATLAS_ENABLED` | `true` | `false` |
| `RVCC_SECRETS_MOUNT_OPTS` | `ro,Z` (SELinux Enforcing only) | `ro` |

The rest already matches this installation, so add it only if something differs:

| Variable | Default | Meaning |
|---|---|---|
| `RVCC_ATLAS_API_URL` | `http://atlas-renderer:8766` | The renderer, as the API container reaches it |
| `RVCC_ATLAS_MEDIA_URL` | `http://10.100.0.11:8098` | Where speakers fetch clips. Address and port only |
| `RVCC_ATLAS_TOKEN_FILE` | `/run/secrets/atlas_token` | The token file inside the container |
| `RVCC_ATLAS_TIMEOUT_SECONDS` | `15` | Total time for one voice, 1 to 25 |
| `RVCC_SECRETS_DIR` | `/opt/rvcc-secrets` | The host folder from step 1 |

Never put the token itself in a variable: Portainer shows variables to its users.

### 4. Back up and redeploy

```sh
mkdir -p ~/rvcc-backups
docker exec rvcc-db-1 pg_dump -U rvcc -Fc rvcc > ~/rvcc-backups/rvcc-$(date +%Y%m%d-%H%M%S).dump
```

Then click **Pull and redeploy**. Migration 0027 runs on start. **Account** should show version 0.33.0.

### 5. Check from inside the container

This prints whether the token can be read, never the token, and the renderer's health:

```sh
docker exec rvcc-api-1 python -c "import os,urllib.request as u; print('token readable', os.access('/run/secrets/atlas_token', os.R_OK)); print('health', u.urlopen('http://atlas-renderer:8766/health', timeout=3).status)"
```

It should print `token readable True` and `health 200`.

### 6. Turn it on in the app

Go to **Modules › Announcements › Atlas Voice**:

1. Turn on **Use Atlas**.
2. Press **Test connection**. It makes a short clip, which checks the token too, and plays nothing.
3. Under **Speakers**, set a speaker's **Voice** to Atlas. 45% volume is suggested; press the button to use it. Save.
4. Press **Test voice**.
5. When you are happy with it, turn on **Also for info alerts, warnings and automations**.

### Command line instead of Portainer

Put the same variables in `deploy/.env` and run `make backup && make up`.

### Changing the token

Repeat the second command of step 1. RVCC reads the file for every message, so no restart is needed.

## The shared network

The renderer is attached to `rvcc_default`, which belongs to the RVCC stack. **Pull and redeploy** keeps that network. Removing the stack or running `docker compose down` deletes it, and that fails while the renderer is still attached. In that case:

1. Run `docker compose down` in `/opt/atlas-renderer`.
2. Remove and recreate the RVCC stack.
3. Run `docker compose up -d` in `/opt/atlas-renderer`.

## Rolling back the voice

Take the smallest step that solves the problem. Everything returns to Piper in each case.

1. **In the app, at once:** turn off **Use Atlas**, or set a speaker's voice back to Piper.
2. **On the server:** set `RVCC_ATLAS_ENABLED=false` and redeploy. RVCC then never contacts the renderer, and Home Assistant calls with clip addresses are refused.
3. **Back to 0.32.0:** the old version doesn't know migration 0027 and won't start until it is undone, so follow this order:
   1. Make a backup (step 4 above).
   2. On GitHub, revert the Atlas pull request on `main`.
   3. Run `docker exec rvcc-api-1 alembic downgrade 0026`. This removes the five voice columns; the rest of the history stays.
   4. Click **Pull and redeploy** straight away. If the API container restarts before that, it applies 0027 again: repeat step 3.

   The new settings can stay in the database. 0.32.0 ignores them.

## Database

Migration 0027 adds five columns that may be empty to `announcements_deliveries`: `voice_requested`, `voice_used`, `voice_reason`, `voice_ms` and `voice_cached`. Existing rows are not changed and show "–" in the Voice column. Clip addresses are never stored.

## Security

- The token is read from the file on the server, sent only to `RVCC_ATLAS_API_URL`, and never returned by the API, shown in the app or logged. Proxy settings in the environment are ignored for these requests and redirects are not followed.
- A clip address works for anyone on the LAN for three minutes. RVCC keeps it in memory only and removes it from Home Assistant's error messages before storing them.
- The renderer can't choose what is played. Only a path of the form `/clips/<48 hex digits>.wav` is accepted, joined to the address from the server's configuration. The Home Assistant allow-list checks the result again.
- The status and test endpoints are for admins.

## If something is wrong

| Atlas Voice says | Check |
|---|---|
| Turned off on the server | `RVCC_ATLAS_ENABLED=true` in the stack, then redeploy |
| The token file is missing, empty or not readable | Step 1; on SELinux also `ro,Z` (`sudo ausearch -m avc -ts recent` lists denials) |
| Could not be reached | Is the renderer running and on the network? `docker network inspect rvcc_default` |
| Rejected the access token | The copy is out of date: repeat step 1 |
| Accepted by Home Assistant but silent | Can the speaker's network reach `http://10.100.0.11:8098`? |

## For developers

- `rvcc/adapters/atlas.py`: the HTTP client and every check on the renderer's answers.
- `rvcc/modules/announcements/voices.py`: the voice providers and the background generation (two at a time). A new voice is a class with `available`, `supports`, `timeout` and `render`, an entry in `PROVIDERS`, and an option in `Destination.voice`.
- The queue in `announcements/__init__.py` decides who may use a voice and always sends the final call.

Rewording happens before `render()`, in the Atlas module (see the first part of this page).
