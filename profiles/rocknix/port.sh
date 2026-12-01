#!/bin/sh
# profiles/rocknix/port.sh — roda DENTRO da VM ROCKNIX (portbench agente fechar). Instalado em /opt/studio pelo
# provision. Abrir e dizer o que roda ficam com a API do EmulationStation (PORT_OPEN e PORT_RUNNING no perfil).
# uso: port.sh fechar
#
# O /emukill da API chama o batocera-es-swissknife, que o ROCKNIX não tem: responde e não fecha nada.
# O ES roda o port por "/usr/bin/runemu.sh <.sh> -Pports ..."; o runemu.sh roda o .sh como filho e, quando ele
# sai, desfaz o que preparou (governor, mapper do PortMaster) e devolve a tela ao ES. Aqui, como no atalho de sair,
# morre só o port e o que ele abriu (filhos primeiro), TERM e depois KILL; o runemu.sh termina sozinho.
case "${1:-}" in
  fechar)
    R=$(ps -o pid=,args= | awk '/\/bin\/bash \/usr\/bin\/runemu\.sh \/storage\/roms\/ports\// && !/awk/ {print $1; exit}')
    [ -n "$R" ] || exit 0
    tree() { for c in $(pgrep -P "$1"); do tree "$c"; done; echo "$1"; }
    PIDS=; for c in $(pgrep -P "$R"); do PIDS="$PIDS $(tree "$c")"; done
    [ -n "$PIDS" ] || exit 0
    kill -TERM $PIDS 2>/dev/null
    i=0; while [ "$i" -lt 10 ]; do [ -n "$(pgrep -P "$R")" ] || exit 0; sleep 0.5; i=$((i + 1)); done
    kill -KILL $PIDS 2>/dev/null
    ;;
  *)
    echo "uso: port.sh fechar" >&2; exit 2
    ;;
esac
