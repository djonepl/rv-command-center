# atlas-stt

Offline speech recognition for RV Command Center. It turns a short recording into text, in English or Polish, on this server's processor. It runs as its own container next to the Atlas renderer and changes nothing about it.

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) with the multilingual `small` model, INT8, at most four processor threads and 2 GB of memory.
- Reachable only for containers on `rvcc_default`, at `http://atlas-stt:8767`. No port is opened on the server.
- The internet is needed to build the image and to download the model once. After that it works offline.
- Recordings are decoded in memory and never written to disk. Recordings and recognised text are never logged.

## Install

You need Docker with the Compose plugin, the running RVCC stack (it owns the `rvcc_default` network) and 3 GB of free disk space.

```sh
tar xzf atlas-stt-1.0.1.tar.gz
cd atlas-stt
sudo ./install.sh
```

The installer:

1. checks the files against `SHA256SUMS`, and the server;
2. copies the package to `/opt/atlas-stt`;
3. makes a new random token in `/opt/atlas-stt/secrets/token`;
4. if `/opt/rvcc-secrets` exists, puts a copy there for RVCC as `atlas_stt_token`. It never replaces a file that is already there;
5. builds and starts the container and waits until the model is ready;
6. compares the other containers before and after, and tells you if any changed.

It is safe to run again. Your `.env`, the token and the models are kept.

## Test

```sh
sudo /opt/atlas-stt/test.sh
```

This runs the checks (health, token, limits, isolation), the benchmark and the resource report. It ends with `PASSED` or `FAILED`. Each part also runs alone: `test.sh checks`, `test.sh benchmark`, `test.sh resources`.

**The benchmark** lets Atlas speak five known sentences through the existing renderer, sends the clips to atlas-stt and compares the words. The first sentence is sent again as MP4/AAC, which an iPhone records, and as WebM/Opus. It reports word accuracy, processing time and memory. The clips are only generated, never played on a speaker.

Atlas speaks English only, so test Polish with a recording of your own:

```sh
sudo /opt/atlas-stt/test.sh file recording.m4a      # detects English or Polish
sudo /opt/atlas-stt/test.sh file recording.m4a pl   # Polish
```

The renderer's token and addresses are read from the usual places. If yours differ, set `ATLAS_RENDERER_TOKEN_FILE` (`/opt/atlas-renderer/voice/token`), `ATLAS_RENDERER_URL` (`http://atlas-renderer:8766`) or `ATLAS_MEDIA_URL` (`http://10.100.0.11:8098`), for example `sudo ATLAS_MEDIA_URL=http://10.100.0.11:8099 ./test.sh`.

## Watch it

```sh
docker stats atlas-stt atlas-renderer            # memory and processor, live
sudo /opt/atlas-stt/test.sh resources            # one summary
docker logs --tail 50 atlas-stt                  # one line per transcription, without the text
docker inspect -f '{{.State.Health.Status}}, restarts: {{.RestartCount}}, killed for memory: {{.State.OOMKilled}}' atlas-stt
du -sh /opt/atlas-stt/models                     # disk
free -h                                          # the server's memory
```

## Settings

Edit `/opt/atlas-stt/.env`, then:

```sh
cd /opt/atlas-stt && sudo docker compose up -d
```

| Setting | Default | Meaning |
|---|---|---|
| `ATLAS_STT_MODEL` | `small` | `tiny`, `base`, `small`, `medium`, `large-v3-turbo`, or any faster-whisper model on Hugging Face as `owner/name`. Names ending in `.en` only know English |
| `ATLAS_STT_MODEL_REVISION` | newest | A fixed version (commit) of the model |
| `ATLAS_STT_COMPUTE_TYPE` | `int8` | Quantization |
| `ATLAS_STT_CPU_THREADS` | `4` | 1 to 4 |
| `ATLAS_STT_MEMORY_LIMIT` | `2g` | Memory limit of the container |
| `ATLAS_STT_LANGUAGES` | `en,pl` | Detection chooses only between these |
| `ATLAS_STT_BEAM_SIZE` | `5` | Lower is a little faster and less exact |
| `ATLAS_STT_HOTWORDS` | RV words, see `compose.yaml` | English words to expect, separated by commas. Without them "gray tanks" is often heard as "great tanks". Your own list replaces the default. Not used for Polish |
| `ATLAS_STT_MAX_AUDIO_SECONDS` | `35` | Longest recording |
| `ATLAS_STT_MAX_UPLOAD_MB` | `10` | Largest recording |
| `ATLAS_STT_MAX_WAITING` | `2` | One recording is processed at a time, this many may wait |
| `ATLAS_STT_TIMEOUT_SECONDS` | `60` | Longest time for one request, waiting included |

A new model is downloaded when the container starts, so that start needs the internet. `docker logs -f atlas-stt` shows when it is ready. A model with more than about 1 GB on disk needs a higher `ATLAS_STT_MEMORY_LIMIT`. Old models stay in `/opt/atlas-stt/models`, one folder each; delete the ones you don't need.

## Connect RVCC

RVCC reads its own copy of the token, `/opt/rvcc-secrets/atlas_stt_token`. The installer makes it. To make it by hand, or after changing the token:

```sh
sudo install -m 0400 -o 10001 -g 10001 /opt/atlas-stt/secrets/token /opt/rvcc-secrets/atlas_stt_token
```

To change the token, delete `/opt/atlas-stt/secrets/token`, run `sudo /opt/atlas-stt/install.sh`, then the command above. No restart is needed.

RVCC has the microphone from the version that adds talking to Atlas. Until then the service just waits.

## API

`GET /health` needs no token. It answers 200 when ready, otherwise 503, with the same fields:

```json
{"status": "ready", "version": "1.0.1", "model": "small", "compute_type": "int8", "cpu_threads": 4,
 "languages": ["en", "pl"], "max_audio_seconds": 35.0, "max_upload_bytes": 10485760, "active": 0,
 "waiting": 0, "requests": 12, "last_duration_seconds": 2.8, "last_processing_seconds": 1.2,
 "average_processing_seconds": 1.3, "memory_mb": 700, "peak_memory_mb": 900}
```

`status` is `ready`, `downloading`, `loading` or `error`. The numbers above are examples; counters start again with the container.

`POST /v1/transcribe?language=auto` with `Authorization: Bearer <token>` and the recording itself as the body (not a form). `language` is `auto`, `en` or `pl`. MP4/M4A, WebM, Ogg and WAV are recognised from the content; the `Content-Type` doesn't matter.

```json
{"text": "How much propane do we have?", "language": "en", "duration_seconds": 2.8, "processing_seconds": 1.2}
```

A recording without speech gives an empty `text`, and with `auto` a `language` of `null`.

Errors are `{"error": "<code>", "message": "<sentence>"}`:

| Status | Code |
|---|---|
| 400 | `empty_body`, `invalid_language` |
| 401 | `unauthorized` |
| 408 | `upload_timeout` (15 seconds to send the recording) |
| 413 | `too_large`, `too_long` |
| 415 | `unsupported_format` |
| 422 | `invalid_audio` |
| 429 | `busy` |
| 500 | `internal` |
| 503 | `not_ready` |
| 504 | `timeout` |

## Problems

| What you see | What to do |
|---|---|
| `network rvcc_default does not exist` | Start the RVCC stack, then install again |
| The installer stops at `error` | The model could not be downloaded. Check the server's internet connection. The service tries again by itself, at most ten minutes apart |
| `restarts` goes up and `killed for memory` is `true` | Raise `ATLAS_STT_MEMORY_LIMIT` or use a smaller model |
| Everything is `unauthorized` | RVCC's copy of the token differs. See Connect RVCC |
| The benchmark can't fetch the clip | Set `ATLAS_MEDIA_URL`, see Test |

## Remove it

```sh
cd /opt/atlas-stt && sudo docker compose down
sudo docker image rm atlas-stt:local
sudo rm -r /opt/atlas-stt
sudo rm /opt/rvcc-secrets/atlas_stt_token
```

`rvcc_default` and the Atlas renderer are not touched by this.
