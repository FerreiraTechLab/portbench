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

# o port rodando: o bash do .sh em /roms/ports (o shebang dos ports), seja aberto pelo ES ou por aqui
rodando() {
  ps -eo args= | sed -n "s#^\(/usr\)\{0,1\}/bin/bash \($PORTS/[^ ]*\.sh\).*#\2#p" | head -n 1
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
    # como o atalho de sair: encerra o port e o que ele abriu (filhos primeiro), TERM e depois KILL
    P=$(ps -eo pid=,args= | awk -v d="$PORTS/" '$2 ~ /\/bash$/ && index($3, d) == 1 && $3 ~ /\.sh$/ {print $1; exit}')
    [ -n "$P" ] || exit 0
    tree() { local c; for c in $(pgrep -P "$1"); do tree "$c"; done; echo "$1"; }
    PIDS=$(tree "$P")
    kill -TERM $PIDS 2>/dev/null
    for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$P" 2>/dev/null || exit 0; sleep 0.5; done
    kill -KILL $PIDS 2>/dev/null
    ;;

  *)
    echo "uso: port.sh abrir <.sh> | rodando | fechar" >&2; exit 2
    ;;
esac
