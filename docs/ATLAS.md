# Atlas voice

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
| Typed by a person, Say again, tests | Atlas |
| Info alerts, warnings, cleared messages, automations | Piper, until **Also for info alerts, warnings and automations** is on |
| Critical alerts, reminders, critical automations | **Always Piper**, at once |

### Critical alerts

- They never call the renderer and never wait for it. If Atlas is generating another message for the same speaker, the critical alert goes out first and the other message waits its turn.
- An alert that becomes critical while its voice is being made is spoken with Piper instead.
- As before, a speaker says one thing at a time: a critical alert waits for a message that is already playing.

### Fallback to Piper

Piper says the original text, with the speaker's volume, when Atlas is not set up, offline, busy or too slow, rejects the token, or answers something RVCC doesn't accept, and when the text is longer than 300 characters or has unprintable characters. The reason is in the history.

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

## Rollback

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

Phase 2 (personality, templates, languages) belongs in front of `render()`: a step that turns one `Utterance` into another within the same time limit, while Piper keeps the original text as the fallback. Nothing of that exists yet, and nothing here uses a cloud service.
