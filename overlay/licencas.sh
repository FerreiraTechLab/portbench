#!/bin/bash
# overlay/licencas.sh <raiz do overlay> <pasta licencas> [padrão=origem]... — roda no container do build, no fim
# da montagem: diz de onde veio cada arquivo do overlay e junta as licenças, para a distribuição (docs/formato-pacotes.md).
#
#   padrão=origem   arquivos cujo nome casa com o padrão (glob do shell) vêm de "origem": um componente compilado aqui
#                   (ex.: 'libSDL2*=SDL 2.28.5'), ou @dpkg para forçar a busca nos pacotes do Debian. Os padrões são
#                   tentados em ordem; o que não casar com nenhum é procurado nos pacotes do Debian.
#   LIC_FILES       (ambiente) "nome:arquivo ..." — licenças dos componentes compilados aqui, copiadas para locais/
#
# Grava em <pasta licencas>:
#   arquivos.tsv           arquivo do overlay, origem, versão, pacote-fonte, versão da fonte (vazios se compilado aqui)
#   fontes-debian.tsv      pacote-fonte e versão, uma vez cada (o dist/fontes.sh baixa estes do snapshot.debian.org)
#   debian/<pacote>        o /usr/share/doc/<pacote>/copyright de cada pacote do Debian usado
#   locais/<nome>          as licenças dos componentes compilados aqui (LIC_FILES)
# Um arquivo sem origem conhecida para o build: nada entra na distribuição sem licença.
set -euo pipefail
RAIZ=${1:?raiz do overlay}; OUT=${2:?pasta licencas}; shift 2
mkdir -p "$OUT/debian" "$OUT/locais"
: > "$OUT/arquivos.tsv"
SNAP=${DEBIAN_SNAPSHOT:-}

# dono no dpkg de um arquivo do sistema com este nome (as cópias usaram cp -L: o nome pode ser o de um link)
dpkg_owner() {
  local b=$1 d p r
  for d in /usr/lib/aarch64-linux-gnu /usr/lib/aarch64-linux-gnu/dri /usr/lib/aarch64-linux-gnu/gbm \
           /lib/aarch64-linux-gnu /usr/bin /usr/share/drirc.d /usr/share/glvnd/egl_vendor.d; do
    p="$d/$b"
    [ -e "$p" ] || continue
    for r in "$p" "$(readlink -f "$p")" "/usr${p#/usr}" "$(readlink -f "$p" | sed 's#^/lib/#/usr/lib/#')"; do
      # "libdrm2:arm64: /usr/lib/..." -> libdrm2 (linhas de diversão ficam de fora)
      o=$(dpkg -S "$r" 2>/dev/null | grep -v '^diversion' | head -n 1 | cut -d: -f1 || true)
      [ -n "$o" ] && { echo "$o"; return 0; }
    done
  done
  return 1
}

fail=""
while IFS= read -r -d '' f; do
  rel=${f#"$RAIZ"/}
  case "$rel" in licencas/*) continue ;; esac
  b=$(basename "$f"); origin=""
  for m in "$@"; do
    pat=${m%%=*}
    # shellcheck disable=SC2254
    case "$b" in $pat) origin=${m#*=}; break ;; esac
  done
  if [ -z "$origin" ] || [ "$origin" = "@dpkg" ]; then
    if pkg=$(dpkg_owner "$b") && [ -n "$pkg" ]; then
      read -r ver src srcver < <(dpkg-query -W -f '${Version} ${source:Package} ${source:Version}\n' "$pkg" | head -n 1)
      printf '%s\t%s\t%s\t%s\t%s\n' "$rel" "$pkg" "$ver" "$src" "$srcver" >> "$OUT/arquivos.tsv"
      [ -f "$OUT/debian/$pkg" ] || cp "/usr/share/doc/$pkg/copyright" "$OUT/debian/$pkg" 2>/dev/null \
        || { echo "ERRO: $pkg sem /usr/share/doc/$pkg/copyright"; exit 1; }
      continue
    fi
    fail="$fail $rel"; continue
  fi
  printf '%s\t%s\t\t\t\n' "$rel" "$origin" >> "$OUT/arquivos.tsv"
done < <(find "$RAIZ" -type f -print0 | LC_ALL=C sort -z)
[ -z "$fail" ] || { echo "ERRO: arquivos do overlay sem origem conhecida (nem no dpkg, nem compilados aqui):$fail"; exit 1; }

# pacotes-fonte do Debian, uma vez cada
awk -F'\t' '$4 != "" { print $4 "\t" $5 }' "$OUT/arquivos.tsv" | LC_ALL=C sort -u > "$OUT/fontes-debian.tsv"
[ -z "$SNAP" ] || echo "$SNAP" > "$OUT/snapshot-debian.txt"

# licenças dos componentes compilados aqui
for x in ${LIC_FILES:-}; do
  n=${x%%:*}; a=${x#*:}
  [ -f "$a" ] || { echo "ERRO: licença de $n não encontrada: $a"; exit 1; }
  cp "$a" "$OUT/locais/$n"
done
echo "== licenças: $(wc -l < "$OUT/arquivos.tsv") arquivos, $(ls "$OUT/debian" | wc -l) pacotes do Debian," \
     "$(wc -l < "$OUT/fontes-debian.tsv") pacotes-fonte, $(ls "$OUT/locais" | wc -l) licenças de componentes locais"
