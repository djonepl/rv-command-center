#!/usr/bin/env bash
# Tests atlas-stt on this server. See README.md.
#   sudo ./test.sh                     everything below except "file"
#   sudo ./test.sh checks              health, token, limits, isolation
#   sudo ./test.sh benchmark           Atlas speaks known sentences, atlas-stt writes them down
#   sudo ./test.sh resources           memory and processor use now
#   sudo ./test.sh file a.m4a [en|pl]  transcribe any recording
set -euo pipefail

RENDERER_URL=${ATLAS_RENDERER_URL:-http://atlas-renderer:8766}
RENDERER_TOKEN=${ATLAS_RENDERER_TOKEN_FILE:-/opt/atlas-renderer/voice/token}
MEDIA_URL=${ATLAS_MEDIA_URL:-http://10.100.0.11:8098}
C=atlas-stt

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[ "$(id -u)" -eq 0 ] || die "Run this with sudo."
docker inspect "$C" >/dev/null 2>&1 || die "The container $C does not exist. Run install.sh first."

# The client side runs inside the container, because the service has no port on the host. Secrets and audio
# reach it through stdin, never through arguments. Nothing is written to disk in the container.
read -r -d '' PY <<'PYTHON' || true
import base64, io, json, re, sys, time, urllib.error, urllib.request, wave
import av

BASE = "http://127.0.0.1:8767"
TOKEN = open("/run/secrets/token").read().strip()

def call(method, path, body=None, token=TOKEN):
    headers = {"Content-Type": "application/octet-stream"}
    if token: headers["Authorization"] = "Bearer " + token
    try: r = urllib.request.urlopen(urllib.request.Request(BASE + path, body, headers, method=method), timeout=90)
    except urllib.error.HTTPError as e: r = e
    return r.status, json.load(r)

def silence(seconds):
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(bytes(int(seconds * 32000)))
    return f.getvalue()

def convert(wav, fmt, codec):
    out = io.BytesIO()
    options = {"movflags": "frag_keyframe+empty_moov"} if fmt == "mp4" else {}
    with av.open(io.BytesIO(wav), format="wav") as i, av.open(out, "w", format=fmt, options=options) as o:
        s = o.add_stream(codec, rate=48000, layout="mono")
        for frame in i.decode(audio=0):
            for p in s.encode(frame): o.mux(p)
        for p in s.encode(None): o.mux(p)
    return out.getvalue()

def words(t):
    return re.sub(r"[^\w' ]", " ", t.lower().replace("-", " ").replace("grey", "gray")).split()

def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]

def checks():
    failed = 0
    def check(name, ok, detail=""):
        nonlocal failed
        failed += not ok
        print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"  {detail}"))
    def expect(name, status, error, *args, **kw):
        s, r = call(*args, **kw)
        check(name, s == status and r.get("error") == error, (s, r.get("error")))
    s, h = call("GET", "/health", token=None)
    check(f"health: {h['status']}, model {h['model']}, {h['compute_type']}, {h['cpu_threads']} threads, {'/'.join(h['languages'])}",
          s == 200 and h["status"] == "ready", s)
    quiet, url = silence(2), "/v1/transcribe"
    expect("no token is refused", 401, "unauthorized", "POST", url, quiet, token=None)
    expect("a wrong token is refused", 401, "unauthorized", "POST", url, quiet, token="x" * 64)
    s, r = call("POST", url, quiet)
    check("the right token works, and silence gives no text", s == 200 and r["text"] == "", (s, r))
    expect("an empty request is refused", 400, "empty_body", "POST", url, b"")
    expect("an unknown language is refused", 400, "invalid_language", "POST", url + "?language=xx", quiet)
    expect("a file that is not audio is refused", 415, "unsupported_format", "POST", url, b"#EXTM3U\nhttp://atlas-renderer:8766/\n")
    expect("a damaged recording is refused", 422, "invalid_audio", "POST", url, b"\0\0\0\x20ftypM4A " + b"\1" * 500)
    expect("a recording that is too long is refused", 413, "too_long", "POST", url, silence(h["max_audio_seconds"] + 5))
    expect("a file that is too large is refused", 413, "too_large", "POST", url, bytes(h["max_upload_bytes"] + 1))
    sys.exit(failed > 0)

def generate():
    """stdin: renderer token, then one sentence per line. stdout: one clip path per line."""
    lines = sys.stdin.read().splitlines()
    for text in lines[1:]:
        q = urllib.request.Request(sys.argv[2] + "/v1/audio", json.dumps({"text": text}).encode(),
                                   {"Authorization": "Bearer " + lines[0].strip(), "Content-Type": "application/json"})
        try: path = json.load(urllib.request.urlopen(q, timeout=30))["path"]
        except urllib.error.HTTPError as e: sys.exit(f"The Atlas renderer answered {e.code}.")
        except OSError: sys.exit("The Atlas renderer could not be reached from atlas-stt.")
        if not re.fullmatch(r"/clips/[0-9a-f]{48}\.wav", path): sys.exit("The Atlas renderer sent an unexpected path.")
        print(path)

def benchmark():
    """stdin: sentence, tab, base64 WAV per line."""
    clips = [(t, base64.b64decode(b)) for t, b in (l.split("\t") for l in sys.stdin.read().splitlines())]
    jobs = [(t, w, "WAV") for t, w in clips]
    jobs += [(clips[0][0], convert(clips[0][1], "mp4", "aac"), "MP4/AAC (iPhone)"),
             (clips[0][0], convert(clips[0][1], "webm", "libopus"), "WebM/Opus")]
    errors = total = 0
    times, audio = [], 0
    for text, data, kind in jobs:
        s, r = call("POST", "/v1/transcribe", data)
        if s != 200: sys.exit(f"  FAIL  {kind}: {s} {r}")
        e, n = distance(words(text), words(r["text"])), len(words(text))
        errors += e; total += n; times.append(r["processing_seconds"]); audio += r["duration_seconds"]
        print(f"  {kind}, {r['duration_seconds']} s of audio, {r['processing_seconds']} s to process, "
              f"{max(0, 100 - 100 * e / n):.0f}% right, language {r['language']}")
        print(f"    said:  {text}\n    heard: {r['text']}")
    h = call("GET", "/health")[1]
    accuracy = max(0, 100 - 100 * errors / total)
    print(f"\n  Word accuracy     {accuracy:.1f}% ({errors} wrong of {total} words)")
    print(f"  Processing time   {sum(times) / len(times):.2f} s on average, {max(times):.2f} s at most")
    print(f"  Speed             {audio / sum(times):.1f} x real time")
    print(f"  Memory            {h['memory_mb']} MB now, {h['peak_memory_mb']} MB at most since the start")
    sys.exit(accuracy < 80)

def file():
    s, r = call("POST", "/v1/transcribe?language=" + sys.argv[2], sys.stdin.buffer.read())
    print(json.dumps(r, indent=2, ensure_ascii=False))
    sys.exit(s != 200)

globals()[sys.argv[1]]()
PYTHON

inside() { docker exec -i "$C" python -c "$PY" "$@"; }

run_checks() {
  echo "Checks"
  local failed=0 files
  # Everything the container can write to. The model download leaves files of its own, so compare.
  written() { docker exec "$C" find /tmp /models -type f | sort; }
  files=$(written)
  inside checks </dev/null || failed=1
  isolation() { if [ "$2" = "$3" ]; then echo "  ok    $1"; else echo "  FAIL  $1  ($2)"; failed=1; fi; }
  isolation "no port is open on the server" "$(docker inspect -f '{{len .HostConfig.PortBindings}}' "$C")" 0
  isolation "it does not run as root" "$(docker exec "$C" id -u)" 10011
  isolation "it is only on the RVCC network" "$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$C")" "rvcc_default "
  isolation "no recording was left behind" "$(written)" "$files"
  return "$failed"
}

SENTENCES=(
  "How much propane do we have?"
  "What is the temperature in the master bedroom?"
  "Are any doors or hatches open right now?"
  "Atlas, give me a full status report on the fresh water, the gray tanks and the battery."
  "Is the internet connected, and what is the weather going to be tomorrow afternoon?"
)

run_benchmark() {
  echo "Benchmark (Atlas speaks, atlas-stt listens)"
  [ -r "$RENDERER_TOKEN" ] || die "The renderer's token $RENDERER_TOKEN is missing. Set ATLAS_RENDERER_TOKEN_FILE."
  local work paths i=0 path
  work=$(mktemp -d)
  # shellcheck disable=SC2064
  trap "rm -rf '$work'" EXIT
  paths=$({ tr -d '\r\n' <"$RENDERER_TOKEN"; echo; printf '%s\n' "${SENTENCES[@]}"; } | inside generate "$RENDERER_URL")
  while read -r path; do
    curl -fsS --max-time 20 -o "$work/clip.wav" -K - <<<"url = \"$MEDIA_URL$path\"" \
      || die "The clip could not be fetched from $MEDIA_URL. Set ATLAS_MEDIA_URL if the address changed."
    printf '%s\t%s\n' "${SENTENCES[$i]}" "$(base64 -w0 "$work/clip.wav")" >>"$work/clips"
    i=$((i + 1))
  done <<<"$paths"
  inside benchmark <"$work/clips"
}

run_resources() {
  echo "Resources"
  docker stats --no-stream --format '  Memory {{.MemUsage}} ({{.MemPerc}})  CPU {{.CPUPerc}}  Processes {{.PIDs}}' "$C"
  echo "  Models on disk: $(docker exec "$C" du -sh /models | cut -f1)"
  docker inspect -f '  Restarts: {{.RestartCount}}  Killed for memory: {{.State.OOMKilled}}  Health: {{.State.Health.Status}}' "$C"
}

case "${1:-all}" in
  all)
    result=0
    run_checks || result=1; echo
    (run_benchmark) || result=1; echo
    run_resources; echo
    if [ "$result" -eq 0 ]; then echo "PASSED"; else echo "FAILED"; fi
    exit "$result" ;;
  checks) run_checks ;;
  benchmark) run_benchmark ;;
  resources) run_resources ;;
  file)
    [ -r "${2:-}" ] || die "Usage: sudo ./test.sh file recording.m4a [en|pl]"
    inside file "${3:-auto}" <"$2" ;;
  *) die "Unknown: $1. Use checks, benchmark, resources or file." ;;
esac
