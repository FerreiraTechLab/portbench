#!/bin/bash
# profiles/darkos/provision.sh — o que é específico do dArkOS (carregado por lib/provision.sh)
# Idempotente, exceto profile_new_disk (só roda num disco novo). Detalhes: docs/darkos.md

# 1º boot do aparelho, feito no PC: o /boot/expandtoexfat.sh fixa /dev/mmcblk0 e na VM o disco é vda.
# Mesmo resultado: rootfs (p2) até ~11 GB do cartão, o resto vira a EASYROMS (p3) em exFAT.
profile_new_disk() {
  local NBD=$1 total st2 end2
  total=$(blockdev --getsz "$NBD")
  st2=$(partx -g -o START -n 2 "$NBD" | tr -d ' ')
  end2=$(( 11000000000 / 512 / 2048 * 2048 ))
  [ "$end2" -lt $(( total - 4194304 )) ] || { echo "ERRO: disco pequeno demais para o dArkOS; use 16G ou mais"; exit 1; }
  echo "== partições como no 1º boot do aparelho: rootfs até 11 GB, EASYROMS exFAT no resto"
  sfdisk -q --no-reread --delete "$NBD" 3
  echo "$st2,$(( end2 - st2 ))" | sfdisk -q --no-reread -N 2 "$NBD"
  echo "$end2,,7" | sfdisk -q --no-reread --append "$NBD"
  partprobe "$NBD"; sleep 1
  mkfs.exfat -q -c 16K -L EASYROMS "${NBD}p3"
}

profile_provision() {
  local MNT=$1 NEW=$2 SD="$MNT/etc/systemd/system" T
  local WANTS="$SD/multi-user.target.wants"

  # portbench agente abrir/rodando/fechar (o ES-fcamod não tem API; ver o próprio script)
  install -m 0755 "$PDIR/port.sh" "$S/"

  # 1. disco novo: termina o 1º boot (rootfs maior, roms.tar e temas na EASYROMS, fstab exFAT)
  if [ "$NEW" -eq 1 ]; then
    btrfs filesystem resize max "$MNT" >/dev/null
    T=$(mktemp -d)
    mount "${NBD}p3" "$T"
    tar --no-same-owner --no-same-permissions --warning=no-timestamp -xf "$MNT/roms.tar" -C "$T" --strip-components=1
    rm -rf "$T/themes/es-theme-nes-box"
    cp -r --no-preserve=ownership "$MNT/tempthemes/." "$T/themes/"
    rm -rf "$MNT/tempthemes"
    umount "$T"
    mount -o ro "${NBD}p1" "$T"
    cp "$T/fstab.exfat" "$MNT/etc/fstab"
    umount "$T"; rmdir "$T"
  fi
  rm -f "$WANTS/firstboot.service"

  # 2. no lugar do EmulationStation, o launch.sh do portbench (o unit original fica, só desabilitado)
  rm -f "$WANTS/emulationstation.service"
  cat > "$SD/portbench.service" <<'EOF'
[Unit]
Description=portbench: launch.sh no lugar da interface do CFW
After=local-fs.target NetworkManager.service

[Service]
Type=oneshot
RemainAfterExit=yes
TimeoutStartSec=infinity
ExecStart=/opt/studio/launch.sh

[Install]
WantedBy=multi-user.target
EOF
  ln -sfn ../portbench.service "$WANTS/portbench.service"

  # 2b. bateria virtual antes do batteryplus: ele guarda a 1ª leitura e só a corrige aos poucos.
  #     Se subir antes, lê a tensão padrão do test_power (3,3 V) e mostra ~3% por um bom tempo.
  cat > "$SD/portbench-battery.service" <<'EOF'
[Unit]
Description=portbench: bateria virtual (no lugar do PMIC)
DefaultDependencies=no
After=local-fs.target
Before=batteryplus.service

[Service]
Type=simple
ExecStart=/opt/studio/battery.sh
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
  ln -sfn ../portbench-battery.service "$WANTS/portbench-battery.service"

  # 3. shell de root no serial, sem senha (o mesmo papel do shell no inittab do muOS)
  mkdir -p "$SD/serial-getty@ttyAMA0.service.d"
  cat > "$SD/serial-getty@ttyAMA0.service.d/autologin.conf" <<'EOF'
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin root --keep-baud 115200,57600,38400,9600 - $TERM
EOF

  # 4. SSH: o OpenSSH do próprio dArkOS (a chave da bancada já está em /root/.ssh)
  ln -sfn /lib/systemd/system/ssh.service "$WANTS/ssh.service"

  # 4b. áudio: o dArkOS manda tudo para um dmix. O dmix escreve no buffer da placa sem avançar o
  #     appl_ptr, e o virtio-snd do kernel 6.x só envia ao QEMU o que o appl_ptr já cobriu: nada toca.
  #     Na VM a saída padrão vai direto para a placa (sem mistura de dois programas ao mesmo tempo).
  #     Originais em /opt/studio/orig. Ver docs/fidelidade.md.
  local A F
  mkdir -p "$MNT/opt/studio/orig"
  # Na imagem, /etc/asound.conf é um link para /home/ark/.asoundrc: links são pulados (escrever
  # neles mudaria o destino) e o backup é cópia do arquivo, nunca do link.
  for A in home/ark/.asoundrc etc/asound.conf; do
    F="$MNT/$A"
    [ -f "$F" ] && [ ! -L "$F" ] || continue
    T="$MNT/opt/studio/orig/$(echo "$A" | tr / _)"
    grep -q portbench "$F" || cp "$F" "$T"
    cat > "$F" <<'EOF'
# portbench: saída direta na placa virtual (o dmix não toca no virtio-snd). Original em /opt/studio/orig.
pcm.!default {
	type plug
	slave.pcm "hw:0,0"
}
pcm.dmixer {
	type plug
	slave.pcm "hw:0,0"
}
ctl.!default {
	type hw
	card 0
}
EOF
  done
  chown 1000:1000 "$MNT/home/ark/.asoundrc" 2>/dev/null || true

  # 5. aviso: scripts que citam mmcblk direto (no dArkOS só os de trocar a SD das ROMs)
  echo "== referências fixas a mmcblk (conhecidas: 'Switch to SD2/Main SD for Roms.sh'):"
  grep -rl 'mmcblk' "$MNT/usr/local/bin" "$MNT/opt/system" 2>/dev/null | sed "s|^$MNT||" || true
}

# GPU: o dArkOS já traz o Mesa 25.0.7 do Debian (com virtio_gpu); só os links de entrada
# (libEGL, libGLESv2, libGLESv1_CM, libgbm) e o arquivo do blob que o SDL abre apontam para o libMali.
# Entram as quatro bibliotecas do overlay (mesmo pacote do Debian); o SDL do dArkOS fica.
profile_overlay() {
  local MNT=$1 OVL=$2 L O f n
  L="$MNT/usr/lib/aarch64-linux-gnu"; O="$MNT/usr/lib/portbench-orig"
  cp -a --no-preserve=ownership "$OVL/opt/." "$MNT/opt/"     # studio-pad e testes
  mkdir -p "$O"
  for f in "$L"/*; do
    [ -L "$f" ] && [ "$(readlink "$f")" = libMali.so ] || continue
    n=$(basename "$f")
    case "$n" in libmali.so*|libMaliOpenCL.so|libwayland-egl.so*) continue ;; esac
    [ -e "$O/$n" ] || [ -L "$O/$n" ] || cp -P "$f" "$O/$n"    # guarda o link original uma vez
  done
  for n in libEGL.so.1 libGLESv2.so.2 libGLESv1_CM.so.1 libgbm.so.1; do
    rm -f "$L/$n"; install -m 0644 "$OVL/usr/lib/aarch64-linux-gnu/$n" "$L/$n"
  done
  for n in libEGL.so libEGL.so.1.1.0; do ln -sfn libEGL.so.1 "$L/$n"; done
  for n in libGLESv2.so libGLESv2.so.2.0.0 libGLESv2.so.2.1.0 libGLESv3.so libGLESv3.so.3; do ln -sfn libGLESv2.so.2 "$L/$n"; done
  for n in libGLESv1_CM.so libGLESv1_CM.so.1.1.0 libGLES_CM.so libGLES_CM.so.1; do ln -sfn libGLESv1_CM.so.1 "$L/$n"; done
  for n in libgbm.so libgbm.so.1.0.0; do ln -sfn libgbm.so.1 "$L/$n"; done
  # O SDL do dArkOS abre o gbm pelo nome do arquivo do blob (dlopen "libmali-bifrost-g31-rxp0-gbm.so").
  # Com o gbm do Mali e o EGL do Mesa juntos, o eglInitialize falha e nenhuma janela abre.
  n=libmali-bifrost-g31-rxp0-gbm.so
  if [ -f "$L/$n" ] && [ ! -L "$L/$n" ]; then mv "$L/$n" "$O/$n"; fi
  ln -sfn libgbm.so.1 "$L/$n"
  # bibliotecas que o dArkOS não tem (ex.: gstreamer do kmscube); nenhuma do sistema é sobrescrita
  for f in "$OVL/usr/lib/aarch64-linux-gnu"/*.so*; do
    n=$(basename "$f")
    case "$n" in libSDL2*) continue ;; esac
    [ -e "$L/$n" ] || [ -L "$L/$n" ] || cp -a --no-preserve=ownership "$f" "$L/$n"
  done
  # Mesa com GLES 1 (overlay/mesa.sh): o Mesa do Debian vem sem GLES 1, e o EmulationStation do dArkOS
  # só desenha em GLES 1. O glvnd passa a usar /opt/portbench-mesa; o Mesa do Debian fica instalado.
  local PM=/opt/portbench-mesa J="$MNT/usr/share/glvnd/egl_vendor.d/50_mesa.json"
  if [ -d "$OVL$PM" ]; then
    rm -rf "${MNT:?}$PM"; cp -a --no-preserve=ownership "$OVL$PM" "$MNT$PM"
    [ -e "$O/50_mesa.json" ] || cp "$J" "$O/50_mesa.json"
    printf '{"file_format_version":"1.0.0","ICD":{"library_path":"%s/lib/libEGL_mesa.so.0"}}\n' "$PM" > "$J"
    for n in libgbm.so.1 libmali-bifrost-g31-rxp0-gbm.so; do ln -sfn "$PM/lib/libgbm.so.1" "$L/$n"; done
    echo "   GL: Mesa com GLES 1 em $PM (glvnd e gbm apontam para ele)"
  else
    echo "   AVISO: sem $PM no overlay (rode: overlay/mesa.sh build); o EmulationStation não vai abrir"
  fi
  # o ES liga só ao libEGL.so e espera as funções de GLES 1 nele (no aparelho, o libMali.so junta tudo)
  mkdir -p "$MNT/etc/systemd/system/emulationstation.service.d"
  cat > "$MNT/etc/systemd/system/emulationstation.service.d/portbench.conf" <<'EOF'
# portbench: no aparelho o libMali.so junta EGL e GLES; o ES liga só ao libEGL.so e usa GLES 1.
# Com o Mesa (glvnd), as funções de GLES 1 ficam no libGLESv1_CM.
[Service]
Environment=LD_PRELOAD=libGLESv1_CM.so.1
EOF
  echo "   GL: Mesa (virgl) no lugar do libMali; originais em /usr/lib/portbench-orig"
}
