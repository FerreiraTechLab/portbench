#!/bin/sh
# Roda DENTRO da VM: instala o port no cartão e o deixa como autorun do portbench.
#   muOS:   dados em /mnt/mmc/ports, script em /mnt/mmc/ROMS/Ports
#   dArkOS: dados e script em /roms/ports
# Para voltar ao normal: apague o portbench-autorun.sh da raiz do cartão.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
if [ -n "${1:-}" ]; then SD=$1
elif [ -d /mnt/mmc/MUOS ]; then SD=/mnt/mmc
else SD=/roms
fi
if [ "$SD" = /roms ]; then SCRIPTS=$SD/ports; else SCRIPTS=$SD/ROMS/Ports; fi
mkdir -p "$SD/ports/love-teste" "$SCRIPTS"
cp -r "$HERE/game" "$SD/ports/love-teste/"
cp "$HERE/love-teste.sh" "$SCRIPTS/love-teste.sh"
printf '#!/bin/sh\nexec bash %s/love-teste.sh\n' "$SCRIPTS" > "$SD/portbench-autorun.sh"
chmod +x "$SD/portbench-autorun.sh" 2>/dev/null || true
echo "instalado: $SCRIPTS/love-teste.sh (roda no próximo boot)"
