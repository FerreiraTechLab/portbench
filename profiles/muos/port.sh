#!/bin/sh
# profiles/muos/port.sh — roda DENTRO da VM muOS (portbench agente abrir/rodando/fechar). Instalado em
# /opt/studio/ pelo provision.
# uso: port.sh abrir <.sh do port> | rodando | fechar
#
# O muX abre um jogo assim: grava o pedido em /run/muos/content (o ROM_GO, 9 linhas) e sai; o laço do
# frontend.sh vê o arquivo e roda /opt/muos/script/mux/launch.sh, que acha o launcher pelo core.json.
# Para um port: core "external", atribuição "External - Ports", launcher "ext-external" (-> ext-general.sh, que
# roda o .sh). Aqui o pedido é o mesmo:
#   * menu ligado (portbench agente ligar / run --frontend native): grava o ROM_GO e encerra o muxfrontend, como
#     quando ele sai para abrir o jogo; o frontend.sh faz o resto e reabre o menu no fim;
#   * menu desligado (o autoteste do portbench): grava o ROM_GO e roda o launch.sh direto.
R=/run/portbench
ROM_GO=/run/muos/content

# o port rodando: o bash do .sh em <cartão>/ROMS/Ports (o shebang dos ports)
rodando() {
  # o ps do BusyBox põe o nome do processo entre chaves antes da linha de comando ({love-teste.sh} /bin/bash ...)
  ps -o args= 2>/dev/null | sed -n 's#.*/bin/bash \(/[^ ]*/ROMS/Ports/[^ ]*\.sh\).*#\1#p' | head -n 1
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
    NAME=$(basename "$ROM" .sh); DIR=$(dirname "$ROM")
    case "$DIR" in
      /mnt/mmc/*) R1=/mnt/mmc; R2=${DIR#/mnt/mmc} ;;
      /mnt/sdcard/*) R1=/mnt/sdcard; R2=${DIR#/mnt/sdcard} ;;
      *) R1=$DIR; R2= ;;
    esac
    # logo depois do boot, o menu ainda está subindo: espera por ele. Lançar direto aqui faria o menu subir por cima do
    # port e, se achasse o pedido ainda gravado (o launch.sh só o apaga pouco antes de lançar), abrir o port de novo
    if grep -w 'portbench.frontend=native' /proc/cmdline >/dev/null; then
      i=0
      while ! pgrep -f /opt/muos/frontend/muxfrontend >/dev/null; do
        [ "$i" -lt 60 ] || { echo "port.sh: o menu do muOS não subiu em 60 s" >&2; exit 4; }
        sleep 1; i=$((i + 1))
      done
      sleep 1
    fi
    # NAME, CORE, ASSIGN, (vazio), (vazio), LAUNCH, R_DIR1, R_DIR2, ROM_NAME (ver o launch.sh do muOS)
    printf '%s\n%s\n%s\n\n\n%s\n%s\n%s\n%s\n' "$NAME" external "External - Ports" ext-external \
      "$R1" "$R2" "$(basename "$ROM")" > "$ROM_GO"
    # o menu roda como /opt/muos/frontend/muxfrontend (o nome do processo muda conforme a tela: muxlaunch...)
    if pgrep -f /opt/muos/frontend/muxfrontend >/dev/null; then
      pkill -f /opt/muos/frontend/muxfrontend
      # recém-iniciado, ele pode perder o sinal e ficar na tela junto com o port
      i=0
      while pgrep -f /opt/muos/frontend/muxfrontend >/dev/null && [ "$i" -lt 15 ]; do sleep 0.2; i=$((i + 1)); done
      if pgrep -f /opt/muos/frontend/muxfrontend >/dev/null; then pkill -KILL -f /opt/muos/frontend/muxfrontend; fi
    else
      setsid sh -c '/opt/muos/script/mux/launch.sh; echo $? > /run/portbench/port-exit' \
        </dev/null >/dev/null 2>&1 &
    fi
    echo "port.sh: $ROM"
    ;;

  fechar)
    # como o atalho de sair: encerra o port e o que ele abriu (filhos primeiro), TERM e depois KILL
    P=$(ps -o pid=,args= | awk '/\/bin\/bash \/[^ ]*\/ROMS\/Ports\/[^ ]*\.sh/ && !/awk/ {print $1; exit}')
    [ -n "$P" ] || exit 0
    tree() { for c in $(pgrep -P "$1"); do tree "$c"; done; echo "$1"; }
    PIDS=$(tree "$P")
    kill -TERM $PIDS 2>/dev/null
    i=0; while [ "$i" -lt 10 ]; do kill -0 "$P" 2>/dev/null || exit 0; sleep 0.5; i=$((i + 1)); done
    kill -KILL $PIDS 2>/dev/null
    ;;

  *)
    echo "uso: port.sh abrir <.sh> | rodando | fechar" >&2; exit 2
    ;;
esac
