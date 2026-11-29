#!/bin/sh
# guest/launch.sh — roda dentro da VM no ponto em que o CFW abriria a interface dele.
# Comum a todos os perfis; o que muda por CFW vem de <pasta do portbench>/profile.env.
# A pasta é a deste script: /opt/studio na maioria dos CFWs; no AmberELEC, que não tem /opt,
# /storage/.portbench/studio.
exec >/dev/ttyAMA0 2>&1
S=$(cd "$(dirname "$0")" && pwd)
export PORTBENCH_STUDIO="$S"
. "$S/profile.env"
say() { echo "[studio] $*"; }

say "===== $PROFILE_NAME: chegou ao ponto da interface ====="
pgrep -f "$S/battery.sh" >/dev/null || "$S/battery.sh" &
say "montagens:"; grep -E 'vd[a-z]|/mnt/' /proc/mounts

# ---- rede ----
# Em segundo plano e repetido: o script de rede do CFW roda em paralelo e pode limpar o eth0 depois do DHCP.
has_ip() { ip -4 addr show eth0 2>/dev/null | grep -q 'inet '; }
# O SSH entra na mesma vigia: ao suspender e voltar, o CFW reinicia a rede e derruba o servidor.
ssh_up() { { netstat -tln 2>/dev/null || ss -tln 2>/dev/null; } | grep -q ':22 '; }
(
  n=0
  while :; do
    if ! has_ip && command -v udhcpc >/dev/null; then   # sem udhcpc (ex.: Debian), o DHCP é do próprio CFW
      ip link set eth0 up 2>/dev/null
      udhcpc -i eth0 -s "$S/udhcpc.script" -n -q -t 5 -T 2 >/dev/null 2>&1
    fi
    if [ -n "${SSH_START:-}" ] && [ $((n % 6)) -eq 0 ] && has_ip && ! ssh_up; then
      $SSH_START >/dev/null 2>&1   # a cada 30 s no máximo: o servidor leva alguns segundos para abrir a porta
    fi
    n=$((n + 1))
    sleep 5
  done
) &
i=0; while [ "$i" -lt 15 ] && ! has_ip; do sleep 1; i=$((i + 1)); done
say "rede: $(ip -4 addr show eth0 2>/dev/null | awk '/inet /{print $2}') | dns: $(awk '/nameserver/{print $2}' /etc/resolv.conf 2>/dev/null | tr '\n' ' ')"

# ---- gamepad com a identidade do controle do aparelho ----
LINE=""
for f in $GCDB_PATHS; do
  LINE=$(grep -m 1 "$PAD_NAME" "$f" 2>/dev/null) && { say "gamepad: mapeamento '$PAD_NAME' de $f"; break; }
done
if [ -n "$LINE" ] && [ -x "$S/bin/studio-pad" ]; then
  "$S/bin/studio-pad" "$LINE" "$S/keymap.conf" &
  sleep 2
  # alguns CFWs/PortMaster reconhecem o aparelho pelo caminho físico do controle (ex.: odroidgo3-joypad)
  if [ -n "${PAD_BYPATH:-}" ]; then
    EV=$(grep -A5 "Name=\"$PAD_NAME\"" /proc/bus/input/devices | grep -o 'event[0-9]*' | head -n 1)
    if [ -n "$EV" ]; then
      mkdir -p /dev/input/by-path
      ln -sfn "../$EV" "/dev/input/by-path/$PAD_BYPATH"
      say "gamepad: /dev/input/by-path/$PAD_BYPATH -> $EV"
    fi
  fi
else
  say "gamepad: sem linha '$PAD_NAME' no gamecontrollerdb ou sem studio-pad (portbench overlay)"
fi

# ---- botão de energia virtual (gpio-keys do QEMU) no nó em que o CFW o procura ----
# Ex.: no muOS dos rg*, o muhotkey lê a energia de /dev/input/event0, que na VM é o teclado.
# O teclado já está aberto pelo studio-pad, então o nó dele pode mudar de nome.
if [ -n "${POWER_EVENT_NODE:-}" ]; then
  PB=$(grep -A5 'Name="gpio-keys"' /proc/bus/input/devices | grep -o 'event[0-9]*' | head -n 1)
  if [ -n "$PB" ] && [ "$(readlink -f "$POWER_EVENT_NODE")" != "/dev/input/$PB" ]; then
    [ -c "$POWER_EVENT_NODE" ] && mv "$POWER_EVENT_NODE" "/dev/input/kbd-portbench"
    ln -sfn "$PB" "$POWER_EVENT_NODE"
    [ -n "${POWER_RESTART:-}" ] && sh -c "$POWER_RESTART" >/dev/null 2>&1
    say "energia: botão virtual ($PB) em $POWER_EVENT_NODE"
  fi
fi
say "input:"; grep '^N:' /proc/bus/input/devices

# ---- interface do próprio CFW (portbench run --frontend native) ----
if grep -qw 'portbench.frontend=native' /proc/cmdline && [ -n "${FRONTEND_START:-}" ]; then
  say "interface nativa: $FRONTEND_START"
  sh -c "$FRONTEND_START"
  say "================================================"
  exit 0
fi

# ---- gráfico ----
say "dri: $(ls /dev/dri 2>&1 | tr '\n' ' ')"
if [ "${PORTBENCH_SELFTEST:-1}" = 1 ] && cd "$S/bin" 2>/dev/null; then
  if [ -x ./kmscube ]; then
    say "kmscube (Mesa+KMS sem SDL), 8 s..."
    timeout 8 ./kmscube >/dev/null 2>/tmp/kmscube.err
    say "kmscube saiu com $? (0 com 'user interrupted', 124 ou 143 = rodou até o tempo acabar)"
    tail -n 5 /tmp/kmscube.err
  fi
  if [ -x ./testgles2 ]; then
    say "testgles2 (SDL kmsdrm + GLES), 8 s..."
    SDL_VIDEODRIVER=kmsdrm timeout 8 ./testgles2 --info all 2>&1 | grep -v '^ *$' | tail -n 12
  fi
  if [ -x ./testgamecontroller ]; then
    say "testgamecontroller, 15 s: clique na janela do QEMU e aperte as teclas do keymap"
    SDL_GAMECONTROLLERCONFIG="$LINE" SDL_VIDEODRIVER=kmsdrm timeout 15 ./testgamecontroller 2>&1 | tail -n 25
  fi
fi
say "================================================"

# ---- gancho para os seus testes (ex.: abrir um port) ----
if [ -n "$AUTORUN" ] && [ -x "$AUTORUN" ]; then
  if [ -n "${AUTORUN_USER:-}" ]; then
    # como o frontend do CFW abriria o port (ex.: dArkOS: usuário ark, não root)
    U=$(id -u "$AUTORUN_USER"); mkdir -p "/run/user/$U"; chown "$AUTORUN_USER" "/run/user/$U"
    say "rodando $AUTORUN como $AUTORUN_USER"
    runuser -u "$AUTORUN_USER" -- env HOME="$(getent passwd "$AUTORUN_USER" | cut -d: -f6)" \
      XDG_RUNTIME_DIR="/run/user/$U" ${AUTORUN_ENV:-} "$AUTORUN"
  else
    say "rodando $AUTORUN"
    "$AUTORUN"
  fi
fi

# ---- fim: sem isto a janela fica só com o console do kernel e parece travada ----
MSG="portbench: fim do boot. Nada para abrir: crie $AUTORUN (executável) ou use o shell no terminal."
[ -n "$AUTORUN" ] && [ -x "$AUTORUN" ] && MSG="portbench: $AUTORUN terminou. O shell está no terminal."
say "$MSG"
printf '\n%s\n' "$MSG" > /dev/tty0 2>/dev/null
