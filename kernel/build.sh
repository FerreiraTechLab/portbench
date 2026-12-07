#!/bin/bash
# kernel/build.sh — kernel arm64 genérico para a máquina 'virt' do QEMU
# uso: kernel/build.sh <pasta-build>   (normalmente via: portbench kernel)
#
# Fedora: sudo dnf install gcc-aarch64-linux-gnu binutils-aarch64-linux-gnu \
#           bc bison flex perl openssl-devel elfutils-libelf-devel
# Pesado: usa todos os núcleos. Para o PC não engasgar: nice -n 19 portbench kernel
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=../lib/progress.sh
. "$HERE/../lib/progress.sh"
BUILD=${1:?informe a pasta build}
# 6.12 LTS com as correções: o 6.12.0 original não compila com GCC 15+ (Fedora atual)
VER=${KERNEL_VERSION:-6.12.119}
WORK=${KERNEL_WORK:-$BUILD}     # onde fica a fonte (grande); só o Image-virt vai para <pasta-build>
SRC="$WORK/linux-$VER"

command -v aarch64-linux-gnu-gcc >/dev/null || { echo "falta o aarch64-linux-gnu-gcc (veja o cabeçalho deste script)"; exit 1; }

if [ ! -d "$SRC" ]; then
  pb_stage "Baixando o Linux $VER (~140 MB)"
  curl -fL -o "$WORK/linux-$VER.tar.xz" "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-$VER.tar.xz"
  # confere pelo sha256sums.asc do kernel.org: a versão fixa o nome, o hash garante o conteúdo
  sum=$(curl -fsSL "https://cdn.kernel.org/pub/linux/kernel/v6.x/sha256sums.asc" | awk -v f="linux-$VER.tar.xz" '$2==f{print $1}')
  [ -n "$sum" ] && [ "$(sha256sum "$WORK/linux-$VER.tar.xz" | cut -d' ' -f1)" = "$sum" ] \
    || { rm -f "$WORK/linux-$VER.tar.xz"; echo "ERRO: o SHA-256 de linux-$VER.tar.xz não confere com o kernel.org"; exit 1; }
  pb_stage "Descompactando a fonte do Linux $VER"
  tar -C "$WORK" -xf "$WORK/linux-$VER.tar.xz"
  rm -f "$WORK/linux-$VER.tar.xz"
fi
cd "$SRC"

# patches do portbench (kernel/patches/*.patch); idempotente: pula os já aplicados
for p in "$HERE"/patches/*.patch; do
  [ -f "$p" ] || continue
  if git apply --check -R "$p" 2>/dev/null; then
    echo "patch já aplicado: $(basename "$p")"
  else
    git apply "$p" && echo "patch aplicado: $(basename "$p")"
  fi
done

export ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu-
pb_stage "Configurando o kernel (defconfig + kernel/virt.config)"
make defconfig

mapfile -t OPTS < <(grep -vE '^[[:space:]]*(#|$)' "$HERE/virt.config")
for o in "${OPTS[@]}"; do ./scripts/config --enable "$o"; done
make olddefconfig

# o olddefconfig descarta em silêncio opções com dependência não satisfeita
FALTANDO=0
for o in "${OPTS[@]}"; do
  grep -q "^CONFIG_$o=y" .config || { echo "FALTOU: CONFIG_$o"; FALTANDO=1; }
done
[ "$FALTANDO" -eq 0 ] || { echo "Ajuste as dependências acima antes de compilar."; exit 1; }

pb_stage "Compilando o kernel $VER ($(nproc) núcleos)"
# progresso pelo número de linhas do build anterior (o make não diz o total; um build do zero dá ~5500)
make -j"$(nproc)" Image 2>&1 | pb_lines "$WORK/.portbench-linhas-kernel" 5500
cp arch/arm64/boot/Image "$BUILD/Image-virt.part" && mv "$BUILD/Image-virt.part" "$BUILD/Image-virt"
"$HERE/id.sh" "$VER" > "$BUILD/Image-virt.id"   # o portbench compara com o repositório (kernel desatualizado?)
echo "OK: $BUILD/Image-virt ($(cat "$BUILD/Image-virt.id"))"
