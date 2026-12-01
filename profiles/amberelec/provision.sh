#!/bin/bash
# profiles/amberelec/provision.sh — o que é específico do AmberELEC (carregado por lib/provision.sh)
# O squashfs do sistema nunca é tocado: tudo vai para a STORAGE (montada em $MNT). Detalhes: docs/amberelec.md

# Disco novo: a STORAGE da imagem tem 32 MiB e o próprio AmberELEC a expande no 1º boot (fs-resize). Aqui ela já
# cresce no PC, para caber o Mesa do portbench antes do 1º boot (e sem o reboot extra do fs-resize).
profile_new_disk() {
  local NBD=$1 T
  echo "== STORAGE até o fim do disco (o AmberELEC faria isso no 1º boot)"
  echo ",+" | sfdisk -q --no-reread -N 2 "$NBD"
  partprobe "$NBD"; sleep 1
  e2fsck -fy "${NBD}p2" >/dev/null || true
  resize2fs -p "${NBD}p2" >/dev/null
  T=$(mktemp -d); mount "${NBD}p2" "$T"; rm -f "$T/.please_resize_me"; umount "$T"; rmdir "$T"
}

profile_provision() {
  local MNT=$1 NEW=$2 T CS

  # 1. initramfs do próprio AmberELEC: embutido (gzip) no KERNEL da partição de boot. O QEMU o recebe com
  #    -initrd e o nosso kernel roda o init dele.
  T=$(mktemp -d); mount -o ro "${NBD}p1" "$T"
  python3 -I "$ROOT/lib/initramfs.py" "$T/KERNEL" "$VDIR/amberelec-initramfs.cpio"
  umount "$T"; rmdir "$T"
  [ -n "${SUDO_USER:-}" ] && { chown "$SUDO_USER:" "$VDIR/amberelec-initramfs.cpio" 2>/dev/null || true; }   # exFAT/NTFS: chown falha

  # portbench agente rodando/fechar (o ES do AmberELEC abre pela API, mas não diz o que roda nem fecha ports)
  install -m 0755 "$PDIR/port.sh" "$S/"

  # 2. gancho no boot: o autostart.sh do AmberELEC roda "/storage/.config/custom_start.sh before" antes de abrir
  #    o EmulationStation. Ali entra o start.sh do portbench: Mesa por cima do /usr/lib e o launch.sh.
  mkdir -p "$MNT/.portbench/usr/lib" "$MNT/.config"
  cat > "$MNT/.portbench/start.sh" <<'EOF'
#!/bin/sh
# portbench: Mesa (virgl) por cima do /usr/lib do squashfs do AmberELEC, depois o launch.sh.
# Chamado pelo /storage/.config/custom_start.sh before (antes do EmulationStation).
P=/storage/.portbench
grep -q ' /usr/lib overlay ' /proc/mounts || mount -t overlay portbench-lib -o "lowerdir=$P/usr/lib:/usr/lib" /usr/lib
# Ambiente do EmulationStation (e dos ports que ele abre): o SDL 2.26 descarta a tela se não conseguir virar o dono
# do DRM. O PortMaster inicia o vídeo enquanto a abertura dele (Love) ainda segura a tela e, na VM (CPU emulada,
# mais lenta), sempre caía no "offscreen" (tela preta). Com 0, o SDL aceita a tela e a usa quando ela fica livre.
E=/storage/.config/emulationstation/scripts/es_env.sh
if [ -f "$E" ] && ! grep -q '^SDL_KMSDRM_REQUIRE_DRM_MASTER=' "$E"; then
  echo 'SDL_KMSDRM_REQUIRE_DRM_MASTER=0' >> "$E"
fi
"$P/studio/launch.sh" >/dev/null 2>&1 &
EOF
  chmod 0755 "$MNT/.portbench/start.sh"

  # O custom_start.sh original (/usr/config) só tem exemplos comentados. Num disco novo o portbench cria o seu, e o
  # userconfig-setup do 1º boot copia o resto do /usr/config sem sobrescrevê-lo (rsync --ignore-existing).
  # Num disco já usado, só acrescenta a linha no "before".
  CS="$MNT/.config/custom_start.sh"
  if [ ! -f "$CS" ]; then
    cat > "$CS" <<'EOF'
#!/bin/sh
# custom_start.sh do AmberELEC: o autostart.sh o chama com "before" (antes do frontend) e "after" (depois).
# Ponha aqui o que quiser rodar no boot. O portbench usa o "before" (linha marcada com # portbench).
. /etc/profile

case "${1}" in
"before")
/storage/.portbench/start.sh   # portbench
;;
"after")
;;
esac
EOF
  elif ! grep -q '/storage/.portbench/start.sh' "$CS"; then
    sed -i '/^"before")/a /storage/.portbench/start.sh   # portbench' "$CS"
    grep -q '/storage/.portbench/start.sh' "$CS" || { echo "ERRO: não consegui pôr o portbench no custom_start.sh"; exit 1; }
  fi
  chmod 0755 "$CS"

  # 3. áudio: o AmberELEC manda tudo para um dmix (/storage/.config/asound.conf). O dmix escreve no buffer da placa
  #    por mmap sem avançar o appl_ptr, e o virtio-snd do kernel 6.x só envia ao QEMU o que o appl_ptr já cobriu:
  #    nada toca (hw_ptr fica em 0). Pior: ao abrir um jogo, o EmulationStation fecha o áudio e espera a thread do
  #    SDL, presa num poll que nunca volta: tela preta, ES travado. Na VM, a saída padrão vai direto para a placa
  #    (como no perfil dArkOS). Num disco novo, este arquivo vem antes do 1º boot e o userconfig-setup não o
  #    sobrescreve (rsync --ignore-existing). Original guardado em /storage/.portbench/orig.
  local A="$MNT/.config/asound.conf"
  if [ -f "$A" ] && ! grep -q portbench "$A"; then
    mkdir -p "$MNT/.portbench/orig"; cp "$A" "$MNT/.portbench/orig/asound.conf"
  fi
  cat > "$A" <<'EOF'
# portbench: saída direta na placa virtual (o dmix não toca no virtio-snd). Original em /storage/.portbench/orig.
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
}

# GPU: o AmberELEC só traz o blob Mali. O Mesa do portbench (23.3.6, virgl + GLES 1/2, sem glvnd, compilado no
# Debian 12: overlay/mesa.sh) fica em /storage/.portbench/usr/lib e cobre o /usr/lib pelo overlay do boot.
profile_overlay() {
  local MNT=$1 OVL=$2
  mkdir -p "$MNT${STUDIO_HOST}/bin"
  # só o studio-pad (estático): o kmscube/testgles2 do overlay comum precisam da glibc 2.38 do Debian 13
  install -m 0755 "$OVL/opt/studio/bin/studio-pad" "$MNT${STUDIO_HOST}/bin/"
  if [ -d "$OVL/amber-mesa/lib" ]; then
    rm -rf "$MNT/.portbench/usr/lib"; mkdir -p "$MNT/.portbench/usr"
    cp -a --no-preserve=ownership "$OVL/amber-mesa/lib" "$MNT/.portbench/usr/lib"
    rm -rf "$MNT/.portbench/usr/lib/pkgconfig"
    echo "   GL: Mesa 23.3.6 (virgl) em /storage/.portbench/usr/lib"
  else
    echo "   AVISO: falta o Mesa do AmberELEC: rode portbench overlay amberelec e depois portbench provision $VM"
  fi
}
