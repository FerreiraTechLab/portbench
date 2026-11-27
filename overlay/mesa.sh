#!/bin/bash
# overlay/mesa.sh — compila o Mesa (virgl + GLES 1) para <build>/overlay/<destino>
# uso: overlay/mesa.sh <pasta-build> [versão] [prefixo] [plataformas] [destino]
#   padrão (dArkOS): 25.0.7  /opt/portbench-mesa  ""             opt/portbench-mesa
#   ROCKNIX:         26.2.4  /usr                 wayland,x11    rocknix-mesa
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
BUILD=$(realpath "${1:?informe a pasta build}")
V=${2:-25.0.7}; P=${3:-/opt/portbench-mesa}; PLAT=${4-}; DEST=${5:-opt/portbench-mesa}
WORK="$BUILD/mesa-work-$(echo "$DEST" | tr / _)"

rm -rf "$WORK"; mkdir -p "$WORK"
cp "$HERE/inner-mesa.sh" "$WORK/"
podman run --rm --platform linux/arm64 -v "$WORK":/work:Z \
  docker.io/library/debian:trixie bash /work/inner-mesa.sh "$V" "$P" "$PLAT" "$DEST"
mkdir -p "$(dirname "$BUILD/overlay/$DEST")"
rm -rf "${BUILD:?}/overlay/$DEST"
mv "$WORK/out/$DEST" "$BUILD/overlay/$DEST"
rm -rf "$WORK"
echo "OK: $BUILD/overlay/$DEST"
