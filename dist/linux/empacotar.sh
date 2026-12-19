#!/bin/bash
# uso: dist/linux/empacotar.sh <deb|rpm|appimage|appdir> <versão> [pasta de saída]
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
format=${1:-}; version=${2:-}
die() { echo "empacotar: $*" >&2; exit 1; }
case "$format" in deb|rpm|appimage|appdir) ;; *) die "escolha deb, rpm, appimage ou appdir" ;; esac
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+(~[[:alnum:]][[:alnum:].+]*)?$ ]] \
  || die "informe uma versão, ex.: 0.1.0 ou 0.1.0~teste1"
out=$(realpath -m -- "${3:-$ROOT/build/pacotes-linux}")
mkdir -p -- "$out"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
tree="$work/raiz"
payload="$tree/usr/lib/portbench"
mkdir -p -- "$payload" "$tree/usr/bin" "$tree/usr/share/applications" "$tree/usr/share/pixmaps"

# Seleciona o código da aplicação sem build local, ajustes de perfis ou caches. A lista é a mesma da instalação para
# o usuário (lib/instalar.sh), para os pacotes e o "portbench instalar" não divergirem.
# shellcheck source=lib/instalar.sh
. "$ROOT/lib/instalar.sh"
tar -C "$ROOT" --exclude=__pycache__ --exclude='*.pyc' --exclude='local.conf' -cf - "${PORTBENCH_ARQUIVOS[@]}" \
  | tar -C "$payload" -xf -
ln -s ../lib/portbench/portbench "$tree/usr/bin/portbench"
ln -s ../../lib/portbench/image/icon.png "$tree/usr/share/pixmaps/games.portbench.png"
install -m 644 "$HERE"/*.desktop "$tree/usr/share/applications/"

if [ "$format" = rpm ] || [ "$format" = deb ]; then
  printf '%s\n' "$format" > "$payload/.pacote-sistema"
fi
case "$format" in
  deb)
    command -v dpkg-deb >/dev/null || die "instale dpkg-deb para gerar o DEB"
    mkdir -p "$tree/DEBIAN" "$tree/usr/share/doc/portbench"
    { printf 'Version: %s\n' "$version"; cat "$HERE/deb.control"; } > "$tree/DEBIAN/control"
    { printf 'Copyright 2026 FerreiraTechLab\n\n'; cat "$ROOT/LICENSE"; } > "$tree/usr/share/doc/portbench/copyright"
    dpkg-deb --root-owner-group --build "$tree" "$out/portbench_${version}_all.deb"
    ;;
  rpm)
    command -v rpmbuild >/dev/null || die "instale rpmbuild para gerar o RPM"
    # shellcheck source=lib/setup.sh
    . "$ROOT/lib/setup.sh"
    requires=$( { printf '%s\n' bash sudo procps-ng dbus-daemon; setup_pacotes_fedora; } | paste -sd ',')
    rpmbuild -bb --define "_topdir $work/rpm" --define "portbench_version $version" \
      --define "portbench_payload $tree" --define "portbench_requires $requires" "$HERE/portbench.spec"
    cp -- "$work/rpm/RPMS/noarch/"*.rpm "$out/"
    ;;
  appimage|appdir)
    arch=${ARCH:-$(uname -m)}
    case "$arch" in x86_64|aarch64) ;; *) die "a AppImage usa x86_64 ou aarch64" ;; esac
    appdir="$work/portbench.AppDir"
    mv -T -- "$tree" "$appdir"
    install -m 755 "$HERE/AppRun" "$appdir/AppRun"
    sed 's/^Exec=.*/Exec=portbench setup --gui/' "$HERE/games.portbench.Bancada.desktop" \
      > "$appdir/games.portbench.Bancada.desktop"
    ln -s usr/share/pixmaps/games.portbench.png "$appdir/games.portbench.png"
    ln -s games.portbench.png "$appdir/.DirIcon"
    hash=$(cd "$appdir/usr/lib/portbench"; find . -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16)
    printf '%s-%s\n' "$version" "$hash" > "$appdir/versao"
    name="$out/portbench-setup-${version}-${arch}"
    if [ "$format" = appdir ]; then
      [ ! -e "$name.AppDir" ] || die "já existe $name.AppDir"
      cp -a -- "$appdir" "$name.AppDir"
    else
      tool=${APPIMAGETOOL:-appimagetool}
      command -v "$tool" >/dev/null || die "indique appimagetool com APPIMAGETOOL"
      runtime=()
      if [ -n "${APPIMAGETOOL_RUNTIME_FILE:-}" ]; then
        runtime=(--runtime-file "$APPIMAGETOOL_RUNTIME_FILE")
      fi
      ARCH="$arch" APPIMAGE_EXTRACT_AND_RUN=1 "$tool" "${runtime[@]}" "$appdir" "$work/portbench.AppImage"
      install -m 755 "$work/portbench.AppImage" "$name.AppImage"
    fi
    ;;
esac
