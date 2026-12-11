#!/bin/bash
# lib/provision.sh — parte comum do provisionamento (chamado por: portbench create/provision, como root)
# uso: ROOT=<repo> COMUM=<pasta das VMs>/comum VDIR=<pasta das VMs>/<vm> lib/provision.sh <perfil> <imagem.img> <tamanho>
#
# * <vm>/disco.qcow2 inexistente: cria um novo (copy-on-write sobre a imagem original).
# * Já existe: só atualiza os arquivos do portbench dentro dele.
# A imagem original nunca é alterada.
set -euo pipefail
# shellcheck source=lib/progress.sh
. "${ROOT:?}/lib/progress.sh"   # etapas para a janela de progresso da interface (PORTBENCH_PROGRESS)

PROFILE=$1; IMG=$2; SIZE=$3
: "${ROOT:?}" "${COMUM:?}" "${VDIR:?}"
PDIR="$ROOT/profiles/$PROFILE"
# shellcheck source=/dev/null
. "$PDIR/profile.conf"
# shellcheck source=/dev/null
. "$PDIR/provision.sh"          # define profile_provision (e, opcionais, profile_new_disk e profile_overlay)

VM=$(basename "$VDIR")
DISK="$VDIR/disco.qcow2"
OVL="$COMUM/overlay"
# segura a trava dos componentes (compartilhada): o "portbench baixar" não troca o overlay durante a cópia
LOCK="$COMUM/.portbench-componentes.lock"
if [ -e "$LOCK" ]; then
  exec 8<"$LOCK"
  flock -s -w 120 8 || { echo "ERRO: os componentes em $COMUM estão sendo trocados (portbench baixar); tente depois"; exit 1; }
fi
# identidade do que vai ser copiado para o disco: uma linha "<componente>=<id>" por overlay (vazio: sem registro)
APPLIED=""
if [ -d "$OVL/opt/studio" ]; then APPLIED="overlay=$(cat "$OVL/.id" 2>/dev/null || true)"; fi
XD=${OVERLAY_EXTRA:-}; XD=${XD%%:*}
if [ -n "$XD" ] && [ -d "$OVL/$XD" ]; then
  APPLIED="${APPLIED:+$APPLIED$'\n'}$XD=$(cat "$OVL/$XD/.id" 2>/dev/null || true)"
fi
NBD=${NBD:-/dev/nbd0}
MNT=/mnt/portbench-$VM

# Imagem dentro da pasta das VMs (na própria VM ou ao lado): caminho relativo, que continua valendo com o
# pendrive montado em outro lugar (/run/media/<usuário>/...). Fora dela ("usar onde está"): absoluto.
case "$(realpath "$IMG")" in
  "$(realpath "$(dirname "$VDIR")")"/*) BACKING=$(realpath --relative-to="$VDIR" "$IMG") ;;
  *) BACKING=$(realpath "$IMG") ;;
esac
# criação que parou no meio: o disco existe, mas sem as partições e os arquivos do 1º preparo. Ele nunca foi ligado (o
# run recusa com esta marca), então não há nada do usuário a perder: começa de novo
PART="$VDIR/criacao-incompleta"
if [ -e "$PART" ] && [ -e "$DISK" ]; then
  echo "== a criação anterior não terminou: refazendo o disco"
  rm -f "$DISK"
fi
if [ -e "$DISK" ]; then
  NEW=0; pb_stage "Atualizando os arquivos do portbench no disco da VM"
  # grava o caminho atual da imagem; -u só reescreve o cabeçalho (rápido, sem copiar dados)
  qemu-img rebase -u -F raw -b "$BACKING" "$DISK"
else
  NEW=1; pb_stage "Criando o disco virtual ($SIZE, copy-on-write sobre $(basename "$IMG"))"
  : > "$PART"
  qemu-img create -q -f qcow2 -b "$BACKING" -F raw "$DISK"
  qemu-img resize -q "$DISK" "$SIZE"
fi

pb_stage "Conectando o disco da VM"
modprobe nbd max_part=8
qemu-nbd -c "$NBD" "$DISK"
trap 'umount "$MNT" 2>/dev/null || true; qemu-nbd -d "$NBD" >/dev/null' EXIT
# daqui em diante o disco muda: sem registro até terminar. Se parar no meio, a VM aparece com versão desconhecida e a
# interface pede para atualizar, em vez de dizer "em dia" sobre um disco misturado
rm -f "$VDIR/provision.id"
sleep 1
if [ "$NEW" -eq 1 ]; then
  # GPT: cabeçalho de backup no novo fim do disco. Só em GPT: num disco MBR o sgdisk converteria a tabela.
  if [ "$(blkid -p -o value -s PTTYPE "$NBD" 2>/dev/null)" = gpt ]; then
    sgdisk -e "$NBD" >/dev/null 2>&1 || true
  fi
  # partições que o CFW ajustaria no 1º boot do aparelho (opcional, por perfil)
  if declare -F profile_new_disk >/dev/null; then
    pb_stage "Ajustando as partições como o CFW faria no 1º boot"
    profile_new_disk "$NBD"
  fi
fi
partprobe "$NBD" 2>/dev/null || true; sleep 1

# um ext4 marcado com erros (desligamento que não fechou o disco) é reparado antes de gravar nele: o mesmo e2fsck -p que
# um Linux roda no boot, que só corrige o que é seguro. Se não bastar, para aqui, sem mexer em mais nada
ext4_ready() {   # <partição>
  local rc=0
  [ "$(blkid -p -o value -s TYPE "$1" 2>/dev/null)" = ext4 ] || return 0
  tune2fs -l "$1" 2>/dev/null | grep '^Filesystem state:.*errors' >/dev/null || return 0
  pb_stage "O disco da VM está marcado com erros: conferindo (e2fsck)"
  e2fsck -f -p "$1" || rc=$?
  # 0 e 1: limpo ou corrigido; 2: corrigido (pediria reiniciar, se fosse o disco em uso); 4 em diante: não deu
  [ "$rc" -le 2 ] || { echo "ERRO: o reparo automático não bastou (código $rc). Rode: portbench fsck $VM"; exit 1; }
}
if [ "$NEW" -eq 0 ]; then ext4_ready "${NBD}p$ROOT_PART"; fi

mkdir -p "$MNT"
mount "${NBD}p$ROOT_PART" "$MNT"
# onde os arquivos do portbench ficam na partição provisionada (STUDIO_HOST; ROCKNIX: /.opt/studio, que é
# /storage/.opt/studio e aparece como /opt/studio; AmberELEC: /.portbench/studio, sem /opt)
S="$MNT${STUDIO_HOST:-/opt/studio}"
mkdir -p "$S/bin"

# ---------- arquivos comuns da VM ----------
pb_stage "Instalando os arquivos do portbench (rede, gamepad, bateria, SSH)"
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
# a curva é do perfil, não uma escolha sua: segue o perfil mesmo numa configuração antiga
sed -i '/^CURVE=/d' "$S/battery.conf"
echo "CURVE=\"${BATTERY_CURVE:-4200 3300}\"" >> "$S/battery.conf"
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

# ---------- SSH: só a chave da bancada (comum/ssh) entra na VM ----------
if [ -n "${SSH_HOST_PORT:-}" ] && [ -f "$COMUM/ssh/id_portbench.pub" ]; then
  H="$MNT${ROOT_HOME_HOST-/root}"     # home do root na partição (ROCKNIX: a própria STORAGE)
  install -d -m 700 "$H" "$H/.ssh"
  AK="$H/.ssh/authorized_keys"
  touch "$AK"
  grep -qxF "$(cat "$COMUM/ssh/id_portbench.pub")" "$AK" || cat "$COMUM/ssh/id_portbench.pub" >> "$AK"
  chmod 600 "$AK"
  chown -R 0:0 "$H/.ssh"
fi

# ---------- parte específica do CFW ----------
pb_stage "Preparando o $NAME"
profile_provision "$MNT" "$NEW"

# ---------- overlay gráfico (SDL KMSDRM + Mesa virgl) ----------
# O perfil pode instalar só parte dele (profile_overlay), quando o CFW já traz o resto.
GL=/usr/lib/aarch64-linux-gnu
if [ -d "$OVL" ] && declare -F profile_overlay >/dev/null; then
  pb_stage "Instalando o gráfico (SDL e Mesa) no disco da VM"
  profile_overlay "$MNT" "$OVL"
elif [ -d "$OVL" ]; then
  pb_stage "Instalando o gráfico (SDL e Mesa) no disco da VM"
  # só o overlay comum (opt/ e usr/): as partes extras dos outros perfis (archr-mesa, knulli-mesa...) e o .id
  # moram ao lado, em comum/overlay, e não são deste CFW
  for d in opt usr; do
    [ -d "$OVL/$d" ] && cp -a --no-preserve=ownership "$OVL/$d" "$MNT/"
  done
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

# ---------- 2º SD (sd2.qcow2, /dev/vdb na VM) ----------
# Só um disco em branco ganha partição e formato (SD2_FS do perfil): um 2º SD com jogos nunca é apagado.
SD2="$VDIR/sd2.qcow2"
if [ -f "$SD2" ] && [ -n "${SD2_FS:-}" ]; then
  N2=""
  for n in /sys/block/nbd*; do
    [ "/dev/${n##*/}" != "$NBD" ] && [ "$(cat "$n/size")" = 0 ] && { N2=/dev/${n##*/}; break; }
  done
  [ -n "$N2" ] || { echo "ERRO: nenhum /dev/nbd livre para o 2º SD"; exit 1; }
  qemu-nbd -c "$N2" "$SD2"; sleep 1
  if [ -z "$(blkid -p -o value -s PTTYPE "$N2" 2>/dev/null)" ]; then
    pb_stage "Formatando o 2º cartão SD ($SD2_FS)"
    case "$SD2_FS" in
      exfat) T2=7; MK=(mkfs.exfat -L SD2) ;;
      vfat)  T2=c; MK=(mkfs.vfat -n SD2) ;;
      ext4)  T2=83; MK=(mkfs.ext4 -q -L SD2) ;;
      *) qemu-nbd -d "$N2" >/dev/null; echo "ERRO: SD2_FS desconhecido: $SD2_FS"; exit 1 ;;
    esac
    echo ",,$T2" | sfdisk -q "$N2"
    partprobe "$N2"; sleep 1
    "${MK[@]}" "${N2}p1" >/dev/null
  else
    echo "== 2º SD: já formatado, nada a fazer"
  fi
  sync; qemu-nbd -d "$N2" >/dev/null
  [ -n "${SUDO_USER:-}" ] && { chown "$SUDO_USER:" "$SD2" 2>/dev/null || true; }
fi

pb_stage "Gravando tudo no disco"
sync
# o que foi instalado, gravado só no fim (o registro antigo saiu no começo): 1ª linha, a versão dos arquivos
# do repositório (lib/provision-id.sh); depois, uma linha por overlay aplicado. O portbench json compara com o
# repositório e com o comum/ da pasta, e a interface avisa quando a VM ficou para trás
if PID=$("$ROOT/lib/provision-id.sh" "$PROFILE"); then
  { echo "$PID"; [ -z "$APPLIED" ] || echo "$APPLIED"; } > "$VDIR/provision.id"
else
  rm -f "$VDIR/provision.id"
fi
# exFAT/NTFS não têm dono por arquivo: lá o chown falha, e tudo bem
[ -n "${SUDO_USER:-}" ] && { chown "$SUDO_USER:" "$DISK" "$VDIR" "$VDIR/provision.id" 2>/dev/null || true; }
rm -f "$PART"
echo "OK: $DISK pronto. Ligue com: portbench run $VM"
