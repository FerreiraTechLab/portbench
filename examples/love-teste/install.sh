#!/bin/sh
# Roda DENTRO da VM: instala o port no cartão.
#   muOS:   dados em /mnt/mmc/ports, script em /mnt/mmc/ROMS/Ports; vira o autorun do portbench
#   dArkOS: dados e script em /roms/ports; vira o autorun do portbench
#   KNULLI: dados e script em /userdata/roms/ports; aparece em Ports no EmulationStation (sem autorun)
# Para voltar ao normal: apague o portbench-autorun.sh da raiz do cartão.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
if [ -n "${1:-}" ]; then SD=$1
elif [ -d /mnt/mmc/MUOS ]; then SD=/mnt/mmc
elif [ -d /userdata/roms/ports ]; then SD=/userdata/roms
else SD=/roms
fi
case "$SD" in /roms|/userdata/roms) SCRIPTS=$SD/ports ;; *) SCRIPTS=$SD/ROMS/Ports ;; esac
mkdir -p "$SD/ports/love-teste" "$SCRIPTS"
cp -r "$HERE/game" "$SD/ports/love-teste/"
cp "$HERE/love-teste.sh" "$SCRIPTS/love-teste.sh"
chmod +x "$SCRIPTS/love-teste.sh"
if [ "$SD" = /userdata/roms ]; then
  # KNULLI/Batocera: o EmulationStation relê a lista de jogos pela API dele
  curl -s http://localhost:1234/reloadgames >/dev/null 2>&1 || true
  echo "instalado: $SCRIPTS/love-teste.sh (Ports > love-teste no menu)"
  exit 0
fi
printf '#!/bin/sh\nexec bash %s/love-teste.sh\n' "$SCRIPTS" > "$SD/portbench-autorun.sh"
chmod +x "$SD/portbench-autorun.sh" 2>/dev/null || true
echo "instalado: $SCRIPTS/love-teste.sh (roda no próximo boot)"
