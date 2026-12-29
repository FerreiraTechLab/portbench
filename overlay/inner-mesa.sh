#!/bin/bash
# overlay/inner-mesa.sh — roda DENTRO do container Debian arm64 (chamado por overlay/mesa.sh)
# uso: inner-mesa.sh <versão> <prefixo> <plataformas> <destino> [glvnd: sim|nao] [versão do SDL] [commit do KNULLI]
# Mesa com virgl, softpipe e GLES 1, nas versões e caminhos que cada perfil pede:
#   * dArkOS: 25.0.7 em /opt/portbench-mesa, sem plataforma de janela. O Mesa do Debian vem sem GLES 1
#     (-Dgles1=disabled), e o EmulationStation do dArkOS só desenha em GLES 1.
#   * ROCKNIX: 26.2.4 em /usr, com wayland e x11 (como o do ROCKNIX, que só traz panfrost). Montado por
#     cima do /usr/lib do squashfs no boot.
#   * AmberELEC: 23.3.6 em /usr, sem glvnd, no Debian 12 (glibc 2.36 e libstdc++ GLIBCXX_3.4.30, as do
#     AmberELEC). O sistema só tem o blob Mali; este Mesa cobre o /usr/lib no boot, como no ROCKNIX.
#   * KNULLI: o mesmo do AmberELEC e mais o SDL do próprio KNULLI (versão + patches do Batocera, que o
#     EmulationStation exige: SDL_JoystickDevicePathById etc.) com KMSDRM no lugar do driver Mali, e o libdrm,
#     que o KNULLI não traz (o blob Mali desenha no fbdev).
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
# shellcheck source=../lib/progress.sh
. /work/progress.sh            # pb_stage/pb_ninja (o progresso vai para /work/progresso, se a interface pediu)
V=${1:?versão do Mesa}; P=${2:?prefixo}; PLAT=${3-}; DEST=${4:?destino}; GLVND=${5:-sim}
SDLV=${6-}; KNULLI=${7-}

PKGS="build-essential meson ninja-build pkg-config curl ca-certificates xz-utils patchelf binutils
  python3-mako python3-yaml python3-packaging bison flex
  libdrm-dev libexpat1-dev zlib1g-dev libzstd-dev"
if [ "$GLVND" = sim ]; then PKGS="$PKGS libglvnd-dev"; fi
if [ -n "$SDLV" ]; then PKGS="$PKGS patch libgbm-dev libegl-dev libgles-dev libasound2-dev libpulse-dev
  libpipewire-0.3-dev libudev-dev libdbus-1-dev"; fi
case ",$PLAT," in *,wayland,*) PKGS="$PKGS libwayland-dev libwayland-bin libwayland-egl-backend-dev wayland-protocols" ;; esac
case ",$PLAT," in *,x11,*) PKGS="$PKGS libx11-dev libx11-xcb-dev libxext-dev libxfixes-dev libxcb1-dev
  libxcb-dri3-dev libxcb-present-dev libxcb-randr0-dev libxcb-shm0-dev libxcb-sync-dev libxcb-xfixes0-dev
  libxshmfence-dev libxrandr-dev libxxf86vm-dev libxcb-glx0-dev libxcb-dri2-0-dev" ;; esac
# no container emulado (arm64 no PC x86) o apt leva minutos sem imprimir nada: avisa as etapas
pb_stage "Instalando as ferramentas de compilação no container (emulado: minutos sem saída)"
sh /work/apt-snapshot.sh           # pacotes numa data fixa (overlay/imagens.conf)
apt-get update -qq
# shellcheck disable=SC2086
apt-get install -y -qq --no-install-recommends $PKGS >/dev/null
pb_stage "Baixando o Mesa $V"

cd /tmp
curl -fsSL -o mesa.tar.xz "https://archive.mesa3d.org/mesa-$V.tar.xz"
sh /work/conferir.sh "mesa-$V.tar.xz" mesa.tar.xz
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
pb_stage "Configurando o Mesa $V"
meson setup "mesa-$V" build --prefix="$P" --libdir=lib --buildtype=release \
  -Dplatforms="$PLAT" -Dvulkan-drivers= \
  -Dglx=disabled -Dvideo-codecs= "${OPTS[@]}"
pb_stage "Compilando o Mesa $V (a parte mais demorada)"
ninja -C build | pb_ninja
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
  for n in libEGL.so libmali.so libmali.so.0 libmali.so.1; do ln -sfn libmali-compat.so "$L/$n"; done
  for n in libGLES_CM.so libGLES_CM.so.1; do ln -sfn libGLESv1_CM.so.1 "$L/$n"; done
  for n in libGLESv3.so libGLESv3.so.3; do ln -sfn libGLESv2.so.2 "$L/$n"; done
fi

# SDL do CFW, com os patches dele e KMSDRM (KNULLI: o dele só tem o driver Mali, que não acha tela na VM).
# Mesmo nome de arquivo do original (ex.: libSDL2-2.0.so.0.3200.8): cobre o dele, e o ldconfig não volta atrás.
if [ -n "$SDLV" ]; then
  pb_stage "Baixando o SDL $SDLV${KNULLI:+ e os patches do KNULLI}"
  cd /tmp
  curl -fsSL --retry 5 --retry-all-errors -o sdl.tar.gz "https://github.com/libsdl-org/SDL/releases/download/release-$SDLV/SDL2-$SDLV.tar.gz"
  sh /work/conferir.sh "SDL2-$SDLV.tar.gz" sdl.tar.gz
  tar xf sdl.tar.gz
  if [ -n "$KNULLI" ]; then
    # a lista vem de fontes.sha256 (fixada pelo commit, com o SHA-256 de cada patch), não da API do GitHub: sem
    # login, ela limita as consultas por IP e, no CI, os runners dividem IPs (falhava com 429). O patch do Raspberry
    # Pi, que só mexe no configure do vídeo rpi, não está na lista. Aplicados na ordem do buildroot (nome, em C).
    mkdir -p sdl-patches
    D=board/batocera/patches/sdl2
    awk -v p="knulli-sdl2-$KNULLI/" '$1 !~ /^#/ && index($2, p) == 1 { print substr($2, length(p) + 1) }' \
      /work/fontes.sha256 > sdl-patches.txt
    [ -s sdl-patches.txt ] || { echo "ERRO: sem a lista dos patches do SDL do KNULLI $KNULLI em overlay/fontes.sha256"; exit 1; }
    while read -r f; do
      curl -fsSL --retry 5 --retry-all-errors -o "sdl-patches/$f" \
        "https://raw.githubusercontent.com/knulli-cfw/distribution/$KNULLI/$D/$f"
      sh /work/conferir.sh "knulli-sdl2-$KNULLI/$f" "sdl-patches/$f"
    done < sdl-patches.txt
    for f in $(cd sdl-patches && LC_ALL=C ls *.patch); do
      patch -d "SDL2-$SDLV" -p1 -s --forward < "sdl-patches/$f" || { echo "ERRO: patch do SDL não aplicou: $f"; exit 1; }
    done
    echo "== SDL $SDLV: $(ls sdl-patches | wc -l) patches do KNULLI ($KNULLI)"
  fi
  pb_stage "Compilando o SDL $SDLV"
  ( cd "SDL2-$SDLV" && ./configure -q --prefix="$P" --libdir="$P/lib" --disable-static --disable-rpath \
      --enable-video-kmsdrm --disable-video-mali --disable-video-x11 --disable-video-wayland --disable-video-rpi \
      --disable-video-vulkan --disable-video-opengl --enable-video-opengles \
      --enable-alsa --enable-pulseaudio --enable-pipewire --enable-libudev --enable-dbus >/dev/null
    make -s -j"$(nproc)" >/dev/null && make -s install DESTDIR=/tmp/sdl-inst >/dev/null )
  SO=$(cd "/tmp/sdl-inst$P/lib" && ls libSDL2-2.0.so.0.* | head -n 1)
  # sem grep -q: ele sai no primeiro achado, o strings/nm morre com SIGPIPE e o pipefail diria que falhou
  strings "/tmp/sdl-inst$P/lib/$SO" | grep -x KMSDRM >/dev/null || { echo "ERRO: SDL compilado sem KMSDRM"; exit 1; }
  if [ -n "$KNULLI" ] && ! nm -D "/tmp/sdl-inst$P/lib/$SO" | grep ' SDL_JoystickDevicePathById$' >/dev/null; then
    echo "ERRO: SDL sem as funções do Batocera"; exit 1
  fi
  L="/tmp/inst$P/lib"
  cp "/tmp/sdl-inst$P/lib/$SO" "$L/"
  ln -sfn "$SO" "$L/libSDL2-2.0.so.0"; ln -sfn "$SO" "$L/libSDL2.so"
  # libdrm do Debian (o KMSDRM do SDL e o EGL do Mesa precisam; quem já tem um, fica com este por cima)
  cp -L /usr/lib/aarch64-linux-gnu/libdrm.so.2 "$L/"
  echo "== SDL: $SO (KMSDRM) + libdrm.so.2"
fi

mkdir -p "/work/out/$DEST"
cp -a "/tmp/inst$P/." "/work/out/$DEST/"
# licenças (docs/formato-pacotes.md): a libdrm vem do Debian; o SDL e o resto, compilados aqui
LIC="Mesa:/tmp/mesa-$V/docs/license.rst${SDLV:+ SDL:/tmp/SDL2-$SDLV/LICENSE.txt}" \
  LIC_FILES="$LIC" bash /work/licencas.sh "/work/out/$DEST" "/work/out/$DEST/licencas" "libdrm.so.2=@dpkg" \
  ${SDLV:+"libSDL2*=SDL $SDLV (libsdl.org${KNULLI:+, com os patches do KNULLI em $KNULLI})"} "*=Mesa $V (mesa3d.org)"
ls -R "/work/out/$DEST/lib" | head -40
echo "== Mesa $V ($PLAT) com GLES 1, glvnd: $GLVND${SDLV:+, SDL $SDLV}, prefixo $P -> $DEST"
