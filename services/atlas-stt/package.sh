#!/usr/bin/env bash
# Builds the downloadable package: ./package.sh <output folder>. Writes SHA256SUMS first.
set -euo pipefail
cd "$(dirname "$0")"
FILES=(compose.yaml Dockerfile server.py requirements.txt install.sh test.sh README.md)
sha256sum "${FILES[@]}" >SHA256SUMS
name=atlas-stt-$(sed -n 's/^VERSION = "\(.*\)"/\1/p' server.py).tar.gz
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime=@0 --transform 's,^,atlas-stt/,' -cf - "${FILES[@]}" SHA256SUMS | gzip -n >"$1/$name"
(cd "$1" && sha256sum "$name" | tee "$name.sha256")
