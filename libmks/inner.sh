#!/bin/bash
# libmks/inner.sh — roda no container Debian 13 (amd64) do libmks/build.sh: compila a libmks do tarball conferido
# e grava em /out/libmks o que a interface carrega (biblioteca, typelib) e as licenças.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
sh /apt-snapshot.sh
apt-get update -qq
apt-get install -y -qq --no-install-recommends meson ninja-build gcc pkg-config libgtk-4-dev libepoxy-dev \
  libglib2.0-dev gobject-introspection libgirepository1.0-dev xz-utils >/dev/null
cd /tmp
tar -xf /src.tar.xz
cd "libmks-$LIBMKS_VERSION"
# só a biblioteca e o typelib: sem testes, documentação, vapi nem as ferramentas mks/mks-connect
meson setup build --prefix=/usr --libdir=lib -Dbuildtype=release -Dtests=false -Ddocs=false -Dvapi=false \
  -Dintrospection=enabled -Dinstall-tools=false
ninja -C build
DESTDIR=/tmp/dest ninja -C build install
o=/out/libmks
mkdir -p "$o/lib" "$o/girepository-1.0" "$o/licencas"
cp -a "/tmp/dest/usr/lib/libmks-1.so.$LIBMKS_VERSION" "/tmp/dest/usr/lib/libmks-1.so.0" "$o/lib/"
cp /tmp/dest/usr/lib/girepository-1.0/Mks-1.typelib "$o/girepository-1.0/"
cp COPYING "$o/licencas/COPYING"
# o que a biblioteca usa do sistema em tempo de execução, e com que versões ela foi compilada
{
  echo "libmks $LIBMKS_VERSION (GNOME), licença LGPL-2.1-or-later (COPYING), compilada sem modificações do tarball"
  echo "oficial, conferido pelo SHA-256 publicado. O código-fonte correspondente está em"
  echo "portbench-fontes-libmks-<identidade>.tar, na mesma release, com a receita do build (libmks/ do portbench)."
  echo "Para trocar esta biblioteca por outra compilada por você, substitua lib/libmks-1.so.0 (mesma ABI)."
  echo
  echo "Compilada no Debian 13 (snapshot.debian.org $DEBIAN_SNAPSHOT) contra:"
  dpkg-query -W -f='  ${Package} ${Version}\n' libgtk-4-dev libglib2.0-dev libepoxy-dev libcairo2-dev libc6-dev 2>/dev/null
  echo
  echo "Bibliotecas que ela carrega do sistema (não vêm junto):"
  objdump -p "$o/lib/libmks-1.so.$LIBMKS_VERSION" | awk '/NEEDED/ {print "  " $2}'
} > "$o/licencas/LEIA-ME.txt"
