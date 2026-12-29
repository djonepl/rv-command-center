#!/usr/bin/env bash
# Installs or updates atlas-stt in /opt/atlas-stt. Safe to run again: settings, token and models are kept.
# It only ever builds and starts its own container.
set -euo pipefail

TARGET=/opt/atlas-stt
NETWORK=rvcc_default
RVCC_SECRETS=/opt/rvcc-secrets
STT_UID=10011
RVCC_UID=10001
FILES=(compose.yaml Dockerfile server.py requirements.txt install.sh test.sh README.md SHA256SUMS)

say()  { printf '\n== %s\n' "$*"; }
note() { printf '   %s\n' "$*"; }
die()  { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

# Every running container except ours, with its start time. Compared at the end.
others() { docker ps -q --no-trunc | xargs -r docker inspect -f '{{.Name}} {{.Id}} {{.State.StartedAt}}' | grep -v '^/atlas-stt ' | sort || true; }

[ "$(id -u)" -eq 0 ] || die "Run this with sudo."
SOURCE=$(cd "$(dirname "$0")" && pwd)

say "Checking the package"
(cd "$SOURCE" && sha256sum --quiet -c SHA256SUMS) || die "A file differs from SHA256SUMS. Download the package again."
note "all files are intact"

say "Checking this server"
command -v docker >/dev/null || die "Docker is not installed."
docker info >/dev/null 2>&1 || die "Docker is not running."
docker compose version >/dev/null 2>&1 || die "The Docker Compose plugin is missing."
docker network inspect "$NETWORK" >/dev/null 2>&1 || die "The Docker network $NETWORK does not exist. Start the RVCC stack first."
grep -qw avx2 /proc/cpuinfo || note "warning: no AVX2 on this processor, recognition will be slow"
free_mb=$(df -Pm /opt | awk 'NR==2 {print $4}')
[ "$free_mb" -ge 3000 ] || die "Less than 3 GB free on /opt ($free_mb MB)."
ram_mb=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
[ "$ram_mb" -ge 2048 ] || note "warning: only $ram_mb MB of memory available, 2048 MB recommended"
owner=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' atlas-stt 2>/dev/null || true)
if docker inspect atlas-stt >/dev/null 2>&1 && [ "$owner" != "$TARGET" ]; then
  die "A container named atlas-stt exists that was not installed from $TARGET. Nothing was changed."
fi
note "ok: $free_mb MB disk, $ram_mb MB memory available"
before=$(others)

say "Copying files to $TARGET"
install -d -m 0755 "$TARGET"
if [ "$SOURCE" != "$TARGET" ]; then
  if [ -f "$TARGET/compose.yaml" ] && ! cmp -s "$SOURCE/compose.yaml" "$TARGET/compose.yaml"; then
    cp -p "$TARGET/compose.yaml" "$TARGET/compose.yaml.bak"
    note "your previous compose.yaml is kept as compose.yaml.bak"
  fi
  for f in "${FILES[@]}"; do
    case $f in *.sh) mode=0755 ;; *) mode=0644 ;; esac
    install -m "$mode" "$SOURCE/$f" "$TARGET/$f"
  done
fi
if [ ! -e "$TARGET/.env" ]; then
  install -m 0644 /dev/stdin "$TARGET/.env" <<'ENV'
# Settings of atlas-stt. README.md explains them all.
# Apply a change: cd /opt/atlas-stt && sudo docker compose up -d
ATLAS_STT_MODEL=small
ENV
  note "created .env"
else
  note "kept your .env"
fi

say "Preparing the token and the model folder"
install -d -m 0750 -o "$STT_UID" -g "$STT_UID" "$TARGET/models"
install -d -m 0700 -o "$STT_UID" -g "$STT_UID" "$TARGET/secrets"
TOKEN="$TARGET/secrets/token"
if [ ! -s "$TOKEN" ]; then
  (umask 077; od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > "$TOKEN")
  note "created a new token"
else
  note "kept the existing token"
fi
chown "$STT_UID:$STT_UID" "$TOKEN"
chmod 0400 "$TOKEN"
if [ ! -d "$RVCC_SECRETS" ]; then
  note "$RVCC_SECRETS does not exist, so RVCC has no copy of the token yet (README.md, Connect RVCC)"
elif [ ! -e "$RVCC_SECRETS/atlas_stt_token" ]; then
  install -m 0400 -o "$RVCC_UID" -g "$RVCC_UID" "$TOKEN" "$RVCC_SECRETS/atlas_stt_token"
  note "gave RVCC its own copy: $RVCC_SECRETS/atlas_stt_token"
elif cmp -s "$TOKEN" "$RVCC_SECRETS/atlas_stt_token"; then
  note "RVCC already has this token"
else
  note "warning: $RVCC_SECRETS/atlas_stt_token holds a different token. It was not changed (README.md, Connect RVCC)"
fi

cd "$TARGET"
say "Building the image (a few minutes the first time)"
docker compose build
say "Starting atlas-stt"
docker compose up -d

say "Waiting for the speech model (about 500 MB is downloaded the first time)"
last=""
state=""
for _ in $(seq 1 360); do
  state=$(docker exec atlas-stt python -c "
import json, urllib.request as u, urllib.error as e
try: r = u.urlopen('http://127.0.0.1:8767/health', timeout=4)
except e.HTTPError as x: r = x
print(json.load(r)['status'])" 2>/dev/null || echo starting)
  [ "$state" = "$last" ] || note "$state"
  last=$state
  [ "$state" != ready ] || break
  if [ "$state" = error ]; then
    docker compose logs --tail 5 atlas-stt
    die "The model could not be loaded, see the lines above. For a download problem the service keeps trying by itself."
  fi
  sleep 5
done
[ "$state" = ready ] || die "Not ready after 30 minutes. See: sudo docker logs atlas-stt"

say "Checking that nothing else was touched"
if [ "$before" = "$(others)" ]; then
  note "all other containers are still running, none was restarted"
else
  note "warning: another container started or stopped during the installation. This script did not do that."
fi

say "atlas-stt is running"
note "Test and benchmark:  sudo $TARGET/test.sh"
