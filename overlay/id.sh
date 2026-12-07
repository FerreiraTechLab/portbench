#!/bin/bash
# overlay/id.sh — identidade de um overlay: o hash dos insumos do build, como o kernel/id.sh faz com o kernel.
#   overlay/id.sh            o overlay comum (SDL, Mesa do Debian, studio-pad, opt/portbench-mesa)
#   overlay/id.sh <perfil>   a parte extra do perfil (OVERLAY_EXTRA no profile.conf), ex.: knulli
# O build grava a identidade em <comum>/overlay/.id (comum) e em <comum>/overlay/<destino>/.id (extra); os pacotes
# e o manifesto da distribuição usam a mesma (docs/formato-pacotes.md). Mudou um insumo, mudou a identidade.
set -euo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
ROOT=$(dirname "$HERE")
cd "$HERE"
if [ -z "${1:-}" ]; then
  # o comum: build.sh + inner.sh (container Debian) + src/ + o Mesa com GLES 1 (mesa.sh com os padrões)
  { echo comum; cat build.sh inner.sh mesa.sh inner-mesa.sh; find src -type f -print0 | LC_ALL=C sort -z | xargs -0 cat; } \
    | sha256sum | cut -c1-12
else
  C="$ROOT/profiles/$1/profile.conf"
  [ -f "$C" ] || { echo "perfil desconhecido: $1" >&2; exit 2; }
  X=$(OVERLAY_EXTRA=""; . "$C"; echo "${OVERLAY_EXTRA:-}")
  [ -n "$X" ] || { echo "o perfil $1 não tem parte extra no overlay (OVERLAY_EXTRA)" >&2; exit 3; }
  # só os parâmetros do build (destino:versão:prefixo:...) e os scripts que o fazem; o resto do perfil não entra
  { echo "extra $X"; cat mesa.sh inner-mesa.sh; } | sha256sum | cut -c1-12
fi
