#!/bin/bash
# overlay/mesa.sh — compila o Mesa com GLES 1 para <build>/overlay/opt/portbench-mesa
# uso: overlay/mesa.sh <pasta-build> [versão]   (chamado por overlay/build.sh)
# Versão padrão: a do Mesa do Debian trixie (a mesma do overlay e do dArkOS).
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
BUILD=$(realpath "${1:?informe a pasta build}")
V=${2:-25.0.7}
WORK="$BUILD/mesa-work"

rm -rf "$WORK"; mkdir -p "$WORK"
cp "$HERE/inner-mesa.sh" "$WORK/"
podman run --rm --platform linux/arm64 -v "$WORK":/work:Z \
  docker.io/library/debian:trixie bash /work/inner-mesa.sh "$V"
mkdir -p "$BUILD/overlay/opt"
rm -rf "$BUILD/overlay/opt/portbench-mesa"
mv "$WORK/out/portbench-mesa" "$BUILD/overlay/opt/portbench-mesa"
rm -rf "$WORK"
echo "OK: $BUILD/overlay/opt/portbench-mesa"
