#!/bin/sh
# overlay/conferir.sh <nome oficial> <arquivo baixado> — roda no container do build, logo depois de cada download:
# confere o SHA-256 contra overlay/fontes.sha256. A versão fixa o nome do arquivo; o hash garante que o conteúdo é
# o mesmo de quando a versão foi fixada (um arquivo trocado no servidor para o build aqui).
set -eu
LIST=/work/fontes.sha256
want=$(awk -v f="$1" '$1 !~ /^#/ && $2 == f { print $1 }' "$LIST")
[ -n "$want" ] || { echo "ERRO: $1 sem SHA-256 em overlay/fontes.sha256 (versão nova? acrescente a linha dela)"; exit 1; }
got=$(sha256sum "$2" | cut -d' ' -f1)
[ "$got" = "$want" ] || { echo "ERRO: SHA-256 de $1 não confere: esperado $want, veio $got"; exit 1; }
echo "== $1: SHA-256 conferido"
