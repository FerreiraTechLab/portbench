#!/bin/sh
# overlay/apt-snapshot.sh — roda no container do build, antes do apt-get update: aponta o apt para o
# snapshot.debian.org na data fixada (DEBIAN_SNAPSHOT, de overlay/imagens.conf). Sem isto, o apt baixava a versão do
# dia dos pacotes, e dois builds da mesma identidade podiam sair diferentes.
set -eu
[ -n "${DEBIAN_SNAPSHOT:-}" ] || { echo "ERRO: sem DEBIAN_SNAPSHOT (overlay/imagens.conf)"; exit 1; }
for f in /etc/apt/sources.list.d/*.sources; do
  [ -f "$f" ] || continue
  sed -i -E "s#^URIs: https?://deb\.debian\.org/(debian(-security)?)/?\$#URIs: http://snapshot.debian.org/archive/\1/$DEBIAN_SNAPSHOT#" "$f"
done
# os Release do snapshot já expiraram (Valid-Until); o snapshot às vezes recusa por excesso de pedidos: tenta de novo
cat > /etc/apt/apt.conf.d/99portbench-snapshot <<APT
Acquire::Check-Valid-Until "false";
Acquire::Retries "5";
APT
if grep -h '^URIs:' /etc/apt/sources.list.d/*.sources | grep -v snapshot.debian.org >/dev/null; then
  echo "ERRO: sobrou fonte do apt fora do snapshot:"; grep -h '^URIs:' /etc/apt/sources.list.d/*.sources; exit 1
fi
echo "== apt no snapshot.debian.org de $DEBIAN_SNAPSHOT"
