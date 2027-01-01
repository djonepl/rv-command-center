#!/bin/sh
# Installs, checks or removes the read-only OneControl test copy on Argus.
#   sh argus.sh check | install | rollback
# Run it from the folder that holds the .tar.gz and the .sha256 files.  It never
# restarts Home Assistant and never changes an option.  It stops when anything is unexpected.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
version=1.0.62+rvcc12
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
  elif matches "$1" "$here/earlier-1.0.62+rvcc4.sha256"; then echo earlier
  elif matches "$1" "$here/earlier-1.0.62+rvcc5.sha256"; then echo earlier
  elif matches "$1" "$here/earlier-1.0.62+rvcc6.sha256"; then echo earlier
  elif matches "$1" "$here/earlier-1.0.62+rvcc7.sha256"; then echo earlier
  elif matches "$1" "$here/earlier-1.0.62+rvcc8.sha256"; then echo earlier
  elif matches "$1" "$here/earlier-1.0.62+rvcc9.sha256"; then echo earlier
  elif matches "$1" "$here/earlier-1.0.62+rvcc10.sha256"; then echo earlier
  elif matches "$1" "$here/earlier-1.0.62+rvcc11.sha256"; then echo earlier
  else echo other; fi
}

# "off" only when exactly one valid OneControl configuration was read and says so.
options() {
  command -v jq >/dev/null || { echo "not checked, jq is missing"; return; }
  f=$C/.storage/core.config_entries
  [ -r "$f" ] || { echo "not checked, the configuration is not readable"; return; }
  jq -rs '
    if length != 1 or (.[0].data | type) != "object" then "not checked, the configuration is empty or damaged"
    else .[0] | if (.data.entries | type) != "array" then "not checked, the configuration has an unknown format"
    else [.data.entries[] | select(type == "object" and .domain == "ha_onecontrol")] as $e
    | if ($e | length) == 0 then "not checked, no OneControl configuration was found"
      elif ($e | length) > 1 then "not checked, more than one OneControl configuration was found"
      else $e[0]
      | if .disabled_by != null then "not checked, OneControl is disabled"
        elif (.data | type) != "object" or (.data.address | type) != "string" or .data.address == "" then "not checked, the configuration has no gateway"
        elif (.data.gateway_family // "legacy") != "legacy" then "not checked, this is another type of gateway"
        elif (.options | type) != "object" then "not checked, the configuration has no options"
        else [.options | .enable_timed_cover_control, .enable_hold_cover_control, .enable_cover_control]
        | if any(. != null and type != "boolean") then "not checked, an option has an unknown value"
          elif any(. == true) then "on" else "off" end
        end
      end
    end end' "$f" 2>/dev/null || echo "not checked, the configuration is damaged"
}

check() {
  echo "Home Assistant:   $(cat "$C/.HA_VERSION" 2>/dev/null || echo unknown) (tested with 2026.12.3)"
  echo "OneControl:       $(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$live/manifest.json")"
  case $(which_copy "$live") in
    stock) echo "Files:            the published 1.0.62, unchanged" ;;
    patched) echo "Files:            the test copy $version, complete" ;;
    earlier) echo "Files:            an earlier test copy, complete" ;;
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
    now=$(which_copy "$live")
    case $now in
      stock) ;;
      earlier) matches "$keep/stock" "$stock" || stop "the published 1.0.62 was not saved. Go back to it with HACS first: OneControl, Redownload, 1.0.62" ;;
      *) stop "the installed files are not the published 1.0.62. Send me the output of: sh argus.sh check" ;;
    esac
    o=$(options); [ "$o" = off ] || stop "cover options: $o. A valid OneControl configuration with all of them off is needed"
    [ -f "$archive" ] || stop "$archive is missing"
    (cd "$here" && sha256sum -c "$(basename "$archive").sha256" >/dev/null 2>&1) || stop "the archive is damaged"
    mkdir -p "$keep"
    rm -rf "$keep/new"; mkdir "$keep/new"
    tar -xzf "$archive" -C "$keep/new"
    matches "$keep/new/ha_onecontrol" "$patched" || stop "the unpacked files do not match"
    if [ "$now" = stock ]; then rm -rf "$keep/stock"; cp -a "$live" "$keep/stock"; fi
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
