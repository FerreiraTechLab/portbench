#!/bin/bash
# profiles/rocknix/provision.sh — o que é específico do ROCKNIX (carregado por lib/provision.sh)
# O squashfs do sistema nunca é tocado: tudo vai para a STORAGE (montada em $MNT). Detalhes: docs/rocknix.md

# Disco novo: a STORAGE da imagem tem 32 MiB e o próprio ROCKNIX a expande no 1º boot. Aqui ela já cresce
# no PC, para caber o Mesa do portbench antes do 1º boot (e sem o reboot extra do fs-resize).
profile_new_disk() {
  local NBD=$1 T
  echo "== STORAGE até o fim do disco (o ROCKNIX faria isso no 1º boot)"
  echo ",+" | sfdisk -q --no-reread -N 2 "$NBD"
  partprobe "$NBD"; sleep 1
  e2fsck -fy "${NBD}p2" >/dev/null || true
  resize2fs -p "${NBD}p2" >/dev/null
  T=$(mktemp -d); mount "${NBD}p2" "$T"; rm -f "$T/.please_resize_me"; umount "$T"; rmdir "$T"
}

profile_provision() {
  local MNT=$1 NEW=$2 T

  # 1. initramfs do próprio ROCKNIX: embutido (LZO) no KERNEL da partição de boot. O QEMU o recebe com
  #    -initrd e o nosso kernel roda o init dele.
  T=$(mktemp -d); mount -o ro "${NBD}p1" "$T"
  python3 -I - "$T/KERNEL" "$VDIR/rocknix-initramfs.cpio" <<'EOF'
import subprocess, sys
d = open(sys.argv[1], "rb").read()
mag = b"\x89LZO\x00\r\n\x1a\n"
i = d.find(mag)
while i >= 0:
    p = subprocess.run(["lzop", "-dc"], input=d[i:], capture_output=True)
    if p.stdout[:6] == b"070701":
        open(sys.argv[2], "wb").write(p.stdout)
        print("   initramfs:", len(p.stdout), "bytes")
        sys.exit(0)
    i = d.find(mag, i + 1)
sys.exit("ERRO: initramfs LZO não encontrado no KERNEL")
EOF
  umount "$T"; rmdir "$T"
  [ -n "${SUDO_USER:-}" ] && chown "$SUDO_USER:" "$VDIR/rocknix-initramfs.cpio"

  # 2. gancho no boot: o autostart do ROCKNIX roda /storage/.config/autostart/* antes de abrir a interface.
  #    Monta o Mesa por cima do squashfs e inicia o launch.sh (/opt é /storage/.opt, já gravável).
  mkdir -p "$MNT/.config/autostart" "$MNT/.portbench/usr/lib"
  cat > "$MNT/.config/autostart/000-portbench" <<'EOF'
#!/bin/sh
# portbench: Mesa (virgl) por cima do squashfs do ROCKNIX, depois o launch.sh
P=/storage/.portbench
grep -q ' /usr/lib overlay ' /proc/mounts || mount -t overlay portbench-lib -o "lowerdir=$P/usr/lib:/usr/lib" /usr/lib
/opt/studio/launch.sh >/dev/null 2>&1 &
EOF
  chmod 0755 "$MNT/.config/autostart/000-portbench"
}

# GPU: o Mesa 26.2.4 do ROCKNIX só traz panfrost. O do portbench (mesma versão, virgl + wayland/x11 +
# GLES 1, overlay/mesa.sh) fica em /storage/.portbench/usr/lib e cobre o /usr/lib pelo overlay do boot.
profile_overlay() {
  local MNT=$1 OVL=$2
  cp -a --no-preserve=ownership "$OVL/opt/studio/." "$MNT${STUDIO_HOST}/"   # studio-pad e testes
  if [ -d "$OVL/rocknix-mesa/lib" ]; then
    rm -rf "$MNT/.portbench/usr/lib"; mkdir -p "$MNT/.portbench/usr"
    cp -a --no-preserve=ownership "$OVL/rocknix-mesa/lib" "$MNT/.portbench/usr/lib"
    rm -rf "$MNT/.portbench/usr/lib/pkgconfig"
    echo "   GL: Mesa 26.2.4 (virgl) em /storage/.portbench/usr/lib"
  else
    echo "   AVISO: falta o Mesa do ROCKNIX: rode portbench overlay rocknix e depois portbench provision $VM"
  fi
}
