#!/bin/bash
# Preparação do host. A CLI e o assistente GTK usam a mesma lista e o mesmo fluxo de instalação.

setup_pacotes_fedora() {
  printf '%s\n' qemu-img gdisk lzop e2fsprogs dosfstools exfatprogs util-linux python3 openssh-clients xz gzip zstd \
    cpio parted btrfs-progs kmod iproute file tar curl \
    qemu-system-aarch64 qemu-ui-gtk qemu-ui-opengl virglrenderer \
    qemu-device-display-virtio-gpu-gl qemu-device-display-virtio-gpu-pci-gl qemu-audio-pipewire \
    python3-gobject gtk4 libadwaita vte291-gtk4 libmks qemu-ui-dbus polkit
}

setup_host() {
  local mode=${1:-} system="$(uname -s)" id="" dnf="" package support=0
  local -a packages missing=() components=()
  if [ -r /etc/os-release ]; then
    id=$( . /etc/os-release; printf '%s' "${ID:-}" )
    system=$( . /etc/os-release; printf '%s' "${PRETTY_NAME:-$system}" )
  fi
  if [ "$id" = fedora ] && dnf=$(command -v dnf) && command -v rpm >/dev/null; then
    support=1
    mapfile -t packages < <(setup_pacotes_fedora)
    if [ "$mode" = --build ]; then
      packages+=(git gcc gcc-aarch64-linux-gnu binutils-aarch64-linux-gnu make bc bison flex perl
                 openssl-devel elfutils-libelf-devel podman qemu-user-static)
    fi
    for package in "${packages[@]}"; do
      rpm -q -- "$package" >/dev/null 2>&1 || missing+=("$package")
    done
  elif [ "$mode" != --build ] && [ -f "$ROOT/.pacote-sistema" ] && [ "$(cat "$ROOT/.pacote-sistema")" = deb ]; then
    # O APT instalou os requisitos do pacote. O assistente só prepara os arquivos da bancada.
    case "$id" in debian|ubuntu) support=1 ;; esac
  fi

  if [ "$mode" = --estado ]; then
    [ -f "$COMUM/Image-virt" ] || components+=(kernel)
    [ -d "$COMUM/overlay/opt/studio" ] || components+=(overlay)
    # shellcheck source=lib/instalar.sh
    . "$ROOT/lib/instalar.sh"
    python3 -I -c 'import json, sys
sys.path.insert(0, sys.argv[1])
from diagnostico_rede import diagnostico
system, supported, library, app, count, *items = sys.argv[2:]
n = int(count)
print(json.dumps(dict(sistema=system, disponivel=supported == "1", biblioteca=library, aplicativo=app,
                      redes=diagnostico(), pacotes=items[:n], componentes=items[n:]), ensure_ascii=False))' \
      "$ROOT/lib" "$system" "$support" "$LIB" "$(app_estado)" "${#missing[@]}" "${missing[@]}" "${components[@]}"
    return
  fi

  [ "$support" = 1 ] || die "o setup automático está disponível no Fedora com DNF ou no Debian/Ubuntu com o DEB instalado. Sistema detectado: $system"
  if [ "${#missing[@]}" -gt 0 ]; then
    if [ "${PORTBENCH_GUI_AUTH:-}" = 1 ]; then
      command -v pkexec >/dev/null || die "instale o pacote polkit ou rode ./portbench setup no terminal"
      pb_admin "Aguardando autorização para instalar os pacotes do sistema"
      pkexec --disable-internal-agent "$dnf" install -y "${missing[@]}"
    else
      pb_stage "Instalando os pacotes do sistema"
      sudo "$dnf" install -y "${missing[@]}"
    fi
  fi
  echo "OK: dependências instaladas"
  python3 -I "$ROOT/lib/diagnostico_rede.py"
  if [ "$mode" = --build ]; then
    sudo systemctl restart systemd-binfmt || true
    [ -f "$COMUM/Image-virt" ] || echo "falta o kernel em $COMUM: rode portbench kernel"
    [ -d "$COMUM/overlay" ] || echo "falta o overlay em $COMUM: rode portbench overlay"
  else
    pb_stage "Preparando o kernel e o overlay comum"
    "$0" baixar kernel overlay --so-faltando
  fi
  # A CLI e a interface ficam instaladas para o usuário (~/.local/bin, menu): a próxima vez não depende do clone nem
  # da AppImage. Com um pacote do sistema (RPM/DEB), o instalar_app só avisa que o pacote já cuida disso.
  pb_stage "Instalando o portbench para o seu usuário (CLI e atalhos do menu)"
  # shellcheck source=lib/instalar.sh
  . "$ROOT/lib/instalar.sh"
  instalar_app
}
