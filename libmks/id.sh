#!/bin/bash
# libmks/id.sh — identidade da libmks do PC: o hash dos insumos do build (versão, tarball, imagem, snapshot e
# scripts), como o kernel/id.sh e o overlay/id.sh. O build grava em <comum>/libmks/.id.
set -euo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
cat "$HERE/versao.conf" "$HERE/build.sh" "$HERE/inner.sh" "$HERE/../overlay/apt-snapshot.sh" | sha256sum | cut -c1-12
