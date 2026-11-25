#!/bin/sh
# Roda DENTRO da VM muOS: instala o port no cartão e o deixa como autorun do portbench.
# Para voltar ao normal: rm /mnt/mmc/portbench-autorun.sh
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
SD=${1:-/mnt/mmc}
mkdir -p "$SD/ports/love-teste" "$SD/ROMS/Ports"
cp -r "$HERE/game" "$SD/ports/love-teste/"
cp "$HERE/love-teste.sh" "$SD/ROMS/Ports/love-teste.sh"
printf '#!/bin/sh\nexec bash %s/ROMS/Ports/love-teste.sh\n' "$SD" > "$SD/portbench-autorun.sh"
echo "instalado: $SD/ROMS/Ports/love-teste.sh (roda no próximo boot)"
