#!/bin/bash
# dist/conferir-build.sh <comum> — confere um comum/ compilado antes de empacotar (Épico 2 do plano de distribuição):
#   * o Image-virt é um kernel ARM64 e a identidade gravada é a do checkout (kernel/id.sh);
#   * o overlay comum e cada extra presente têm a identidade do checkout (overlay/id.sh) e a pasta licencas/;
#   * todo binário ELF do overlay é aarch64 (um build no container errado sairia x86-64 sem avisar);
#   * a libmks do PC, se presente, é x86-64, tem o typelib, a licença e a identidade do checkout (libmks/id.sh).
# Sai com erro na primeira coisa errada; serve no CI e em casa.
set -euo pipefail
ROOT=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
C=$(realpath "${1:?uso: dist/conferir-build.sh <comum>}")
die() { echo "conferir: $*" >&2; exit 1; }
ok() { echo "conferir: ok: $*"; }
same_id() {   # <nome> <arquivo .id> <id do checkout>
  [ -f "$2" ] || die "$1 sem identidade gravada ($2)"
  [ "$(tr -d '[:space:]' < "$2")" = "$3" ] || die "$1 com identidade $(cat "$2"), o checkout pede $3"
}

if [ -f "$C/Image-virt" ]; then
  file -b "$C/Image-virt" | grep -i 'arm64' >/dev/null || die "Image-virt não é um kernel ARM64: $(file -b "$C/Image-virt")"
  same_id kernel "$C/Image-virt.id" "$("$ROOT/kernel/id.sh")"
  ok "kernel $(cat "$C/Image-virt.id")"
fi

check_elf() {   # <pasta>
  local bad
  bad=$(find "$1" -type f -print0 | xargs -0 file -N -F $'\t' 2>/dev/null \
        | awk -F'\t' '$2 ~ /ELF/ && $2 !~ /ARM aarch64/ {print $1 ": " $2}' | head -n 5)
  [ -z "$bad" ] || die "binários que não são aarch64:"$'\n'"$bad"
}
# um executável estático leva bibliotecas dentro dele: precisa dizer quais (a licença e as fontes delas vão na release)
check_static() {   # <raiz do overlay> <arquivos.tsv>
  local f rel
  while IFS= read -r f; do
    rel=${f#"$1"/}
    grep -F "$rel"$'\t' "$2" | grep 'ligado estaticamente' >/dev/null \
      || die "$rel é estático e $2 não diz que bibliotecas ele leva"
  done < <(find "$1" -type f -print0 | xargs -0 file -N -F $'\t' 2>/dev/null | awk -F'\t' '$2 ~ /ELF.*statically linked/ && $2 !~ /shared object/ {print $1}')
}

if [ -d "$C/overlay/usr" ]; then
  same_id "overlay comum" "$C/overlay/.id" "$("$ROOT/overlay/id.sh")"
  [ -s "$C/overlay/licencas/arquivos.tsv" ] || die "overlay comum sem licencas/arquivos.tsv"
  check_elf "$C/overlay/opt"; check_elf "$C/overlay/usr"
  check_static "$C/overlay" "$C/overlay/licencas/arquivos.tsv"
  grep '^glibc'$'\t' "$C/overlay/licencas/fontes-debian.tsv" >/dev/null || die "a glibc do studio-pad não está nas fontes"
  ok "overlay comum $(cat "$C/overlay/.id") ($(wc -l < "$C/overlay/licencas/arquivos.tsv") arquivos com origem)"
fi

if [ -d "$C/libmks/lib" ]; then
  same_id libmks "$C/libmks/.id" "$("$ROOT/libmks/id.sh")"
  so=$(find "$C/libmks/lib" -name 'libmks-1.so.*.*' -type f | head -n 1)
  [ -n "$so" ] || die "libmks sem lib/libmks-1.so.<versão>"
  file -b "$so" | grep 'ELF 64-bit LSB shared object, x86-64' >/dev/null || die "libmks não é x86-64: $(file -b "$so")"
  [ -L "$C/libmks/lib/libmks-1.so.0" ] || die "libmks sem o link lib/libmks-1.so.0 (o nome que o typelib procura)"
  [ -s "$C/libmks/girepository-1.0/Mks-1.typelib" ] || die "libmks sem girepository-1.0/Mks-1.typelib"
  [ -s "$C/libmks/licencas/COPYING" ] || die "libmks sem licencas/COPYING"
  ok "libmks $(cat "$C/libmks/.id")"
fi

for conf in "$ROOT"/profiles/*/profile.conf; do
  prof=$(basename "$(dirname "$conf")")
  X=$(OVERLAY_EXTRA=""; . "$conf"; echo "${OVERLAY_EXTRA:-}")
  [ -n "$X" ] || continue
  d="$C/overlay/${X%%:*}"
  [ -d "$d" ] || continue
  same_id "extra ${X%%:*}" "$d/.id" "$("$ROOT/overlay/id.sh" "$prof")"
  [ -s "$d/licencas/arquivos.tsv" ] || die "extra ${X%%:*} sem licencas/arquivos.tsv"
  check_elf "$d"
  check_static "$d" "$d/licencas/arquivos.tsv"
  ok "extra ${X%%:*} $(cat "$d/.id")"
done
