#!/bin/bash
# O polkit limpa o ambiente. Reconstrói só as variáveis que o provisionamento precisa.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
COMUM=${1:?informe a pasta comum}
VDIR=${2:?informe a pasta da VM}
PORTBENCH_PROGRESS=$3
shift 3
# Os perfis usam SUDO_USER para devolver ao usuário os arquivos criados como root.
SUDO_USER=$(id -nu -- "${PKEXEC_UID:?execute pelo pkexec}")
export ROOT COMUM VDIR PORTBENCH_PROGRESS SUDO_USER
exec "$ROOT/lib/provision.sh" "$@"
