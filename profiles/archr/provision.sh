#!/bin/bash
# profiles/archr/provision.sh — o que é específico do Arch R (carregado por lib/provision.sh)
# Tudo vai para a STORAGE (montada em $MNT); a raiz ext4 do Arch R não é alterada. Detalhes: docs/archr.md

# Disco novo: o 1º boot do Arch R (fs-resize) limita a STORAGE a 8 GiB e cria a p4 exFAT ARCHR_ROMS no resto.
# Ele se recusa a rodar se /storage/.config já existir, e o provision cria o gancho ali: o mesmo layout é
# feito aqui, com as contas de /usr/lib/archr/roms-partition (ROMS_STORAGE_MIB=8192, alinhamento de 2048
# setores, cluster de 32K, tipo MBR 7). Disco pequeno demais para as duas: STORAGE até o fim (layout antigo).
profile_new_disk() {
  local NBD=$1 st3 total p4 T
  st3=$(partx -g -o START -n 3 "$NBD" | tr -d ' ')
  total=$(blockdev --getsz "$NBD")
  p4=$(( (st3 + 8192 * 2048) / 2048 * 2048 ))
  if [ $(( (total - p4) / 2048 )) -ge 2048 ]; then
    echo "== STORAGE com 8 GiB e ARCHR_ROMS (exFAT) no resto, como no 1º boot do aparelho"
    echo "$st3,$(( p4 - st3 ))" | sfdisk -q --no-reread -N 3 "$NBD"
    echo "$p4,,7" | sfdisk -q --no-reread --append "$NBD"
  else
    echo "== disco pequeno para a ARCHR_ROMS: STORAGE até o fim (layout antigo do Arch R)"
    echo ",+" | sfdisk -q --no-reread -N 3 "$NBD"
  fi
  partprobe "$NBD"; sleep 1
  e2fsck -fy "${NBD}p3" >/dev/null || true
  resize2fs -p "${NBD}p3" >/dev/null
  if [ -b "${NBD}p4" ]; then
    mkfs.exfat -q -c 32K -L ARCHR_ROMS "${NBD}p4"
  fi
  T=$(mktemp -d); mount "${NBD}p3" "$T"; rm -f "$T/.please_resize_me"; umount "$T"; rmdir "$T"
}

profile_provision() {
  local MNT=$1 NEW=$2 T

  # 1. initramfs do próprio Arch R: embutido (zstd) no KERNEL da partição de boot (lib/initramfs.py)
  T=$(mktemp -d); mount -o ro "${NBD}p1" "$T"
  python3 -I "$ROOT/lib/initramfs.py" "$T/KERNEL" "$VDIR/archr-initramfs.cpio"
  umount "$T"; rmdir "$T"
  [ -n "${SUDO_USER:-}" ] && { chown "$SUDO_USER:" "$VDIR/archr-initramfs.cpio" 2>/dev/null || true; }

  # 2. gancho no boot: o autostart do Arch R roda /storage/.config/autostart/* depois do gpudriver e antes
  #    de abrir a interface. Monta o Mesa por cima do /usr/lib e inicia o launch.sh.
  #    Na VM, o gpudriver tenta o libmali e o panfrost, nenhum se liga à GPU, e ele termina no Mesa.
  mkdir -p "$MNT/.config/autostart" "$MNT/.portbench/usr/lib"
  cat > "$MNT/.config/autostart/000-portbench" <<'EOF'
#!/bin/sh
# portbench: Mesa (virgl) por cima do /usr/lib do Arch R, depois o launch.sh
P=/storage/.portbench
grep ' /usr/lib overlay ' /proc/mounts >/dev/null || mount -t overlay portbench-lib -o "lowerdir=$P/usr/lib:/usr/lib" /usr/lib
"$P/studio/launch.sh" >/dev/null 2>&1 &
EOF
  chmod 0755 "$MNT/.config/autostart/000-portbench"
}

# GPU: o Mesa 26.2.7 do Arch R só traz panfrost. O do portbench (mesma versão, virgl + wayland/x11 +
# GLES 1, overlay/mesa.sh) fica em /storage/.portbench/usr/lib e cobre o /usr/lib pelo overlay do boot.
profile_overlay() {
  local MNT=$1 OVL=$2
  mkdir -p "$MNT${STUDIO_HOST}"
  cp -a --no-preserve=ownership "$OVL/opt/studio/." "$MNT${STUDIO_HOST}/"   # studio-pad e testes
  install -m 0755 "$PDIR/abrir-port.sh" "$MNT${STUDIO_HOST}/"             # portbench agente abrir
  if [ -d "$OVL/archr-mesa/lib" ]; then
    rm -rf "$MNT/.portbench/usr/lib"; mkdir -p "$MNT/.portbench/usr"
    cp -a --no-preserve=ownership "$OVL/archr-mesa/lib" "$MNT/.portbench/usr/lib"
    rm -rf "$MNT/.portbench/usr/lib/pkgconfig"
    echo "   GL: Mesa 26.2.7 (virgl) em /storage/.portbench/usr/lib"
  else
    echo "   AVISO: falta o Mesa do Arch R: rode portbench overlay archr e depois portbench provision $VM"
  fi
}
