#!/bin/bash
# overlay/inner-mesa.sh — roda DENTRO do container Debian arm64 (chamado por overlay/mesa.sh)
# uso: inner-mesa.sh <versão> <prefixo> <plataformas> <destino> [glvnd: sim|nao]
# Mesa com virgl, softpipe e GLES 1, nas versões e caminhos que cada perfil pede:
#   * dArkOS: 25.0.7 em /opt/portbench-mesa, sem plataforma de janela. O Mesa do Debian vem sem GLES 1
#     (-Dgles1=disabled), e o EmulationStation do dArkOS só desenha em GLES 1.
#   * ROCKNIX: 26.2.4 em /usr, com wayland e x11 (como o do ROCKNIX, que só traz panfrost). Montado por
#     cima do /usr/lib do squashfs no boot.
#   * AmberELEC: 23.3.6 em /usr, sem glvnd, no Debian 12 (glibc 2.36 e libstdc++ GLIBCXX_3.4.30, as do
#     AmberELEC). O sistema só tem o blob Mali; este Mesa cobre o /usr/lib no boot, como no ROCKNIX.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
V=${1:?versão do Mesa}; P=${2:?prefixo}; PLAT=${3-}; DEST=${4:?destino}; GLVND=${5:-sim}

PKGS="build-essential meson ninja-build pkg-config curl ca-certificates xz-utils patchelf binutils
  python3-mako python3-yaml python3-packaging bison flex
  libdrm-dev libexpat1-dev zlib1g-dev libzstd-dev"
if [ "$GLVND" = sim ]; then PKGS="$PKGS libglvnd-dev"; fi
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
# As opções mudaram de tipo entre versões (booleano -> feature): o valor sai do tipo declarado na própria fonte.
mapfile -t OPTS < <(python3 - "mesa-$V" "$GLVND" <<'PY'
import os, re, sys
src, glvnd = sys.argv[1], sys.argv[2] == "sim"
f = next(os.path.join(src, n) for n in ("meson.options", "meson_options.txt") if os.path.exists(os.path.join(src, n)))
types = dict(re.findall(r"option\(\s*'([\w-]+)'\s*,\s*type\s*:\s*'(\w+)'", open(f).read()))
want = {"egl": True, "gbm": True, "glvnd": glvnd, "gles1": True, "gles2": True,
        "llvm": False, "valgrind": False, "libunwind": False}
# driver de software: "softpipe" nas versões novas, "swrast" nas antigas (23.x)
text = open(f).read()
soft = "softpipe" if "'softpipe'" in text else "swrast"
print(f"-Dgallium-drivers=virgl,{soft}")
for name, on in want.items():
    t = types.get(name)
    if t == "feature":
        print(f"-D{name}={'enabled' if on else 'disabled'}")
    elif t == "boolean":
        print(f"-D{name}={'true' if on else 'false'}")
PY
)
meson setup "mesa-$V" build --prefix="$P" --libdir=lib --buildtype=release \
  -Dplatforms="$PLAT" -Dvulkan-drivers= \
  -Dglx=disabled -Dvideo-codecs= "${OPTS[@]}"
ninja -C build
DESTDIR=/tmp/inst ninja -C build install >/dev/null

# prefixo próprio (/opt/...): as bibliotecas se acham por ele. Em /usr, o sistema já as acha.
if [ "$P" != /usr ]; then
  find "/tmp/inst$P" -name '*.so*' -type f -exec patchelf --set-rpath "$P/lib" {} \;
fi
# CFW com o blob Mali (sem glvnd): o libmali é EGL + GLES + GBM numa biblioteca só, e há programas ligados só ao
# libEGL.so ou ao libmali.so.1 que esperam achar as funções GL junto (o EmulationStation do AmberELEC morre com
# "undefined symbol: glGetString"). libmali-compat.so não tem código: só depende das bibliotecas do Mesa, e os nomes
# do Mali (e os antigos libGLES_CM/libGLESv3) passam a apontar para ela ou para o Mesa.
if [ "$GLVND" != sim ]; then
  L="/tmp/inst$P/lib"
  printf '/* libmali-compat (portbench): sem codigo; depende das bibliotecas do Mesa */\n' > /tmp/mali-compat.c
  gcc -shared -nostdlib -fPIC -o "$L/libmali-compat.so" /tmp/mali-compat.c -Wl,-soname,libmali-compat.so \
    -Wl,--no-as-needed -L"$L" -l:libEGL.so.1 -l:libGLESv2.so.2 -l:libGLESv1_CM.so.1 -l:libgbm.so.1
  for n in libEGL.so libmali.so libmali.so.1; do ln -sfn libmali-compat.so "$L/$n"; done
  for n in libGLES_CM.so libGLES_CM.so.1; do ln -sfn libGLESv1_CM.so.1 "$L/$n"; done
  for n in libGLESv3.so libGLESv3.so.3; do ln -sfn libGLESv2.so.2 "$L/$n"; done
fi

mkdir -p "/work/out/$DEST"
cp -a "/tmp/inst$P/." "/work/out/$DEST/"
ls -R "/work/out/$DEST/lib" | head -40
echo "== Mesa $V ($PLAT) com GLES 1, glvnd: $GLVND, prefixo $P -> $DEST"
