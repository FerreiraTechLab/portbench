#!/bin/bash
# kernel/id.sh — identidade do kernel que o repositório pede: versão, opções do virt.config (sem comentários) e
# patches. O kernel/build.sh a grava em <comum>/Image-virt.id; o portbench compara para saber se um Image-virt
# compilado antes (ex.: sem uma opção nova que um perfil precisa) está desatualizado.
# uso: kernel/id.sh [versão]   (padrão: a do kernel/build.sh)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
VER=${1:-${KERNEL_VERSION:-$(sed -n 's/^VER=\${KERNEL_VERSION:-\(.*\)}$/\1/p' "$HERE/build.sh")}}
{
  echo "$VER"
  grep -vE '^[[:space:]]*(#|$)' "$HERE/virt.config" | sed 's/[[:space:]]//g' | LC_ALL=C sort -u
  cat "$HERE"/patches/*.patch 2>/dev/null || true
} | md5sum | cut -c1-12
