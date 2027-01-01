#!/bin/sh
# argus.sh against a made-up configuration folder. $1 = folder made by build.sh, $2 = shell
set -eu
here=$(cd "$(dirname "$0")/.." && pwd); built=$1; run=${2:-sh}
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
pack=$work/pack; HA_CONFIG=$work/config; export HA_CONFIG
mkdir -p "$HA_CONFIG/custom_components" "$HA_CONFIG/.storage"
cp -r "$built/rvcc-onecontrol-install" "$pack"
git -C "$built/source" archive HEAD custom_components | tar -x -C "$HA_CONFIG"
echo 2026.12.3 > "$HA_CONFIG/.HA_VERSION"
store() { printf '%s\n' "$1" > "$HA_CONFIG/.storage/core.config_entries"; }
gateway='"address":"AA:BB:CC:DD:EE:01","gateway_family":"legacy"'
one() { echo "{\"domain\":\"ha_onecontrol\",\"disabled_by\":${3:-null},\"data\":{${2:-$gateway}},\"options\":$1}"; }
other='{"domain":"sun","data":{},"options":{}}'
entries() { store "{\"data\":{\"entries\":[$other,$(one "{\"enable_hold_cover_control\":$1}")]}}"; }
live=$HA_CONFIG/custom_components/ha_onecontrol
a() { "$run" "$pack/argus.sh" "$@"; }
says() { a check | grep -q "$1" || { echo "FAILED: check should say: $1"; a check; exit 1; }; }
refuses() { before=$(cd "$HA_CONFIG/custom_components" && find . -type f -exec sha256sum {} + | sort | sha256sum)
  if a "$1" >/dev/null; then echo "FAILED: $1 should refuse, $2"; exit 1; fi
  [ "$before" = "$(cd "$HA_CONFIG/custom_components" && find . -type f -exec sha256sum {} + | sort | sha256sum)" ] || { echo "FAILED: $2 changed files"; exit 1; }; }

entries false; says "published 1.0.62, unchanged"
refuses "" "no command"
for option in enable_hold_cover_control enable_timed_cover_control enable_cover_control; do
  store "{\"data\":{\"entries\":[$(one "{\"$option\":true}")]}}"; says "options:    on"; refuses install "$option is on"
done
# "off" needs one valid OneControl configuration. Each of these is not one.
bad() { store "$1"; says "options:    not checked"; refuses install "$2"; }
bad "{\"data\":{\"entries\":[]}}" "no entries"
bad "{\"data\":{\"entries\":[$other]}}" "no OneControl entry"
bad "{\"data\":{\"entries\":[$(one '{}'),$(one '{}')]}}" "two OneControl entries"
bad "{\"data\":{\"entries\":[$(one '{}' "$gateway" '"user"')]}}" "a disabled entry"
bad "{\"data\":{\"entries\":[$(one '{}' '"address":""')]}}" "no gateway address"
bad "{\"data\":{\"entries\":[$(one '{}' '"address":"AA","gateway_family":"x180t_can_ble"')]}}" "another gateway type"
bad "{\"data\":{\"entries\":[$(one 'null')]}}" "no options"
bad "{\"data\":{\"entries\":[$(one '{"enable_cover_control":"true"}')]}}" "an option that is a word"
bad "{\"data\":{}}" "no list"
bad "" "an empty file"
bad "{\"data\":" "a damaged file"
rm "$HA_CONFIG/.storage/core.config_entries"; says "options:    not checked"; refuses install "no file"
store "{\"data\":{\"entries\":[$(one '{}')]}}"; says "options:    off"
entries false
echo "# edit" >> "$live/cover.py"; refuses install "a changed file"; refuses rollback "nothing saved"
git -C "$built/source" archive HEAD custom_components | tar -x -C "$HA_CONFIG"
touch "$live/extra.py"; refuses install "an added file"; rm "$live/extra.py"
mv "$pack"/*.tar.gz "$work/good"; echo x > "$pack/onecontrol-1.0.62+rvcc12.tar.gz"; refuses install "a damaged archive"
mv "$work/good" "$pack/onecontrol-1.0.62+rvcc12.tar.gz"
mkdir -p "$live/__pycache__"; touch "$live/__pycache__/x.pyc"
a install >/dev/null; says "test copy 1.0.62+rvcc12, complete"; says "saved and complete"
a install | grep -q Already
[ "$(ls "$HA_CONFIG/custom_components")" = ha_onecontrol ] || { echo "FAILED: a second copy would be loaded"; exit 1; }
echo "# damage" >> "$live/cover.py"; says "NOT 1.0.62"
a rollback >/dev/null; says "published 1.0.62, unchanged"
a install >/dev/null; a rollback >/dev/null; a rollback | grep -q already

# From rvcc4 to rvcc11: only with the published version saved, which stays the way back.
old() { git -C "$built/source" archive HEAD custom_components | tar -x -C "$HA_CONFIG"
  (cd "$HA_CONFIG" && for p in $(case $1 in rvcc10) ls "$here"/patches/000*.patch "$here"/patches/0010-*.patch;; rvcc11) ls "$here"/patches/000*.patch "$here"/patches/001[01]-*.patch;; *) ls "$here"/patches/000[$1]-*.patch;; esac); do git apply --include='custom_components/*' --whitespace=nowarn "$p"; done); }
for patches in 1 1-3 1-4 1-5 1-6 1-7 rvcc10 rvcc11; do
  rm -rf "$live"; old $patches; says "an earlier test copy, complete"
  a install >/dev/null; says "test copy 1.0.62+rvcc12, complete"; says "saved and complete"
  rm -rf "$live"; old $patches; a rollback >/dev/null; says "published 1.0.62, unchanged"
done
rm -rf "$live" "$HA_CONFIG/rvcc-onecontrol"; old 1-3; refuses install "an earlier copy without the saved version"

echo "argus.sh: all checks passed ($run)"
