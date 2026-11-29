#!/bin/bash
# lib/fsck.sh — checa e conserta os sistemas de arquivos de dentro do disco de uma VM (chamado por: portbench fsck,
# como root, com a VM desligada). Útil depois de uma queda: pendrive desconectado, VM desligada à força...
# uso: lib/fsck.sh <disco.qcow2>
# Saída: 0 = tudo certo ou consertado; 1 = sobrou erro que o fsck não conseguiu consertar.
set -euo pipefail

DISK=${1:?informe o disco .qcow2}
modprobe nbd max_part=8
# um /dev/nbdN livre (tamanho 0), para não brigar com um provision em andamento
NBD=""
for n in /sys/block/nbd*; do
  [ "$(cat "$n/size")" = 0 ] && { NBD=/dev/${n##*/}; break; }
done
[ -n "$NBD" ] || { echo "nenhum /dev/nbd livre"; exit 1; }

qemu-nbd -c "$NBD" "$DISK"
trap 'qemu-nbd -d "$NBD" >/dev/null' EXIT
sleep 1; partprobe "$NBD" 2>/dev/null || true; sleep 1

bad=0
for p in "$NBD"p*; do
  [ -b "$p" ] || continue
  t=$(blkid -p -o value -s TYPE "$p" 2>/dev/null || true)
  label=$(blkid -p -o value -s LABEL "$p" 2>/dev/null || true)
  case "$t" in
    ext2|ext3|ext4)
      echo "== ${p##*/} ($t${label:+, $label})"
      # e2fsck: 0 = limpo, 1/2 = consertado, 4 ou mais = sobrou erro
      rc=0; e2fsck -fy "$p" || rc=$?
      [ "$rc" -lt 4 ] || bad=1 ;;
    vfat)
      if command -v fsck.vfat >/dev/null; then
        echo "== ${p##*/} (vfat${label:+, $label})"
        rc=0; fsck.vfat -a "$p" || rc=$?
        [ "$rc" -lt 2 ] || bad=1
      fi ;;
    exfat)
      if command -v fsck.exfat >/dev/null; then
        echo "== ${p##*/} (exfat${label:+, $label})"
        rc=0; fsck.exfat -y "$p" || rc=$?
        [ "$rc" -lt 4 ] || bad=1
      else
        echo "== ${p##*/} (exfat): sem fsck.exfat no PC (sudo dnf install exfatprogs), pulando"
      fi ;;
    "") ;;   # partição crua (ex.: boot e env do muOS)
    *) echo "== ${p##*/} ($t): sem checagem para este tipo, pulando" ;;
  esac
done
sync
if [ "$bad" = 0 ]; then echo "OK: sistemas de arquivos checados"; else echo "ERRO: sobrou erro que o fsck não consertou"; fi
exit "$bad"
