#!/bin/sh
# argus.sh against a made-up configuration folder. $1 = folder made by build.sh, $2 = shell
set -eu
built=$1; run=${2:-sh}
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
pack=$work/pack; HA_CONFIG=$work/config; export HA_CONFIG
mkdir -p "$HA_CONFIG/custom_components" "$HA_CONFIG/.storage"
cp -r "$built/rvcc-onecontrol-install" "$pack"
git -C "$built/source" archive HEAD custom_components | tar -x -C "$HA_CONFIG"
echo 2026.12.3 > "$HA_CONFIG/.HA_VERSION"
entries() { echo "{\"data\":{\"entries\":[{\"domain\":\"ha_onecontrol\",\"options\":{\"enable_hold_cover_control\":$1}}]}}" > "$HA_CONFIG/.storage/core.config_entries"; }
live=$HA_CONFIG/custom_components/ha_onecontrol
a() { "$run" "$pack/argus.sh" "$@"; }
says() { a check | grep -q "$1" || { echo "FAILED: check should say: $1"; a check; exit 1; }; }
refuses() { before=$(cd "$HA_CONFIG/custom_components" && find . -type f -exec sha256sum {} + | sort | sha256sum)
  if a "$1" >/dev/null; then echo "FAILED: $1 should refuse, $2"; exit 1; fi
  [ "$before" = "$(cd "$HA_CONFIG/custom_components" && find . -type f -exec sha256sum {} + | sort | sha256sum)" ] || { echo "FAILED: $2 changed files"; exit 1; }; }

entries false; says "published 1.0.62, unchanged"
refuses "" "no command"
entries true; refuses install "an option is on"
entries false
echo "# edit" >> "$live/cover.py"; refuses install "a changed file"; refuses rollback "nothing saved"
git -C "$built/source" archive HEAD custom_components | tar -x -C "$HA_CONFIG"
touch "$live/extra.py"; refuses install "an added file"; rm "$live/extra.py"
mv "$pack"/*.tar.gz "$work/good"; echo x > "$pack/onecontrol-1.0.62+rvcc4.tar.gz"; refuses install "a damaged archive"
mv "$work/good" "$pack/onecontrol-1.0.62+rvcc4.tar.gz"
mkdir -p "$live/__pycache__"; touch "$live/__pycache__/x.pyc"
a install >/dev/null; says "test copy 1.0.62+rvcc4, complete"; says "saved and complete"
a install | grep -q Already
[ "$(ls "$HA_CONFIG/custom_components")" = ha_onecontrol ] || { echo "FAILED: a second copy would be loaded"; exit 1; }
echo "# damage" >> "$live/cover.py"; says "NOT 1.0.62"
a rollback >/dev/null; says "published 1.0.62, unchanged"
a install >/dev/null; a rollback >/dev/null; a rollback | grep -q already
echo "argus.sh: all checks passed ($run)"
