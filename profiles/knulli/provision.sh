#!/bin/bash
# profiles/knulli/provision.sh — o que é específico do KNULLI (carregado por lib/provision.sh)
# O squashfs do sistema (boot/knulli, na FAT) nunca é tocado: tudo vai para a SHARE (montada em $MNT, que na VM
# é /userdata). Detalhes: docs/knulli.md

# Disco novo: a SHARE da imagem tem 512 MiB e o próprio KNULLI a expande no 1º boot (S02resize, com
# autoresize=true no knulli-boot.conf). Aqui ela já cresce no PC, para caber o Mesa do portbench antes do
# 1º boot, e o autoresize é desligado (não sobra espaço para ele crescer, e assim ele não mexe na tabela).
profile_new_disk() {
  local NBD=$1 T
  echo "== SHARE até o fim do disco (o KNULLI faria isso no 1º boot)"
  echo ",+" | sfdisk -q --no-reread -N 4 "$NBD"
  partprobe "$NBD"; sleep 1
  e2fsck -fy "${NBD}p4" >/dev/null || true
  resize2fs -p "${NBD}p4" >/dev/null
  T=$(mktemp -d); mount -t vfat "${NBD}p3" "$T"
  sed -i 's/^autoresize=true/autoresize=false/' "$T/knulli-boot.conf"
  rm -f "$T/boot/autoresize"
  umount "$T"; rmdir "$T"
}

profile_provision() {
  local MNT=$1 NEW=$2 T R

  # 1. initramfs: o busybox (e as bibliotecas dele) do ramdisk do próprio KNULLI, que vem numa Android bootimg na
  #    p1, com o /init trocado pelo do portbench (lib/knulli-init.sh). O do aparelho não serve na VM: carrega o
  #    squashfs.ko do kernel 4.9, abre um shell no console antes de montar e espera /dev/mmcblk0p3.
  T=$(mktemp -d); R="$T/rd"; mkdir "$R"
  python3 -I "$ROOT/lib/bootimg.py" "${NBD}p1" "$T/ramdisk.cpio"
  ( cd "$R" && cpio -idm --quiet --no-absolute-filenames < "$T/ramdisk.cpio" )
  [ -x "$R/bin/busybox" ] || { echo "ERRO: o ramdisk do KNULLI não tem o busybox"; exit 1; }
  rm -f "$R/init"; install -m 0755 "$ROOT/lib/knulli-init.sh" "$R/init"
  ( cd "$R" && find . | LC_ALL=C sort | cpio -o -H newc --quiet -R 0:0 ) > "$VDIR/knulli-initramfs.cpio"
  rm -rf "$T"
  [ -n "${SUDO_USER:-}" ] && { chown "$SUDO_USER:" "$VDIR/knulli-initramfs.cpio" 2>/dev/null || true; }   # exFAT/NTFS: chown falha
  echo "   initramfs: $VDIR/knulli-initramfs.cpio"

  # 2. camada do portbench na raiz (/.portbench/root da SHARE; o init da VM a põe entre o overlay em RAM e o
  #    squashfs): o Mesa/SDL (profile_overlay) e o S30portbench, que inicia o launch.sh antes do EmulationStation
  mkdir -p "$MNT/.portbench/root/etc/init.d" "$MNT/.portbench/root/usr/lib"
  cat > "$MNT/.portbench/root/etc/init.d/S30portbench" <<'EOF'
#!/bin/sh
# portbench: o launch.sh (rede, SSH, gamepad, bateria) antes do S31emulationstation.
# Vem da camada do portbench (/userdata/.portbench/root), que o init da VM põe na raiz.
[ "$1" = start ] || exit 0
/userdata/.portbench/studio/launch.sh >/dev/null 2>&1 &
exit 0
EOF
  chmod 0755 "$MNT/.portbench/root/etc/init.d/S30portbench"

  # 2b. bateria: o batteryplus do KNULLI (S21, modo voltage) calcula a carga pela tensão, guarda o número visível e
  #     a média da tensão ao desligar (batteryplus-restore.state), os restaura no boot seguinte e, descarregando,
  #     nunca deixa o número subir. O rcS roda os serviços em paralelo: o battery.sh do launch.sh (S30) chegava
  #     depois, o batteryplus lia o padrão do test_power (3300), mostrava ~4% e ficava preso nisso. O init da VM
  #     (lib/knulli-init.sh) agora roda "battery.sh --once" antes do rcS.
  rm -f "$MNT/.portbench/root/etc/init.d/S20portbench-battery"
  # o número que um boot antigo (com a bateria virtual atrasada) deixou salvo; o próximo boot calcula de novo
  rm -f "$MNT/system/configs/batteryplus/batteryplus-restore.state"

  # 3. o controle do H700 (Deeplay-keys), com os índices do es_input.cfg do KNULLI, para o studio-pad
  mkdir -p "$MNT${STUDIO_HOST}"
  printf '%s\n' "$PAD_MAPPING" > "$MNT${STUDIO_HOST}/gamecontrollerdb.txt"
}

# O S02ldconfig do boot refaz os links <SONAME> para o arquivo de versão mais alta com aquele SONAME: o
# libEGL.so.1 voltava para o libEGL.so.1.4.0 (stub do Mali) e o libmali.so.0 para o blob, por cima dos da camada.
# Os arquivos originais que a camada substitui ficam escondidos nela (whiteout do overlayfs: dispositivo 0/0),
# e o ldconfig só acha os do portbench. A lista sai do próprio squashfs do disco.
knulli_hide_originals() {
  local L=$1 T S f n hidden=""
  T=$(mktemp -d); S=$(mktemp -d)
  mount -o ro "${NBD}p3" "$T"
  mount -o loop,ro "$T/boot/knulli" "$S"
  for f in "$S"/usr/lib/lib{EGL,GLESv1_CM,GLESv2,GLES_CM,GLESv3,gbm,mali,drm,SDL2-2.0}.so*; do
    [ -f "$f" ] && [ ! -L "$f" ] || continue        # só os arquivos reais (os links a camada já cobre)
    n=${f##*/}
    if [ -e "$L/$n" ] || [ -L "$L/$n" ]; then continue; fi   # mesmo nome: o da camada já cobre
    mknod "$L/$n" c 0 0
    hidden="$hidden $n"
  done
  umount "$S"; umount "$T"; rmdir "$S" "$T"
  echo "   originais escondidos (o ldconfig não os escolhe):${hidden:- nenhum}"
}

# GPU: o KNULLI só traz o blob Mali (fbdev) e um SDL só com o driver Mali. O Mesa do portbench (23.3.6, virgl,
# sem glvnd), o SDL 2.32.8 com os patches do KNULLI e KMSDRM e o libdrm (overlay/mesa.sh) ficam em
# /userdata/.portbench/root/usr/lib, na camada que o init da VM põe por cima do squashfs.
profile_overlay() {
  local MNT=$1 OVL=$2
  mkdir -p "$MNT${STUDIO_HOST}/bin"
  # só o studio-pad (estático): o kmscube/testgles2 do overlay comum precisam da glibc 2.41 do Debian 13
  install -m 0755 "$OVL/opt/studio/bin/studio-pad" "$MNT${STUDIO_HOST}/bin/"
  if [ -d "$OVL/knulli-mesa/lib" ]; then
    rm -rf "$MNT/.portbench/root/usr/lib"
    cp -a --no-preserve=ownership "$OVL/knulli-mesa/lib" "$MNT/.portbench/root/usr/lib"
    rm -rf "$MNT/.portbench/root/usr/lib/pkgconfig"
    knulli_hide_originals "$MNT/.portbench/root/usr/lib"
    echo "   GL: Mesa 23.3.6 (virgl) + SDL 2.32.8 (KMSDRM) em /userdata/.portbench/root/usr/lib"
  else
    echo "   AVISO: falta o Mesa/SDL do KNULLI: rode portbench overlay knulli e depois portbench provision $VM"
  fi
}
