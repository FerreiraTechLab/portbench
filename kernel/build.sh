#!/bin/bash
# kernel/build.sh — kernel arm64 genérico para a máquina 'virt' do QEMU
# uso: kernel/build.sh <pasta-build>   (normalmente via: portbench kernel)
#
# Fedora: sudo dnf install gcc-aarch64-linux-gnu binutils-aarch64-linux-gnu \
#           bc bison flex perl openssl-devel elfutils-libelf-devel
# Pesado: usa todos os núcleos. Para o PC não engasgar: nice -n 19 portbench kernel
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
BUILD=${1:?informe a pasta build}
# 6.12 LTS com as correções: o 6.12.0 original não compila com GCC 15+ (Fedora atual)
VER=${KERNEL_VERSION:-6.12.119}
WORK=${KERNEL_WORK:-$BUILD}     # onde fica a fonte (grande); só o Image-virt vai para <pasta-build>
SRC="$WORK/linux-$VER"

command -v aarch64-linux-gnu-gcc >/dev/null || { echo "falta o aarch64-linux-gnu-gcc (veja o cabeçalho deste script)"; exit 1; }

if [ ! -d "$SRC" ]; then
  curl -fL -o "$WORK/linux-$VER.tar.xz" "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-$VER.tar.xz"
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

make -j"$(nproc)" Image
cp arch/arm64/boot/Image "$BUILD/Image-virt"
echo "OK: $BUILD/Image-virt"
