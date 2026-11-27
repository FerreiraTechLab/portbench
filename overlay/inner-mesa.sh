#!/bin/bash
# overlay/inner-mesa.sh — roda DENTRO do container Debian arm64 (chamado por overlay/mesa.sh)
# uso: inner-mesa.sh <versão> <prefixo> <plataformas> <destino>
# Mesa com virgl, softpipe e GLES 1, nas versões e caminhos que cada perfil pede:
#   * dArkOS: 25.0.7 em /opt/portbench-mesa, sem plataforma de janela. O Mesa do Debian vem sem GLES 1
#     (-Dgles1=disabled), e o EmulationStation do dArkOS só desenha em GLES 1.
#   * ROCKNIX: 26.2.4 em /usr, com wayland e x11 (como o do ROCKNIX, que só traz panfrost). Montado por
#     cima do /usr/lib do squashfs no boot.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
V=${1:?versão do Mesa}; P=${2:?prefixo}; PLAT=${3-}; DEST=${4:?destino}

PKGS="build-essential meson ninja-build pkg-config curl ca-certificates xz-utils patchelf binutils
  python3-mako python3-yaml python3-packaging bison flex
  libdrm-dev libexpat1-dev zlib1g-dev libzstd-dev libglvnd-dev"
case ",$PLAT," in *,wayland,*) PKGS="$PKGS libwayland-dev libwayland-bin libwayland-egl-backend-dev wayland-protocols" ;; esac
case ",$PLAT," in *,x11,*) PKGS="$PKGS libx11-dev libx11-xcb-dev libxext-dev libxfixes-dev libxcb1-dev
  libxcb-dri3-dev libxcb-present-dev libxcb-randr0-dev libxcb-shm0-dev libxcb-sync-dev libxcb-xfixes0-dev
  libxshmfence-dev libxrandr-dev libxxf86vm-dev libxcb-glx0-dev libxcb-dri2-0-dev" ;; esac
apt-get update -qq
# shellcheck disable=SC2086
apt-get install -y -qq --no-install-recommends $PKGS >/dev/null

cd /tmp
curl -fsSL -o mesa.tar.xz "https://archive.mesa3d.org/mesa-$V.tar.xz"
tar xf mesa.tar.xz
meson setup "mesa-$V" build --prefix="$P" --libdir=lib --buildtype=release \
  -Dplatforms="$PLAT" -Dgallium-drivers=virgl,softpipe -Dvulkan-drivers= \
  -Dglx=disabled -Degl=enabled -Dgbm=enabled -Dglvnd=enabled \
  -Dgles1=enabled -Dgles2=enabled -Dllvm=disabled \
  -Dvalgrind=disabled -Dlibunwind=disabled -Dvideo-codecs=
ninja -C build
DESTDIR=/tmp/inst ninja -C build install >/dev/null

# prefixo próprio (/opt/...): as bibliotecas se acham por ele. Em /usr, o sistema já as acha.
if [ "$P" != /usr ]; then
  find "/tmp/inst$P" -name '*.so*' -type f -exec patchelf --set-rpath "$P/lib" {} \;
fi
mkdir -p "/work/out/$DEST"
cp -a "/tmp/inst$P/." "/work/out/$DEST/"
ls -R "/work/out/$DEST/lib" | head -40
echo "== Mesa $V ($PLAT) com GLES 1, prefixo $P -> $DEST"
