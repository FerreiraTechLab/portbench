#!/bin/bash
# lib/provision-id.sh <perfil> — a "versão" do que o provision instala no disco de uma VM desse perfil: o hash dos
# arquivos do repositório que ele copia ou usa (guest/, examples/, profiles/<perfil>/ e os ajudantes de lib/).
# O provision grava em <pasta da VM>/provision.id; o portbench json compara, e a interface avisa quando a VM está
# com arquivos de antes de alguma mudança (ex.: uma correção no perfil). O overlay compilado (comum/) não entra.
set -euo pipefail
ROOT=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
P=${1:?uso: provision-id.sh <perfil>}
cd "$ROOT"
[ -d "profiles/$P" ] || { echo "perfil desconhecido: $P" >&2; exit 2; }
find guest examples "profiles/$P" lib/provision.sh lib/initramfs.py lib/bootimg.py lib/*-init.sh -type f -print0 \
  | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16
