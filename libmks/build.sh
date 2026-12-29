#!/bin/bash
# libmks/build.sh <comum> — compila a libmks num container Debian 13 amd64 (podman, sem root) e a põe em
# <comum>/libmks: lib/libmks-1.so.0, girepository-1.0/Mks-1.typelib, licencas/ e .id. Usado por "portbench libmks"
# e pelo workflow de release. Versões e imagem fixadas em libmks/versao.conf.
set -euo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
ROOT=$(dirname "$HERE")
die() { echo "libmks: $*" >&2; exit 1; }
COMUM=${1:?uso: libmks/build.sh <comum>}
. "$HERE/versao.conf"
command -v podman >/dev/null || die "falta o podman (portbench setup --build)"
mkdir -p "$COMUM"; COMUM=$(realpath "$COMUM")

# o tarball fica no cache, conferido pelo SHA-256 a cada uso
CACHE=${PORTBENCH_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/portbench}/libmks
mkdir -p "$CACHE"
TAR="$CACHE/libmks-$LIBMKS_VERSION.tar.xz"
if [ ! -f "$TAR" ]; then
  echo "libmks: baixando $LIBMKS_URL"
  curl -fsSL -o "$TAR.part" "$LIBMKS_URL" && mv "$TAR.part" "$TAR"
fi
if [ "$(sha256sum "$TAR" | cut -d' ' -f1)" != "$LIBMKS_SHA256" ]; then
  rm -f "$TAR"
  die "o SHA-256 de libmks-$LIBMKS_VERSION.tar.xz não confere com o de libmks/versao.conf (apagado; rode de novo)"
fi

STAGE=$(mktemp -d "$COMUM/.libmks-build.XXXXXX")
trap 'rm -rf "$STAGE"' EXIT
echo "libmks: compilando a $LIBMKS_VERSION no Debian 13 amd64 (snapshot $LIBMKS_SNAPSHOT)"
podman run --rm --platform linux/amd64 \
  -v "$HERE/inner.sh:/inner.sh:ro,Z" -v "$ROOT/overlay/apt-snapshot.sh:/apt-snapshot.sh:ro,Z" \
  -v "$TAR:/src.tar.xz:ro,Z" -v "$STAGE:/out:Z" \
  -e LIBMKS_VERSION="$LIBMKS_VERSION" -e DEBIAN_SNAPSHOT="$LIBMKS_SNAPSHOT" \
  "$DEBIAN_TRIXIE_AMD64" bash /inner.sh
"$HERE/id.sh" > "$STAGE/libmks/.id"

# troca: o anterior sai inteiro antes de o novo entrar
OLD="$COMUM/.libmks-antiga"
rm -rf "$OLD"
[ ! -e "$COMUM/libmks" ] || mv "$COMUM/libmks" "$OLD"
mv "$STAGE/libmks" "$COMUM/libmks"
rm -rf "$OLD"
echo "libmks: pronta em $COMUM/libmks ($(cat "$COMUM/libmks/.id"))"
