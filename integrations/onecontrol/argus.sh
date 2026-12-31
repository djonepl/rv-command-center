#!/bin/sh
# Installs, checks or removes the read-only OneControl test copy on Argus.
#   sh argus.sh check | install | rollback
# Run it from the folder that holds the .tar.gz and the .sha256 files.  It never
# restarts Home Assistant and never changes an option.  It stops when anything is unexpected.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
version=1.0.62+rvcc4
C=${HA_CONFIG:-}
if [ -z "$C" ]; then for d in /config /homeassistant; do [ -d "$d/custom_components" ] && C=$d && break; done; fi
[ -n "$C" ] && [ -d "$C/custom_components/ha_onecontrol" ] || { echo "STOP: OneControl was not found"; exit 1; }
live=$C/custom_components/ha_onecontrol
keep=$C/rvcc-onecontrol          # outside custom_components, or Home Assistant would load it twice
stock=$here/stock-1.0.62.sha256
patched=$here/patched-$version.sha256
archive=$here/onecontrol-$version.tar.gz

stop() { echo "STOP: $*"; exit 1; }

# Same files, same content, nothing added. __pycache__ is made by Home Assistant.
matches() {
  [ -d "$1" ] || return 1
  (cd "$1" && sha256sum -c "$2" >/dev/null 2>&1) || return 1
  [ "$(cd "$1" && find . -type f ! -path '*__pycache__*' | wc -l)" -eq "$(wc -l < "$2")" ]
}

which_copy() {
  if matches "$1" "$stock"; then echo stock
  elif matches "$1" "$patched"; then echo patched
  else echo other; fi
}

options() {
  command -v jq >/dev/null || { echo "jq missing"; return; }
  jq -r '[.data.entries[] | select(.domain=="ha_onecontrol") | .options
          | (.enable_timed_cover_control // false), (.enable_hold_cover_control // false), (.enable_cover_control // false)]
         | if any then "on" else "off" end' "$C/.storage/core.config_entries" 2>/dev/null || echo "not readable"
}

check() {
  echo "Home Assistant:   $(cat "$C/.HA_VERSION" 2>/dev/null || echo unknown) (tested with 2026.12.3)"
  echo "OneControl:       $(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$live/manifest.json")"
  case $(which_copy "$live") in
    stock) echo "Files:            the published 1.0.62, unchanged" ;;
    patched) echo "Files:            the test copy $version, complete" ;;
    other) echo "Files:            NOT 1.0.62 as published and not the test copy" ;;
  esac
  echo "Cover options:    $(options)"
  if matches "$keep/stock" "$stock"; then echo "Way back:         saved and complete"; else echo "Way back:         none saved"; fi
}

swap() { # $1 = new folder, $2 = where the current one goes
  rm -rf "$2"
  mv "$live" "$2"
  mv "$1" "$live" || { mv "$2" "$live"; stop "the change failed, the previous copy is back"; }
}

case ${1:-} in
  check) check ;;
  install)
    [ "$(which_copy "$live")" = patched ] && { echo "Already installed."; exit 0; }
    [ "$(which_copy "$live")" = stock ] || stop "the installed files are not the published 1.0.62. Send me the output of: sh argus.sh check"
    o=$(options); [ "$o" = off ] || stop "cover options: $o. Both must be off"
    [ -f "$archive" ] || stop "$archive is missing"
    (cd "$here" && sha256sum -c "$(basename "$archive").sha256" >/dev/null 2>&1) || stop "the archive is damaged"
    mkdir -p "$keep"
    rm -rf "$keep/new" "$keep/stock"; mkdir "$keep/new"
    tar -xzf "$archive" -C "$keep/new"
    matches "$keep/new/ha_onecontrol" "$patched" || stop "the unpacked files do not match"
    cp -a "$live" "$keep/stock"
    matches "$keep/stock" "$stock" || stop "the way back could not be saved"
    swap "$keep/new/ha_onecontrol" "$keep/previous"
    rm -rf "$keep/new" "$keep/previous"
    [ "$(which_copy "$live")" = patched ] || stop "the result is not complete, run: sh argus.sh rollback"
    check
    echo "Installed. Now run: ha core check && ha core restart" ;;
  rollback)
    [ "$(which_copy "$live")" = stock ] && { echo "The published 1.0.62 is already in place."; exit 0; }
    matches "$keep/stock" "$stock" || stop "no complete saved copy. Use HACS: OneControl, Redownload, 1.0.62"
    rm -rf "$keep/new"; mkdir "$keep/new"
    cp -a "$keep/stock" "$keep/new/ha_onecontrol"
    swap "$keep/new/ha_onecontrol" "$keep/previous"
    rm -rf "$keep/new"
    [ "$(which_copy "$live")" = stock ] || stop "the result is not complete. Use HACS: OneControl, Redownload, 1.0.62"
    check
    echo "Rolled back. Now run: ha core restart" ;;
  *) echo "Use: sh argus.sh check | install | rollback"; exit 2 ;;
esac
