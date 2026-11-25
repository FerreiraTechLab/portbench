#!/bin/sh
# profiles/muos/autoinstall.sh — roda no boot (inittab), só age quando factory_reset=1
# O reset de fábrica do muOS para no mux/install.sh esperando a tela de instalação.
# Sem frontend na VM, encerrá-lo tem o mesmo efeito de confirmar "Instalar".
[ "$(cat /opt/muos/config/boot/factory_reset 2>/dev/null)" = 1 ] || exit 0
i=0
while [ "$i" -lt 1800 ]; do
  P=$(pgrep -f /opt/muos/script/mux/install.sh | head -n 1)
  if [ -n "$P" ]; then
    sleep 5
    echo install > /run/muos/action 2>/dev/null
    sleep 5
    kill "$P" 2>/dev/null && echo "[studio] instalador encerrado (= confirmar Instalar); reset segue" >/dev/ttyAMA0
    exit 0
  fi
  sleep 0.5; i=$((i + 1))
done
echo "[studio] autoinstall: install.sh não apareceu em 15 min" >/dev/ttyAMA0
