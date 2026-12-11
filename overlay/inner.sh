#!/bin/bash
# overlay/inner.sh — roda DENTRO do container Debian arm64 (chamado por overlay/build.sh)
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
SDL_VERSION=2.28.5

sh /work/apt-snapshot.sh           # pacotes numa data fixa (overlay/imagens.conf)
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  build-essential cmake ninja-build pkg-config curl ca-certificates patchelf file binutils \
  libdrm-dev libgbm-dev libegl-dev libgles-dev libgl-dev libudev-dev libdbus-1-dev \
  libasound2-dev libpulse-dev libpipewire-0.3-dev \
  libegl-mesa0 libgbm1 libgl1-mesa-dri libgles2 libegl1 kmscube >/dev/null
echo "== Mesa no container: $(dpkg-query -W -f='${Version}' libegl-mesa0)"

# ---------- SDL com KMSDRM ----------
cd /tmp
curl -fsSL -o SDL2.tar.gz "https://github.com/libsdl-org/SDL/releases/download/release-$SDL_VERSION/SDL2-$SDL_VERSION.tar.gz"
sh /work/conferir.sh "SDL2-$SDL_VERSION.tar.gz" SDL2.tar.gz
tar xf SDL2.tar.gz
# incompatible-pointer-types: o GCC 14 tornou erro o que no SDL_pipewire.c do 2.28.5 era aviso
# (pw_proxy* onde os headers novos do PipeWire declaram pw_node*; o ponteiro é o mesmo objeto)
cmake -S "SDL2-$SDL_VERSION" -B sdl-build -G Ninja -Wno-dev \
  -DCMAKE_C_FLAGS=-Wno-error=incompatible-pointer-types \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/tmp/sdl-inst \
  -DSDL_SHARED=ON -DSDL_STATIC=OFF -DSDL_TEST=ON -DSDL_TESTS=OFF \
  -DSDL_KMSDRM=ON -DSDL_KMSDRM_SHARED=ON -DSDL_X11=OFF -DSDL_WAYLAND=OFF -DSDL_VULKAN=OFF \
  -DSDL_OPENGL=ON -DSDL_OPENGLES=ON \
  -DSDL_ALSA=ON -DSDL_PULSEAUDIO=ON -DSDL_PIPEWIRE=ON -DSDL_LIBUDEV=ON -DSDL_DBUS=ON
cmake --build sdl-build
cmake --install sdl-build >/dev/null

SDLSO=$(ls /tmp/sdl-inst/lib/libSDL2-2.0.so.0.* | head -n 1)
# sem grep -q: ele sai no 1º achado, o strings leva SIGPIPE e o pipefail acusa erro falso
if ! strings "$SDLSO" | grep -x KMSDRM >/dev/null; then echo "ERRO: SDL compilado sem KMSDRM"; exit 1; fi
echo "== SDL: $(basename "$SDLSO"), backends: $(strings "$SDLSO" | grep -ixE 'kmsdrm|mali|x11|wayland|offscreen|dummy' | sort -u | tr '\n' ' ')"

# ---------- montagem ----------
O=/work/overlay
L=$O/usr/lib/aarch64-linux-gnu      # mesmo caminho do Debian: os caminhos internos do Mesa continuam valendo
M=/usr/lib/aarch64-linux-gnu
B=$O/opt/studio/bin
mkdir -p "$L/dri" "$L/gbm" "$O/usr/share/glvnd/egl_vendor.d" "$B"

cp -L "$SDLSO" "$L/"
ln -sf "$(basename "$SDLSO")" "$L/libSDL2-2.0.so.0"

for n in libEGL.so.1 libGLESv2.so.2 libGLESv1_CM.so.1 libGLdispatch.so.0 libEGL_mesa.so.0 libgbm.so.1; do
  cp -L "$M/$n" "$L/"
done
ln -sf libEGL.so.1 "$L/libEGL.so"
ln -sf libGLESv2.so.2 "$L/libGLESv2.so"

for d in virtio_gpu_dri.so kms_swrast_dri.so swrast_dri.so; do
  if [ -e "$M/dri/$d" ]; then cp -L "$M/dri/$d" "$L/dri/"; fi
done
if [ ! -e "$L/dri/virtio_gpu_dri.so" ]; then echo "ERRO: driver virtio_gpu do Mesa não encontrado"; exit 1; fi
cp -L "$M"/gbm/*.so "$L/gbm/" 2>/dev/null || true
if [ -d /usr/share/drirc.d ]; then cp -r /usr/share/drirc.d "$O/usr/share/"; fi

# glvnd com caminho absoluto: não depende de busca de biblioteca
printf '{"file_format_version":"1.0.0","ICD":{"library_path":"/usr/lib/aarch64-linux-gnu/libEGL_mesa.so.0"}}\n' \
  > "$O/usr/share/glvnd/egl_vendor.d/50_mesa.json"

# ---------- ferramentas ----------
cp /usr/bin/kmscube "$B/"
# Fora do CMake do SDL: lá os testes só ligam com o SDL estático e não testariam a .so do overlay.
T=/tmp/SDL2-$SDL_VERSION/test
for t in testgles2 testgamecontroller; do
  gcc -O2 -I/tmp/sdl-inst/include/SDL2 -I"$T" -DHAVE_OPENGLES2 -o "$B/$t" "$T/$t.c" "$T/testutils.c" \
    -L/tmp/sdl-inst/lib -lSDL2_test -lSDL2 -lm
  # o patchelf abaixo troca o rpath; aqui o ldd do fecho precisa achar a SDL compilada
  patchelf --set-rpath "$L" "$B/$t"
done
cp "/tmp/SDL2-$SDL_VERSION"/test/*.bmp "$B/" 2>/dev/null || true   # imagens do testgamecontroller
# estático: só usa a libc, e assim roda em qualquer CFW, com glibc mais velha que a do Debian (AmberELEC: 2.36)
# -t: o linker lista os arquivos que entraram, para o registro de licenças lá embaixo
gcc -O2 -Wall -static -Wl,-t -o "$B/studio-pad" /work/studio-pad.c > /tmp/studio-pad.link

# ---------- dependências (fecho do ldd) ----------
# Fica de fora o que o CFW já tem e precisa ser o dele: glibc, udev, áudio, dbus.
EXCL='^(ld-linux-aarch64\.so|libc\.so|libm\.so|libpthread\.so|libdl\.so|librt\.so|libresolv\.so|libudev\.so|libasound\.so|libpulse|libpipewire|libdbus-1\.so)'
for pass in 1 2 3; do
  find "$L" "$B" -type f \( -name '*.so*' -o -perm -u+x \) -print0 |
    { xargs -0 ldd 2>/dev/null || true; } | awk '$2=="=>" && $3 ~ /^\// {print $3}' | sort -u |
    while read -r lib; do
      b=$(basename "$lib")
      if echo "$b" | grep -Eq "$EXCL"; then continue; fi
      if [ ! -e "$L/$b" ]; then cp -L "$lib" "$L/$b"; fi
    done
done

# libz3 vazia: o LLVM só a usa no solver SMT, e a do Debian exige CXXABI_1.3.15, mais nova que a libstdc++
# de CFWs como o muOS. Assim programas em C++ usam a libstdc++ original do CFW.
nm -D --undefined-only "$L"/libLLVM*.so* | grep -o 'Z3_[A-Za-z0-9_]*' | sort -u |
  awk '{print "void " $1 "(void) { __builtin_trap(); }"}' > /tmp/z3stub.c
[ -s /tmp/z3stub.c ] || { echo "ERRO: LLVM sem símbolos Z3; reveja a libz3 vazia"; exit 1; }
gcc -shared -fPIC -nostdlib -Wl,-soname,libz3.so.4 -o "$L/libz3.so.4" /tmp/z3stub.c

# RUNPATH absoluto: com $ORIGIN, uma biblioteca aberta pelo link /usr/lib/libEGL.so.1 procuraria as irmãs em /usr/lib
find "$L" -type f -name '*.so*' -exec patchelf --set-rpath /usr/lib/aarch64-linux-gnu {} \;
# só os ELF dinâmicos: o studio-pad é estático (roda até em CFW de glibc antiga) e não tem RUNPATH a trocar;
# o patchelf falha nele e, com set -e, derrubava o build inteiro
for f in "$B"/*; do
  if file "$f" | grep 'ELF.*dynamically linked' >/dev/null; then patchelf --set-rpath /usr/lib/aarch64-linux-gnu "$f"; fi
done

# ---------- licenças: de onde veio cada arquivo (docs/formato-pacotes.md) ----------
# o que não é compilado aqui sai dos pacotes do Debian (do snapshot fixado); sem origem conhecida, o build para
LIC_FILES="SDL:/tmp/SDL2-$SDL_VERSION/LICENSE.txt" bash /work/licencas.sh "$O" "$O/licencas" \
  "libSDL2*=SDL $SDL_VERSION (libsdl.org)" "testgles2=SDL $SDL_VERSION (teste)" "testgamecontroller=SDL $SDL_VERSION (teste)" \
  "*.bmp=SDL $SDL_VERSION (imagens dos testes)" "studio-pad=portbench, GPL-2.0-only (overlay/src/studio-pad.c)" \
  "libz3.so.4=portbench, GPL-2.0-only (stub gerado no build)" \
  "50_mesa.json=portbench, GPL-2.0-only (gerado no build)"

# O studio-pad é estático: leva pedaços da glibc (LGPL-2.1) dentro dele. Vai uma linha a mais no registro, a licença e
# a glibc na lista de fontes; com a fonte dela e o studio-pad.c dá para refazê-lo com outra glibc, como a LGPL pede.
# A libgcc também entra, mas a exceção de runtime do GCC dispensa as fontes. Qualquer outra biblioteca para o build.
grep -oE '/[^ ()]+\.(a|o)' /tmp/studio-pad.link | grep -v '^/tmp/' | sort -u | xargs -r readlink -f | sort -u |
  while read -r f; do dpkg -S "$f" | head -n 1 | cut -d: -f1; done | sort -u > /tmp/studio-pad.pacotes
grep -x libc6-dev /tmp/studio-pad.pacotes >/dev/null || { echo "ERRO: não achei a glibc no link do studio-pad"; exit 1; }
if grep -vxE 'libc6-dev|libgcc-[0-9]+-dev' /tmp/studio-pad.pacotes; then
  echo "ERRO: o studio-pad leva a biblioteca acima, sem licença registrada; trate-a como a glibc"; exit 1
fi
while read -r p; do
  read -r ver src srcver < <(dpkg-query -W -f '${Version} ${source:Package} ${source:Version}\n' "$p")
  cp "/usr/share/doc/$p/copyright" "$O/licencas/debian/$p"
  [ "$p" = libc6-dev ] || { src=""; srcver=""; }
  printf 'opt/studio/bin/studio-pad\t%s (ligado estaticamente)\t%s\t%s\t%s\n' "$p" "$ver" "$src" "$srcver" >> "$O/licencas/arquivos.tsv"
  [ -z "$src" ] || printf '%s\t%s\n' "$src" "$srcver" >> "$O/licencas/fontes-debian.tsv"
done < /tmp/studio-pad.pacotes
LC_ALL=C sort -u -o "$O/licencas/fontes-debian.tsv" "$O/licencas/fontes-debian.tsv"
# o copyright dos pacotes do Debian só aponta para estes textos (LGPL-2.1, GPL-2, Apache-2.0...): vão junto
cp -a /usr/share/common-licenses "$O/licencas/common-licenses"
echo "== studio-pad (estático) leva: $(paste -sd' ' /tmp/studio-pad.pacotes)"

echo "== overlay: $(du -sh "$O" | cut -f1), $(ls "$L" | wc -l) bibliotecas"
echo "== GLIBC máxima exigida: $( (find "$L" "$B" -type f -exec objdump -T {} \; 2>/dev/null || true) | grep -o 'GLIBC_2\.[0-9]*' | sort -uV | tail -n 1)"
