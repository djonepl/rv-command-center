#!/bin/sh
# Builds the folder for Argus from the published 1.0.62 source and checks every file.
#   ./build.sh [output folder]      needs git, tar and sha256sum
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$here/build}
commit=3d5f3ca124601c2a87a9ecd40dfc66dd64275b92
version=1.0.62+rvcc11
name=onecontrol-$version

mkdir -p "$out"; out=$(cd "$out" && pwd)
rm -rf "$out/source" "$out/rvcc-onecontrol-install"
git clone -q --depth 1 --branch v1.0.62 https://github.com/phurth/ha-onecontrol "$out/source" 2>/dev/null
cd "$out/source"
[ "$(git rev-parse HEAD)" = "$commit" ] || { echo "STOP: the v1.0.62 tag is not the reviewed source"; exit 1; }
(cd custom_components/ha_onecontrol && sha256sum -c --quiet "$here/stock-1.0.62.sha256")
for patch in "$here"/patches/*.patch; do git apply --whitespace=nowarn "$patch"; done
(cd custom_components/ha_onecontrol && sha256sum -c --quiet "$here/patched-$version.sha256")
# Diagnostic builds never contain movement. A build that does is a different, approved project.
approval=custom_components/ha_onecontrol/motor_approval.py
grep -qx 'MOVEMENT_BUILD = False' "$approval" && grep -qx 'APPROVED: tuple\[ApprovedAwning, ...\] = ()' "$approval" \
  || { echo "STOP: movement is not off in this source"; exit 1; }
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime='2026-12-31 00:00Z' \
    -C custom_components -cf - ha_onecontrol | gzip -n > "$out/$name.tar.gz"
(cd "$out" && sha256sum "$name.tar.gz" | tee "$name.tar.gz.sha256")
# Everything Argus needs, in one folder.
mkdir "$out/rvcc-onecontrol-install"
cp LICENSE "$here/argus.sh" "$here"/*.sha256 "$out/$name.tar.gz" "$out/$name.tar.gz.sha256" "$out/rvcc-onecontrol-install"
tar -C "$out" -czf "$out/rvcc-onecontrol-install.tar.gz" rvcc-onecontrol-install
echo "Built $out/rvcc-onecontrol-install.tar.gz"
