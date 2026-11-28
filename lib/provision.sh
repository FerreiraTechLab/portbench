#!/bin/bash
# lib/provision.sh — parte comum do provisionamento (chamado por: portbench provision, como root)
# uso: ROOT=<repo> BUILD=<repo>/build lib/provision.sh <perfil> <imagem.img> <tamanho>
#
# * Disco build/<perfil>.qcow2 inexistente: cria um novo (copy-on-write sobre a imagem original).
# * Já existe: só atualiza os arquivos do portbench dentro dele.
# A imagem original nunca é alterada.
set -euo pipefail

PROFILE=$1; IMG=$2; SIZE=$3
: "${ROOT:?}" "${BUILD:?}"
PDIR="$ROOT/profiles/$PROFILE"
# shellcheck source=/dev/null
. "$PDIR/profile.conf"
# shellcheck source=/dev/null
. "$PDIR/provision.sh"          # define profile_provision (e, opcionais, profile_new_disk e profile_overlay)

DISK="$BUILD/$PROFILE.qcow2"
OVL="$BUILD/overlay"
NBD=${NBD:-/dev/nbd0}
MNT=/mnt/portbench-$PROFILE

# Caminho da imagem relativo à pasta do disco: o projeto pode morar num pendrive montado em lugares
# diferentes em cada PC (/run/media/<usuário>/...) e o disco continua achando a imagem.
BACKING=$(realpath --relative-to="$(dirname "$DISK")" "$IMG")
if [ -e "$DISK" ]; then
  NEW=0; echo "== $DISK já existe: atualizando os arquivos do portbench"
  # discos antigos guardavam o caminho absoluto; -u só reescreve o cabeçalho (rápido, sem copiar dados)
  qemu-img rebase -u -F raw -b "$BACKING" "$DISK"
else
  NEW=1; echo "== criando $DISK ($SIZE) sobre $(basename "$IMG")"
  qemu-img create -q -f qcow2 -b "$BACKING" -F raw "$DISK"
  qemu-img resize -q "$DISK" "$SIZE"
fi

modprobe nbd max_part=8
qemu-nbd -c "$NBD" "$DISK"
trap 'umount "$MNT" 2>/dev/null || true; qemu-nbd -d "$NBD" >/dev/null' EXIT
sleep 1
if [ "$NEW" -eq 1 ]; then
  # GPT: cabeçalho de backup no novo fim do disco. Só em GPT: num disco MBR o sgdisk converteria a tabela.
  if [ "$(blkid -p -o value -s PTTYPE "$NBD" 2>/dev/null)" = gpt ]; then
    sgdisk -e "$NBD" >/dev/null 2>&1 || true
  fi
  # partições que o CFW ajustaria no 1º boot do aparelho (opcional, por perfil)
  if declare -F profile_new_disk >/dev/null; then
    profile_new_disk "$NBD"
  fi
fi
partprobe "$NBD" 2>/dev/null || true; sleep 1

mkdir -p "$MNT"
mount "${NBD}p$ROOT_PART" "$MNT"
# onde os arquivos do portbench ficam na partição provisionada (ROCKNIX: /storage/.portbench/opt/studio,
# que um overlay no boot mostra como /opt/studio)
S="$MNT${STUDIO_HOST:-/opt/studio}"
mkdir -p "$S/bin"

# ---------- arquivos comuns da VM ----------
install -m 0755 "$ROOT/guest/launch.sh" "$ROOT/guest/udhcpc.script" "$ROOT/guest/battery.sh" "$S/"
# bateria virtual: só cria a configuração se não existir (mantém o que você mudou com portbench battery)
if [ ! -e "$S/battery.conf" ]; then
  cat > "$S/battery.conf" <<EOF
DRAIN=${BATTERY_DRAIN:-0.5}
CHARGE=${BATTERY_CHARGE:-2}
CHARGER=0
CUTOFF=${BATTERY_CUTOFF:-1}
CURVE="${BATTERY_CURVE:-4200 3300}"
EOF
fi
[ -e "$S/keymap.conf" ] || install -m 0644 "$ROOT/guest/keymap.conf" "$S/"   # mantém suas edições
rm -rf "$S/examples"; cp -r --no-preserve=ownership "$ROOT/examples" "$S/"   # ports de exemplo
cat > "$S/profile.env" <<EOF
PROFILE_NAME="$NAME"
PAD_NAME="$PAD_NAME"
GCDB_PATHS="$GCDB_PATHS"
PAD_BYPATH="${PAD_BYPATH:-}"
AUTORUN="$AUTORUN"
AUTORUN_USER="${AUTORUN_USER:-}"
AUTORUN_ENV="${AUTORUN_ENV:-}"
PORTBENCH_SELFTEST="${SELFTEST:-1}"
SSH_START="${SSH_START:-}"
POWER_EVENT_NODE="${POWER_EVENT_NODE:-}"
POWER_RESTART="${POWER_RESTART:-}"
FRONTEND_START="${FRONTEND_START:-}"
EOF

# ---------- SSH: só a chave da bancada (build/ssh) entra na VM ----------
if [ -n "${SSH_HOST_PORT:-}" ] && [ -f "$BUILD/ssh/id_portbench.pub" ]; then
  H="$MNT${ROOT_HOME_HOST-/root}"     # home do root na partição (ROCKNIX: a própria STORAGE)
  install -d -m 700 "$H" "$H/.ssh"
  AK="$H/.ssh/authorized_keys"
  touch "$AK"
  grep -qxF "$(cat "$BUILD/ssh/id_portbench.pub")" "$AK" || cat "$BUILD/ssh/id_portbench.pub" >> "$AK"
  chmod 600 "$AK"
  chown -R 0:0 "$H/.ssh"
fi

# ---------- parte específica do CFW ----------
profile_provision "$MNT" "$NEW"

# ---------- overlay gráfico (SDL KMSDRM + Mesa virgl) ----------
# O perfil pode instalar só parte dele (profile_overlay), quando o CFW já traz o resto.
GL=/usr/lib/aarch64-linux-gnu
if [ -d "$OVL" ] && declare -F profile_overlay >/dev/null; then
  echo "== instalando overlay (parte que o perfil pede)"
  profile_overlay "$MNT" "$OVL"
elif [ -d "$OVL" ]; then
  echo "== instalando overlay"
  cp -a --no-preserve=ownership "$OVL/." "$MNT/"
  # Os nomes que o CFW usa para GL/SDL passam a apontar para o overlay.
  # Os originais ficam em /usr/lib/portbench-orig (e intactos na imagem original).
  mkdir -p "$MNT/usr/lib/portbench-orig"
  for n in libSDL2-2.0.so.0 libEGL.so.1 libEGL.so libGLESv2.so.2 libGLESv2.so libGLESv1_CM.so.1 libgbm.so.1; do
    [ -e "$MNT$GL/$n" ] || continue
    dst="$MNT/usr/lib/$n"
    if { [ -e "$dst" ] || [ -L "$dst" ]; } && [ "$(readlink "$dst")" != "$GL/$n" ]; then
      if [ ! -e "$MNT/usr/lib/portbench-orig/$n" ] && [ ! -L "$MNT/usr/lib/portbench-orig/$n" ]; then
        mv "$dst" "$MNT/usr/lib/portbench-orig/$n"
      fi
      rm -f "$dst"
    fi
    ln -sfn "$GL/$n" "$dst"
    # O ldconfig refaz o link <SONAME> para o arquivo real que achar em /usr/lib com aquele SONAME. O muOS roda
    # um no reset de fábrica (factory.sh), e o SDL do Mali (sem KMSDRM, procura /dev/ion) voltava sozinho.
    # Por isso o arquivo real versionado do original (ex.: libSDL2-2.0.so.0.2800.5) também sai de /usr/lib,
    # e os outros links para ele (ex.: libSDL2.so) passam a apontar para o overlay.
    t=$(readlink "$MNT/usr/lib/portbench-orig/$n" 2>/dev/null || true)
    case "$t" in
      "$n".*)
        if [ -f "$MNT/usr/lib/$t" ] && [ ! -L "$MNT/usr/lib/$t" ]; then
          mv "$MNT/usr/lib/$t" "$MNT/usr/lib/portbench-orig/$t"
        fi
        for l in "$MNT"/usr/lib/*; do
          if [ -L "$l" ] && [ "$(readlink "$l")" = "$t" ]; then ln -sfn "$GL/$n" "$l"; fi
        done
        ;;
    esac
  done
  # libstdc++: fica a mais nova (Mesa/LLVM e a Love dividem a mesma)
  glibcxx() { strings "$1" 2>/dev/null | grep -o 'GLIBCXX_3\.4\.[0-9]*' | sort -uV | tail -n 1; }
  SYS=$(glibcxx "$MNT/usr/lib/libstdc++.so.6"); OUR=$(glibcxx "$MNT$GL/libstdc++.so.6")
  echo "== libstdc++: CFW=${SYS:-?} overlay=${OUR:-?}"
  if [ -n "$SYS" ] && [ -n "$OUR" ] && [ "$(printf '%s\n%s\n' "$SYS" "$OUR" | sort -V | tail -n 1)" = "$SYS" ]; then
    rm -f "$MNT$GL/libstdc++.so.6" "$MNT$GL/libgcc_s.so.1"
    echo "   usando a do CFW (mais nova ou igual)"
  elif [ -n "$OUR" ]; then
    echo "   AVISO: a do CFW é mais antiga; se algum programa reclamar de GLIBCXX, é isso"
  fi
else
  echo "== AVISO: sem overlay em $OVL; gráfico e gamepad não instalados (rode: portbench overlay)"
fi

sync
[ -n "${SUDO_USER:-}" ] && chown "$SUDO_USER:" "$DISK"
echo "OK: $DISK pronto. Ligue com: portbench run $PROFILE"
