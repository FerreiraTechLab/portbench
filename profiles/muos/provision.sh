#!/bin/bash
# profiles/muos/provision.sh — o que é específico do muOS (carregado por lib/provision.sh)
# Tudo aqui é idempotente: pode rodar de novo sobre um disco já provisionado.
# Detalhes de por que cada passo existe: docs/muos.md

profile_provision() {
  local MNT=$1 C S99 IT L

  # portbench agente abrir/rodando/fechar (o pedido vai como o muX grava; ver o próprio script)
  install -m 0755 "$PDIR/port.sh" "$S/"
  C="$MNT/opt/muos/device/config"

  # 1. armazenamento: o muOS monta por storage/*/{dev,sep,num}. mmcblk0pN -> vdaN.
  #    'sep' copiado de usb/sep (já vazio) para manter o formato exato do arquivo.
  for s in root rom boot; do
    sed -i 's/mmcblk0/vda/' "$C/storage/$s/dev"
    cp "$C/storage/usb/sep" "$C/storage/$s/sep"
  done
  sed -i 's/mmcblk1/vdb/' "$C/storage/sdcard/dev"    # 2ª SD = 2º disco do QEMU, se houver
  cp "$C/storage/usb/sep" "$C/storage/sdcard/sep"

  # 2. rede: o muOS sobe Wi-Fi (wlan0); na VM é eth0 (o DHCP fica no launch.sh)
  sed -i 's/wlan0/eth0/' "$C/network/iface" "$C/network/state"

  # 3. no lugar da interface (muX), o launch.sh do portbench. Só esta linha muda no S99muos.sh.
  S99="$MNT/opt/muos/script/init/S99muos.sh"
  if ! grep -q '/opt/studio/launch.sh' "$S99"; then
    grep -q '^[[:space:]]*FRONTEND start$' "$S99" || { echo "ERRO: 'FRONTEND start' não encontrado em S99muos.sh"; exit 1; }
    sed -i 's|^\([[:space:]]*\)FRONTEND start$|\1/opt/studio/launch.sh \&|' "$S99"
  fi

  # 3b. SSH: liga o Dropbear do próprio muOS (o S02network.sh só o inicia depois do Wi-Fi)
  printf 1 > "$MNT/opt/muos/config/web/sshd"
  printf 22 > "$MNT/opt/muos/config/web/sshd_port"

  # 3c. bateria: o mubattery lê os caminhos do perfil do aparelho (axp2202); na VM, os do test_power
  printf '%s' /sys/class/power_supply/test_battery/capacity > "$C/battery/capacity"
  printf '%s' /sys/class/power_supply/test_battery/voltage_now > "$C/battery/voltage"
  printf '%s' /sys/class/power_supply/test_battery/health > "$C/battery/health"
  printf '%s' /sys/class/power_supply/test_usb/online > "$C/battery/charger"

  # 4. reset de fábrica sem tela de instalação
  install -m 0755 "$PDIR/autoinstall.sh" "$MNT/opt/studio/"

  # 5. inittab: shell no serial e autoinstall ANTES do sysinit do muOS
  #    (o BusyBox init só abre linhas 'respawn' depois que todos os 'sysinit' terminam)
  IT="$MNT/etc/inittab"
  for L in '::sysinit:setsid sh </dev/ttyAMA0 >/dev/ttyAMA0 2>&1 &' '::sysinit:/opt/studio/autoinstall.sh &'; do
    grep -qF "$L" "$IT" || sed -i "\|^::sysinit:/opt/muos/script/init/sysinit|i $L" "$IT"
    grep -qF "$L" "$IT" || { echo "ERRO: não consegui inserir no inittab: $L"; exit 1; }
  done

  # 6. aviso: scripts que citam mmcblk direto ignoram o override do passo 1
  echo "== referências fixas a mmcblk nos scripts do muOS (conhecidas e inofensivas: checkmsd.sh, tegridy.sh):"
  local REFS
  REFS=$(grep -rn 'mmcblk' "$MNT/opt/muos/script" 2>/dev/null | grep -v '^[^:]*:[0-9]*:[[:space:]]*#' | head -n 20 || true)
  echo "${REFS:-(nenhuma)}"
}
