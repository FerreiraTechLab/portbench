#!/bin/bash
# profiles/archr/abrir-port.sh — roda DENTRO da VM Arch R (portbench agente abrir). Instalado em
# /storage/.portbench/studio/ pelo provision.
# uso: abrir-port.sh <caminho do .sh do port>
#
# Abre um port como o archr-launcher-session faz no aparelho, sem navegar pelo menu:
#   * o launcher não aceita jogo pela linha de comando e ignora sinais; ele só passa a tela adiante quando o usuário
#     escolhe um jogo, e a sessão então roda o comando dele num escopo do systemd e reabre o launcher depois.
#   * aqui: a sessão para (o launcher sai), o mesmo comando roda num escopo com o ambiente da sessão, e a sessão
#     volta quando o jogo termina (o launcher reabre do zero, como depois de qualquer jogo).
# O comando é o que o launcher monta para um port: ARCHR_ROM/BASENAME/SYSTEM exportados e
#   /usr/bin/runemu.sh "$ARCHR_ROM" -Pports --core=portmaster --emulator=portmaster --controllers=
# Resultado: /run/portbench/port-exit (código de saída do runemu) e /run/portbench/port-rom (o port aberto).
set -euo pipefail
ROM=${1:?informe o .sh do port}
[ -f "$ROM" ] || { echo "abrir-port: não existe: $ROM" >&2; exit 2; }
[ -r /run/archr/current-game ] && [ -s /run/archr/current-game ] && {
  echo "abrir-port: já há um jogo rodando: $(head -n 1 /run/archr/current-game)" >&2; exit 3; }
L=$(pidof archr-launcher || true)
[ -n "$L" ] || { echo "abrir-port: o archr-launcher não está rodando (o boot terminou?)" >&2; exit 4; }

R=/run/portbench
mkdir -p "$R"
rm -f "$R/port-exit"
echo "$ROM" > "$R/port-rom"
cp "/proc/$L/environ" "$R/launcher.env"   # o ambiente da sessão (sway, SDL, XDG_RUNTIME_DIR...)

# em segundo plano, fora da sessão SSH: a sessão do launcher para, o jogo roda e a sessão volta
systemd-run --unit="portbench-port-$$" --collect --quiet -- /bin/bash -c '
  R=/run/portbench; ROM=$(cat "$R/port-rom")
  systemctl stop archr-launcher-session
  while IFS= read -r -d "" kv; do export "$kv"; done < "$R/launcher.env"
  export ARCHR_ROM="$ROM" ARCHR_BASENAME="$(basename "$ROM")" ARCHR_SYSTEM=ports
  systemd-run --scope --unit="archr-game-portbench-$$" --collect -p TimeoutStopSec=1 -- \
    /usr/bin/runemu.sh "$ARCHR_ROM" -Pports --core=portmaster --emulator=portmaster --controllers=
  echo $? > "$R/port-exit"
  systemctl start archr-launcher-session'
echo "abrir-port: $ROM"
