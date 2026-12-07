#!/bin/bash
# overlay/mesa.sh — compila o Mesa (virgl + GLES 1) para <build>/overlay/<destino>
# uso: overlay/mesa.sh <pasta-build> [versão] [prefixo] [plataformas] [destino] [base] [glvnd] [SDL] [commit KNULLI]
#   padrão (dArkOS): 25.0.7  /opt/portbench-mesa  ""             opt/portbench-mesa  trixie    sim
#   ROCKNIX:         26.2.4  /usr                 wayland,x11    rocknix-mesa        trixie    sim
#   AmberELEC:       23.3.6  /usr                 ""             amber-mesa          bookworm  nao
#   KNULLI:          23.3.6  /usr                 ""             knulli-mesa         bookworm  nao  2.32.8  <commit>
# base: o Debian do container (a glibc e o libstdc++ dele são o mínimo que o Mesa vai exigir no CFW).
# glvnd: nao = o Mesa fornece o libEGL/libGLES direto (CFW sem libglvnd, como o AmberELEC).
# SDL + commit: também compila o SDL do CFW com os patches dele (knulli-cfw/distribution nesse commit) e KMSDRM.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
BUILD=$(realpath "${1:?informe a pasta build}")
V=${2:-25.0.7}; P=${3:-/opt/portbench-mesa}; PLAT=${4-}; DEST=${5:-opt/portbench-mesa}
BASE=${6:-trixie}; GLVND=${7:-sim}; SDLV=${8-}; KNULLI=${9-}
WORK="$BUILD/mesa-work-$(echo "$DEST" | tr / _)"

rm -rf "$WORK"; mkdir -p "$WORK"
cp "$HERE/inner-mesa.sh" "$HERE/apt-snapshot.sh" "$HERE/conferir.sh" "$HERE/fontes.sha256" "$HERE/licencas.sh" "$HERE/../lib/progress.sh" "$WORK/"
# o container grava o progresso em /work/progresso; daqui ele segue para o arquivo da interface
FWD=""
if [ -n "${PORTBENCH_PROGRESS:-}" ]; then
  : > "$WORK/progresso"
  tail -n +1 -F "$WORK/progresso" 2>/dev/null >> "$PORTBENCH_PROGRESS" &
  FWD=$!
fi
trap '[ -n "$FWD" ] && kill "$FWD" 2>/dev/null' EXIT
# imagem base fixada por digest (overlay/imagens.conf): DEBIAN_TRIXIE, DEBIAN_BOOKWORM...
. "$HERE/imagens.conf"
VAR="DEBIAN_$(echo "$BASE" | tr '[:lower:]' '[:upper:]')"
IMG=${!VAR:-}
[ -n "$IMG" ] || { echo "ERRO: base '$BASE' sem imagem fixada em overlay/imagens.conf ($VAR)"; exit 1; }
podman run --rm --platform linux/arm64 -v "$WORK":/work:Z -e DEBIAN_SNAPSHOT="$DEBIAN_SNAPSHOT" ${PORTBENCH_PROGRESS:+-e PORTBENCH_PROGRESS=/work/progresso} \
  "$IMG" bash /work/inner-mesa.sh "$V" "$P" "$PLAT" "$DEST" "$GLVND" "$SDLV" "$KNULLI"
[ -n "$FWD" ] && { sleep 1; kill "$FWD" 2>/dev/null; FWD=""; }
mkdir -p "$(dirname "$BUILD/overlay/$DEST")"
rm -rf "${BUILD:?}/overlay/$DEST"
mv "$WORK/out/$DEST" "$BUILD/overlay/$DEST"
rm -rf "$WORK"
echo "OK: $BUILD/overlay/$DEST"
