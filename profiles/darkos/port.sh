#!/bin/bash
# profiles/darkos/port.sh — roda DENTRO da VM dArkOS (portbench agente abrir/rodando/fechar). Instalado em
# /opt/studio/ pelo provision.
# uso: port.sh abrir <.sh do port> | rodando | fechar
#
# O EmulationStation do dArkOS (ES-fcamod) não tem API: ele abre um port com o comando do es_systems.cfg,
#   sudo perfmax %GOVERNOR% %ROM%; nice -n -19 %ROM%; sudo perfnorm
# como usuário ark, larga a tela (KMSDRM) e espera. Com o ES ligado, outro programa não pega a tela; então:
#   * ES ligado (portbench run --frontend native): para o ES, roda o mesmo comando e liga o ES de novo no fim;
#   * ES desligado (o padrão do portbench): só roda o comando.
# O código de saída do port fica em /run/portbench/port-exit.
set -uo pipefail
R=/run/portbench
PORTS=/roms/ports

# Quem abriu o port fica vivo até ele sair, mesmo que o .sh dê exec no jogo: é o "sh -c" do ES
# ("sudo perfmax ...; nice -n -19 <ROM>; sudo perfnorm") ou o "bash -c" do abrir abaixo (mesmo comando, com o
# .sh no último argumento). Os dois começam com "sudo perfmax" (o do ES vem como "sh -c -- sudo perfmax ...").
lancador() {
  ps -eo pid=,args= | awk '$2 ~ /(^|\/)(ba)?sh$/ && $3 == "-c" { i = ($4 == "--") ? 5 : 4
    if ($i == "sudo" && $(i + 1) == "perfmax") { print $1; exit } }'
}

# o .sh que o lançador abriu (lido do /proc: o nome pode ter espaços)
rodando() {
  local L; L=$(lancador); [ -n "$L" ] || return 0
  local -a A; mapfile -d '' -t A < "/proc/$L/cmdline" 2>/dev/null || return 0
  if [ "${#A[@]}" -ge 5 ] && [ "${A[3]}" = port ]; then
    echo "${A[4]}"                                     # aberto pelo agente
  else                                                 # aberto pelo ES: o caminho vem escapado (\ ou aspas)
    local C=${A[2]:-}; [ "$C" = -- ] && C=${A[3]:-}
    sed -n 's/.*nice -n -19 \(.*\); *sudo perfnorm.*/\1/p' <<<"$C" | sed 's/\\\(.\)/\1/g; s/^"\(.*\)"$/\1/'
  fi
}

case "${1:-}" in
  rodando)
    rodando
    ;;

  abrir)
    ROM=${2:?informe o .sh do port}
    [ -f "$ROM" ] || { echo "port.sh: não existe: $ROM" >&2; exit 2; }
    [ -z "$(rodando)" ] || { echo "port.sh: já há um port rodando: $(rodando)" >&2; exit 3; }
    mkdir -p "$R"; rm -f "$R/port-exit"; echo "$ROM" > "$R/port-rom"
    ES=0; systemctl is-active --quiet emulationstation && ES=1
    echo "$ES" > "$R/port-es"
    # em segundo plano, fora da sessão SSH; governor: o "performance" do perfmax
    systemd-run --unit="portbench-port-$$" --collect --quiet -- /bin/bash -c '
      R=/run/portbench; ROM=$(cat "$R/port-rom"); ES=$(cat "$R/port-es")
      [ "$ES" = 1 ] && systemctl stop emulationstation
      runuser -u ark -- env HOME=/home/ark XDG_RUNTIME_DIR=/run/user/1000 SDL_VIDEO_EGL_DRIVER=libEGL.so \
        bash -c "sudo perfmax performance \"\$1\"; nice -n -19 \"\$1\"; c=\$?; sudo perfnorm; exit \$c" port "$ROM" \
        </dev/tty1 >/dev/tty1 2>&1
      echo $? > "$R/port-exit"
      [ "$ES" = 1 ] && systemctl start emulationstation'
    echo "port.sh: $ROM"
    ;;

  fechar)
    # como o atalho de sair: encerra o port e o que ele abriu (filhos primeiro), TERM e depois KILL. O lançador
    # fica: ele roda o perfnorm e, se o agente parou o ES, liga o ES de novo.
    L=$(lancador); [ -n "$L" ] || exit 0
    # aberto pelo ES: o código em port-exit é de um abrir antigo do agente e não vale para este
    tr '\0' '\n' < "/proc/$L/cmdline" | sed -n 4p | grep -x port >/dev/null || rm -f "$R/port-exit"
    tree() { local c; for c in $(pgrep -P "$1"); do tree "$c"; done; echo "$1"; }
    PIDS=; for c in $(pgrep -P "$L"); do PIDS="$PIDS $(tree "$c")"; done
    [ -n "$PIDS" ] || exit 0
    vivo() { local p; for p in $PIDS; do kill -0 "$p" 2>/dev/null && return 0; done; return 1; }
    kill -TERM $PIDS 2>/dev/null
    for _ in 1 2 3 4 5 6 7 8 9 10; do vivo || exit 0; sleep 0.5; done
    kill -KILL $PIDS 2>/dev/null
    ;;

  *)
    echo "uso: port.sh abrir <.sh> | rodando | fechar" >&2; exit 2
    ;;
esac
