#!/bin/bash
# Port mínimo em Love, no formato do PortMaster. Usa o Love 11.5 que vem com o PortMaster.
# Acha o PortMaster como os ports oficiais (inclusive $XDG_DATA_HOME/PortMaster, o do Batocera/KNULLI).
XDG_DATA_HOME=${XDG_DATA_HOME:-$HOME/.local/share}
for controlfolder in /mnt/mmc/MUOS/PortMaster /opt/system/Tools/PortMaster /opt/tools/PortMaster \
                     "$XDG_DATA_HOME/PortMaster" /roms/ports/PortMaster; do
  [ -f "$controlfolder/control.txt" ] && break
done
source "$controlfolder/control.txt"
[ -f "${controlfolder}/mod_${CFW_NAME}.txt" ] && source "${controlfolder}/mod_${CFW_NAME}.txt"
get_controls

GAMEDIR="/$directory/ports/love-teste"
# como os ports do PortMaster: a saída fica em log.txt (o frontend do CFW a joga fora)
> "$GAMEDIR/log.txt" && exec > >(tee "$GAMEDIR/log.txt") 2>&1
source "$controlfolder/runtimes/love_11.5/love.txt"
export SDL_GAMECONTROLLERCONFIG="$sdl_controllerconfig"
export XDG_DATA_HOME="$GAMEDIR/saves"
mkdir -p "$XDG_DATA_HOME"
cd "$GAMEDIR" || exit 1
$LOVE_RUN "$GAMEDIR/game"
