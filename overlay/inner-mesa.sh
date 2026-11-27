#!/bin/bash
# overlay/inner-mesa.sh — roda DENTRO do container Debian arm64 (chamado por overlay/mesa.sh)
# Mesa da mesma versão do Debian trixie, mas com GLES 1, que o Debian desliga (-Dgles1=disabled).
# Sem GLES 1, programas feitos para o Mali que usam GLES 1 (ex.: o EmulationStation do dArkOS)
# não criam contexto (eglCreateContext: EGL_BAD_ALLOC). Só os drivers que a VM usa.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
V=${1:?versão do Mesa}
P=/opt/portbench-mesa

apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  build-essential meson ninja-build pkg-config curl ca-certificates xz-utils patchelf binutils \
  python3-mako python3-yaml python3-packaging bison flex \
  libdrm-dev libexpat1-dev zlib1g-dev libzstd-dev libglvnd-dev >/dev/null

cd /tmp
curl -fsSL -o mesa.tar.xz "https://archive.mesa3d.org/mesa-$V.tar.xz"
tar xf mesa.tar.xz
meson setup "mesa-$V" build --prefix="$P" --libdir=lib --buildtype=release \
  -Dplatforms= -Dgallium-drivers=virgl,softpipe -Dvulkan-drivers= \
  -Dglx=disabled -Degl=enabled -Dgbm=enabled -Dglvnd=enabled \
  -Dgles1=enabled -Dgles2=enabled -Dllvm=disabled \
  -Dvalgrind=disabled -Dlibunwind=disabled -Dvideo-codecs=
ninja -C build
DESTDIR=/tmp/inst ninja -C build install >/dev/null

# as bibliotecas se acham pelo prefixo, sem depender do LD_LIBRARY_PATH do sistema
find "/tmp/inst$P" -name '*.so*' -type f -exec patchelf --set-rpath "$P/lib" {} \;
mkdir -p /work/out
cp -a "/tmp/inst$P" /work/out/
ls -R /work/out/portbench-mesa/lib | head -40
echo "== Mesa $V com GLES 1 em $P"
