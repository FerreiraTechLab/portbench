#!/bin/sh
# profiles/amberelec/port.sh — roda DENTRO da VM AmberELEC (portbench agente rodando/fechar). Instalado em
# /storage/.portbench/studio pelo provision. Quem abre é a API do próprio EmulationStation (PORT_OPEN no perfil).
# uso: port.sh rodando | fechar
#
# O ES do AmberELEC (fork antigo do do Batocera) não tem /runningGame, e o /emukill responde 200 mas não fecha
# ports. O ES roda o port como "/usr/bin/bash <.sh> -Pports ..." (comando do es_systems.cfg): o -P marca o fim do
# nome, que pode ter espaços.
P_RE='/usr/bin/bash /storage/roms/ports/.*\.sh -P'

case "${1:-}" in
  rodando)
    ps -o args= 2>/dev/null | sed -n 's#^[^/]*/usr/bin/bash \(/storage/roms/ports/.*\.sh\) -P.*#\1#p' | head -n 1
    ;;

  fechar)
    # como o atalho de sair do PortMaster: encerra o port e o que ele abriu (filhos primeiro), TERM e depois KILL.
    # O bash mais antigo é o que o ES abriu; quando ele sai, o ES volta sozinho.
    P=$(ps -o pid=,args= | awk -v re="$P_RE" '$0 ~ re && !/awk/ {print $1; exit}')
    [ -n "$P" ] || exit 0
    tree() { for c in $(pgrep -P "$1"); do tree "$c"; done; echo "$1"; }
    PIDS=$(tree "$P")
    kill -TERM $PIDS 2>/dev/null
    i=0; while [ "$i" -lt 10 ]; do kill -0 "$P" 2>/dev/null || exit 0; sleep 0.5; i=$((i + 1)); done
    kill -KILL $PIDS 2>/dev/null
    ;;

  *)
    echo "uso: port.sh rodando | fechar" >&2; exit 2
    ;;
esac
