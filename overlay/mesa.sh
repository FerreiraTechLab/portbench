#!/bin/bash
# overlay/mesa.sh — compila o Mesa (virgl + GLES 1) para <build>/overlay/<destino>
# uso: overlay/mesa.sh <pasta-build> [versão] [prefixo] [plataformas] [destino] [base] [glvnd]
#   padrão (dArkOS): 25.0.7  /opt/portbench-mesa  ""             opt/portbench-mesa  trixie    sim
#   ROCKNIX:         26.2.4  /usr                 wayland,x11    rocknix-mesa        trixie    sim
#   AmberELEC:       23.3.6  /usr                 ""             amber-mesa          bookworm  nao
# base: o Debian do container (a glibc e o libstdc++ dele são o mínimo que o Mesa vai exigir no CFW).
# glvnd: nao = o Mesa fornece o libEGL/libGLES direto (CFW sem libglvnd, como o AmberELEC).
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
BUILD=$(realpath "${1:?informe a pasta build}")
V=${2:-25.0.7}; P=${3:-/opt/portbench-mesa}; PLAT=${4-}; DEST=${5:-opt/portbench-mesa}
BASE=${6:-trixie}; GLVND=${7:-sim}
WORK="$BUILD/mesa-work-$(echo "$DEST" | tr / _)"

rm -rf "$WORK"; mkdir -p "$WORK"
cp "$HERE/inner-mesa.sh" "$WORK/"
podman run --rm --platform linux/arm64 -v "$WORK":/work:Z \
  docker.io/library/debian:"$BASE" bash /work/inner-mesa.sh "$V" "$P" "$PLAT" "$DEST" "$GLVND"
mkdir -p "$(dirname "$BUILD/overlay/$DEST")"
rm -rf "${BUILD:?}/overlay/$DEST"
mv "$WORK/out/$DEST" "$BUILD/overlay/$DEST"
rm -rf "$WORK"
echo "OK: $BUILD/overlay/$DEST"
