#!/bin/bash
# overlay/build.sh — gera <build>/overlay: o que a VM instala por cima do rootfs do CFW
#   * SDL 2.28.5 com backend KMSDRM (no lugar de SDLs compilados só para Mali)
#   * Mesa (driver virtio_gpu / virgl) + libglvnd + dependências, no lugar do libmali
#   * studio-pad (gamepad uinput) e kmscube/testgles2/testgamecontroller para diagnóstico
#   * Mesa da mesma versão com GLES 1, em opt/portbench-mesa (overlay/mesa.sh)
# Compila num container Debian 13 arm64 (glibc 2.41): roda em CFWs com glibc igual ou mais nova.
# Emulado via qemu-user: de 20 a 40 min na primeira vez.
#
# uso: overlay/build.sh <pasta-build>   (normalmente via: portbench overlay)
# Fedora: sudo dnf install podman qemu-user-static
#         ("exec format error" no podman: sudo systemctl restart systemd-binfmt)
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
BUILD=${1:?informe a pasta build}
WORK="$BUILD/overlay-work"     # só esta pasta é montada no container (o :Z reetiqueta só ela)

rm -rf "$WORK"
mkdir -p "$WORK"
cp "$HERE/src/studio-pad.c" "$HERE/inner.sh" "$HERE/apt-snapshot.sh" "$HERE/conferir.sh" "$HERE/fontes.sha256" "$HERE/licencas.sh" "$WORK/"
# shellcheck source=../lib/progress.sh
. "$HERE/../lib/progress.sh"
pb_stage "Compilando o overlay comum no container (SDL, Mesa do Debian, studio-pad; emulado, ~20–40 min)"

# imagem base fixada por digest (overlay/imagens.conf)
. "$HERE/imagens.conf"
podman run --rm --platform linux/arm64 -v "$WORK":/work:Z -e DEBIAN_SNAPSHOT="$DEBIAN_SNAPSHOT" \
  "$DEBIAN_TRIXIE" bash /work/inner.sh

# a parte de cada perfil (OVERLAY_EXTRA: rocknix-mesa, archr-mesa...) fica: leva quase uma hora para compilar
if [ -d "$BUILD/overlay" ]; then
  for d in "$BUILD/overlay"/*; do
    [ -e "$d" ] || continue
    n=$(basename "$d")
    [ -e "$WORK/overlay/$n" ] || mv "$d" "$WORK/overlay/$n"
  done
fi
rm -rf "$BUILD/overlay"
mv "$WORK/overlay" "$BUILD/overlay"
rm -rf "$WORK"

# Mesa com GLES 1 em opt/portbench-mesa (o do Debian vem sem; o EmulationStation do dArkOS precisa)
"$HERE/mesa.sh" "$BUILD"
# identidade do que foi compilado (overlay/id.sh): a distribuição e o portbench comparam com a do repositório
"$HERE/id.sh" > "$BUILD/overlay/.id"
echo "OK: $BUILD/overlay — agora: portbench create <vm> <perfil> <imagem>"
