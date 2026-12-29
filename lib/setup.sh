#!/bin/bash
# Preparação do host. A CLI e o assistente GTK usam a mesma lista e o mesmo fluxo de instalação.
# Três famílias de pacotes (docs/plano-distros.md): dnf (Fedora), apt (Debian, Ubuntu) e pacman (Arch), cada uma com
# os nomes da sua distro. As derivadas caem na família pelo ID_LIKE do os-release.

# Também gera o Requires do RPM (dist/linux/empacotar.sh).
setup_pacotes_fedora() {
  printf '%s\n' qemu-img gdisk lzop e2fsprogs dosfstools exfatprogs util-linux python3 openssh-clients xz gzip zstd \
    cpio parted btrfs-progs kmod iproute file tar curl \
    qemu-system-aarch64 qemu-ui-gtk qemu-ui-opengl virglrenderer \
    qemu-device-display-virtio-gpu-gl qemu-device-display-virtio-gpu-pci-gl qemu-audio-pipewire \
    python3-gobject gtk4 libadwaita vte291-gtk4 libmks qemu-ui-dbus polkit
}

setup_pacotes_dnf() { setup_pacotes_fedora; }

# Debian 13, Ubuntu 26.04 e derivadas. Os módulos do QEMU vêm agrupados: qemu-system-modules-opengl traz a tela por
# D-Bus e o virtio-gpu com virgl; qemu-system-gui traz a janela GTK e o som. A libmks não é empacotada (Épico 3).
setup_pacotes_apt() {
  printf '%s\n' qemu-utils gdisk fdisk lzop e2fsprogs dosfstools exfatprogs util-linux python3 openssh-client \
    xz-utils gzip zstd cpio parted btrfs-progs kmod iproute2 file tar curl procps dbus-daemon \
    qemu-system-arm qemu-system-gui qemu-system-modules-opengl libvirglrenderer1 \
    python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-vte-3.91 pkexec polkitd
}

# Arch e derivadas. Os módulos do QEMU vêm separados, como no Fedora, mas os -gl não puxam o virtio-gpu base: sem
# qemu-hw-display-virtio-gpu e -pci, o virtio-gpu-gl-pci não existe. Sem libmks (Épico 3).
setup_pacotes_pacman() {
  printf '%s\n' qemu-img gptfdisk lzop e2fsprogs dosfstools exfatprogs util-linux python openssh xz gzip zstd \
    cpio parted btrfs-progs kmod iproute2 file tar curl procps-ng dbus \
    qemu-system-aarch64 qemu-ui-gtk qemu-ui-opengl qemu-ui-dbus virglrenderer \
    qemu-hw-display-virtio-gpu qemu-hw-display-virtio-gpu-pci \
    qemu-hw-display-virtio-gpu-gl qemu-hw-display-virtio-gpu-pci-gl qemu-audio-pipewire \
    python-gobject gtk4 libadwaita vte4 polkit
}

# O que o "setup --build" acrescenta: compilar o kernel (compilador cruzado) e o overlay (podman e QEMU de usuário).
setup_pacotes_build() {
  case $1 in
    dnf) printf '%s\n' git gcc gcc-aarch64-linux-gnu binutils-aarch64-linux-gnu make bc bison flex perl \
           openssl-devel elfutils-libelf-devel podman qemu-user-static ;;
    # no Ubuntu 26.04 o qemu-user já é estático e o qemu-user-binfmt registra o binfmt (o qemu-user-static saiu)
    apt) printf '%s\n' git gcc gcc-aarch64-linux-gnu binutils-aarch64-linux-gnu make bc bison flex perl \
           libssl-dev libelf-dev podman qemu-user qemu-user-binfmt ;;
    pacman) printf '%s\n' git gcc aarch64-linux-gnu-gcc aarch64-linux-gnu-binutils make bc bison flex perl \
              openssl libelf podman qemu-user-static qemu-user-static-binfmt ;;
  esac
}

# Para quem está numa distro sem família: o que instalar à mão, pelo que a bancada usa de fato.
setup_necessarios() {
  printf '%s\n' \
    "qemu-system-aarch64 com os módulos ui-dbus, ui-opengl, ui-gtk, virtio-gpu-gl, virtio-gpu-pci-gl e audio-pipewire" \
    "virglrenderer" "qemu-img e qemu-nbd" "sgdisk (gdisk) e sfdisk (util-linux)" \
    "lzop, xz, gzip, zstd, cpio, tar, file e curl" "e2fsprogs, dosfstools, exfatprogs, btrfs-progs e parted" \
    "kmod, iproute2, procps, ssh (cliente) e dbus-daemon" "python3" \
    "para a interface: PyGObject, GTK 4, libadwaita, VTE para GTK 4 e pkexec (polkit)"
}

# A família pelo os-release (arquivo no 1º argumento): escreve dnf, apt ou pacman; nada se a distro não tem família.
setup_familia() {
  local arquivo=${1:-/etc/os-release} id like palavra
  [ -r "$arquivo" ] || return 0
  id=$( . "$arquivo"; printf '%s' "${ID:-}" )
  like=$( . "$arquivo"; printf '%s' "${ID_LIKE:-}" )
  case $id in
    # RHEL e clones dizem ID_LIKE=fedora, mas não têm os módulos do QEMU que a bancada usa; o SteamOS diz arch, mas a
    # raiz é somente leitura e o pacman não instala nada que dure
    rhel|centos|almalinux|rocky|ol|steamos) return 0 ;;
  esac
  for palavra in $id $like; do
    case $palavra in
      fedora) echo dnf; return ;;
      debian|ubuntu) echo apt; return ;;
      arch|archlinux) echo pacman; return ;;
    esac
  done
}

# O gerenciador da família está mesmo aqui? (um os-release de derivada não garante)
setup_gerenciador_ok() {
  case $1 in
    dnf) command -v dnf >/dev/null && command -v rpm >/dev/null ;;
    apt) command -v apt-get >/dev/null && command -v dpkg-query >/dev/null ;;
    pacman) command -v pacman >/dev/null ;;
    *) return 1 ;;
  esac
}

# Escreve, um por linha, os pacotes da lista que não estão instalados.
setup_faltando() {
  local familia=$1 pacote estado
  shift
  case $familia in
    dnf) for pacote; do rpm -q -- "$pacote" >/dev/null 2>&1 || printf '%s\n' "$pacote"; done ;;
    apt)
      # "ii" = instalado; dpkg-query -W sozinho também aceita um pacote removido com a configuração ("rc")
      for pacote; do
        estado=$(dpkg-query -W -f='${db:Status-Abbrev}' -- "$pacote" 2>/dev/null || true)
        case $estado in ii*) ;; *) printf '%s\n' "$pacote" ;; esac
      done ;;
    # -T responde pelas dependências, inclusive as satisfeitas por "provides"; sai com 127 quando falta algo
    pacman) [ $# -eq 0 ] || pacman -T -- "$@" || true ;;
  esac
}

# Instala com sudo no terminal e com pkexec no assistente (PORTBENCH_GUI_AUTH=1).
setup_instalar() {
  local familia=$1
  shift
  local -a comando
  case $familia in
    dnf) comando=("$(command -v dnf)" install -y "$@") ;;
    # sem terminal no pkexec, o apt não pode perguntar nada (debconf)
    apt) comando=("$(command -v env)" DEBIAN_FRONTEND=noninteractive "$(command -v sh)" -c \
                  'apt-get update && apt-get install -y -- "$@"' sh "$@") ;;
    # -S sem -y: instala as versões da base já sincronizada, as mesmas do resto do sistema. Sincronizar sem atualizar
    # (-Sy) deixaria o Arch numa atualização parcial, que quebra bibliotecas.
    pacman) comando=("$(command -v pacman)" -S --needed --noconfirm -- "$@") ;;
  esac
  if [ "${PORTBENCH_GUI_AUTH:-}" = 1 ]; then
    command -v pkexec >/dev/null || die "instale o pkexec (polkit) ou rode ./portbench setup no terminal"
    pb_admin "Aguardando autorização para instalar os pacotes do sistema"
    pkexec --disable-internal-agent "${comando[@]}" && return
  else
    pb_stage "Instalando os pacotes do sistema"
    sudo "${comando[@]}" && return
  fi
  [ "$familia" = pacman ] && die "o pacman não instalou os pacotes. Se a base de pacotes estiver velha (erro 404), atualize o sistema com sudo pacman -Syu e rode o setup de novo"
  die "a instalação dos pacotes do sistema falhou"
}

# A tela embutida da interface (Épico 3 de docs/plano-distros.md): o Fedora traz a libmks; nas outras famílias, o
# portbench baixa a sua para a pasta do PC (portbench libmks baixar), onde a interface a procura (gui/libmks_local.py).
setup_libmks_pasta() {
  if [ -n "${PORTBENCH_DATA:-}" ]; then echo "$(comum_of "$(realpath -m "$PORTBENCH_DATA")")/libmks"
  else echo "$PCLIB/comum/libmks"; fi
}
setup_precisa_libmks() {
  python3 -I -c 'import gi; gi.require_version("Mks", "1")' 2>/dev/null && return 1
  [ -f "$(setup_libmks_pasta)/girepository-1.0/Mks-1.typelib" ] && return 1
  return 0
}

setup_host() {
  local mode=${1:-} system="$(uname -s)" familia="" motivo="" support=0
  local -a packages=() missing=() components=() necessarios=()
  if [ -r /etc/os-release ]; then
    system=$( . /etc/os-release; printf '%s' "${PRETTY_NAME:-$system}" )
    familia=$(setup_familia /etc/os-release)
  fi
  if [ -z "$familia" ]; then
    motivo="a preparação automática atende Fedora, Debian, Ubuntu, Arch e derivadas; aqui, instale à mão o que a bancada usa"
  elif ! setup_gerenciador_ok "$familia"; then
    motivo="a distro parece da família $familia, mas o gerenciador de pacotes não foi encontrado"
  else
    support=1
    mapfile -t packages < <(setup_pacotes_"$familia")
    if [ "$mode" = --build ]; then
      mapfile -t -O "${#packages[@]}" packages < <(setup_pacotes_build "$familia")
    fi
    mapfile -t missing < <(setup_faltando "$familia" "${packages[@]}")
  fi
  [ "$support" = 1 ] || mapfile -t necessarios < <(setup_necessarios)

  if [ "$mode" = --estado ]; then
    [ -f "$COMUM/Image-virt" ] || components+=(kernel)
    [ -d "$COMUM/overlay/opt/studio" ] || components+=(overlay)
    # no Fedora, a libmks vem nos pacotes (talvez ainda não instalados): só as outras famílias a baixam
    if [ "$support" = 1 ] && [ "$familia" != dnf ] && setup_precisa_libmks; then components+=(libmks); fi
    # shellcheck source=lib/instalar.sh
    . "$ROOT/lib/instalar.sh"
    python3 -I -c 'import json, sys
sys.path.insert(0, sys.argv[1])
from diagnostico_rede import diagnostico
system, family, reason, supported, library, app, count, ncount, *items = sys.argv[2:]
n, m = int(count), int(ncount)
print(json.dumps(dict(sistema=system, familia=family or None, disponivel=supported == "1", motivo=reason or None,
                      biblioteca=library, aplicativo=app, redes=diagnostico(), pacotes=items[:n],
                      necessarios=items[n:n + m], componentes=items[n + m:]), ensure_ascii=False))' \
      "$ROOT/lib" "$system" "$familia" "$motivo" "$support" "$LIB" "$(app_estado)" "${#missing[@]}" \
      "${#necessarios[@]}" "${missing[@]}" "${necessarios[@]}" "${components[@]}"
    return
  fi

  if [ "$support" != 1 ]; then
    printf '%s\n' "${necessarios[@]}" | sed 's/^/  - /' >&2
    die "$motivo. Sistema detectado: $system"
  fi
  if [ "${#missing[@]}" -gt 0 ]; then
    # Silverblue, Kinoite, Bazzite...: a raiz é uma imagem, e o dnf/rpm-ostree só muda depois de reiniciar
    [ -e /run/ostree-booted ] && die "sistema imutável (ostree): instale com rpm-ostree install ${missing[*]} e reinicie, depois rode o setup de novo"
    setup_instalar "$familia" "${missing[@]}"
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
    if setup_precisa_libmks; then
      pb_stage "Baixando a tela da interface (libmks)"
      # sem ela, a CLI e o agente funcionam; só a interface fica sem a tela embutida: não para o setup
      "$0" libmks baixar --so-faltando \
        || echo "aviso: a libmks não foi baixada; a interface precisa dela para mostrar a tela da VM (portbench libmks baixar)" >&2
    fi
  fi
  # A CLI e a interface ficam instaladas para o usuário (~/.local/bin, menu): a próxima vez não depende do clone nem
  # da AppImage. Com um pacote do sistema (RPM/DEB), o instalar_app só avisa que o pacote já cuida disso.
  pb_stage "Instalando o portbench para o seu usuário (CLI e atalhos do menu)"
  # shellcheck source=lib/instalar.sh
  . "$ROOT/lib/instalar.sh"
  instalar_app
}
