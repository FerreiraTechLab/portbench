# Plano: o portbench em outras distribuições Linux

Hoje o setup automático só funciona no Fedora (e no Debian/Ubuntu com o DEB instalado). A AppImage, que deveria servir
para "qualquer Linux", abre o assistente e para no setup. O objetivo é que o setup, a AppImage e a interface funcionem
no Ubuntu e no Arch, e que a bancada diga com clareza o que falta nas distribuições ainda não suportadas.

## Levantamento (29/12/2026)

Consultado nos repositórios oficiais, em contêineres descartáveis (`ubuntu:26.04`, `debian:trixie` e
`archlinux:latest`), comparando com a lista de `setup_pacotes_fedora` em `lib/setup.sh` e com os arquivos que a bancada
usa de fato (módulos do QEMU, `qemu-nbd`, `sgdisk`, `sfdisk`, `pkexec`).

| O que a bancada usa | Fedora 45 | Ubuntu 26.04 | Arch |
|---|---|---|---|
| `qemu-system-aarch64` | `qemu-system-aarch64` | `qemu-system-arm` (QEMU 10.2) | `qemu-system-aarch64` (QEMU 11.2) |
| `qemu-img`, `qemu-nbd` | `qemu-img` | `qemu-utils` | `qemu-img` |
| Tela por D-Bus (`ui-dbus.so`) | `qemu-ui-dbus` | `qemu-system-modules-opengl` | `qemu-ui-dbus` |
| Janela GTK e OpenGL (`ui-gtk.so`, `ui-opengl.so`) | `qemu-ui-gtk`, `qemu-ui-opengl` | `qemu-system-gui`, `qemu-system-modules-opengl` | `qemu-ui-gtk`, `qemu-ui-opengl` |
| virtio-gpu com virgl (`hw-display-virtio-gpu-*gl.so`) | `qemu-device-display-virtio-gpu-gl`, `-pci-gl` | `qemu-system-modules-opengl` | `qemu-hw-display-virtio-gpu`, `-pci`, `-gl` e `-pci-gl` (os `-gl` não puxam o base) |
| Som (`audio-pipewire.so`) | `qemu-audio-pipewire` | `qemu-system-gui` | `qemu-audio-pipewire` |
| virglrenderer | `virglrenderer` | `libvirglrenderer1` | `virglrenderer` |
| `sgdisk` / `sfdisk` | `gdisk` / `util-linux` | `gdisk` / `fdisk` | `gptfdisk` / `util-linux` |
| Python e GTK | `python3-gobject`, `gtk4`, `libadwaita`, `vte291-gtk4` | `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`, `gir1.2-vte-3.91` | `python-gobject`, `gtk4`, `libadwaita`, `vte4` |
| `pkexec` | `polkit` | `pkexec`, `polkitd` | `polkit` |
| **`libmks`** (tela embutida na interface) | `libmks` 0.1.5 | **não existe** | **não existe** (nem no Debian 13) |
| Demais (`lzop`, `exfatprogs`, `btrfs-progs`, `cpio`, `parted`, `zstd`, `iproute2`...) | sim | sim, mesmos nomes (`openssh-client`, `xz-utils`) | sim, mesmos nomes (`openssh`, `xz`, `python`) |

Conclusões:

- **Os pacotes têm equivalente nas três famílias.** Falta o setup saber os nomes e o gerenciador de cada uma.
- **A `libmks` é o bloqueio de verdade.** A interface importa `Mks` no topo de `gui/portbench_gui.py` e, sem ela, nem
  abre (volta para o assistente). A biblioteca é do GNOME (LGPL-2.1+, pequena, meson), mas só o Fedora a empacota. A
  CLI, o agente e a captura (`lib/tela.py`) não dependem dela.
- **O DEB atual não traz a tela por D-Bus.** No Ubuntu e no Debian, o `ui-dbus.so` está em
  `qemu-system-modules-opengl`, que o `deb.control` não pede. Sem ele, `agente ligar`, `tela` e a interface não têm
  tela. É um defeito de hoje, independente deste plano.
- **Detalhes por distro.** No Arch, `~/.local/bin` não entra no PATH por padrão. O módulo `nbd`, usado no
  provisionamento, vem no pacote base do kernel nas duas (`linux-modules-*` no Ubuntu, `linux` e `linux-lts` no Arch);
  falta conferir que ele carrega numa instalação real.

## Épico 1 Correções imediatas

- [x] Acrescentar `qemu-system-modules-opengl` ao `Depends` do DEB (traz `ui-dbus.so`, `ui-opengl.so` e o virtio-gpu
  com GL) e conferir num contêiner Debian e Ubuntu que o pacote instala e que `qemu-system-aarch64 -display help` lista
  `dbus`. (Feito em 29/12, junto com o `fdisk`, onde fica o `sfdisk` no Debian e no Ubuntu. Um DEB gerado num contêiner
  Debian 13 instalou no `ubuntu:26.04` e no `debian:trixie`: `dbus` na lista de telas, `virtio-gpu-gl-pci` presente,
  `sfdisk`, `sgdisk` e `qemu-nbd` instalados e `setup --estado` com tudo disponível, inclusive as redes.)
- [x] Trocar as mensagens que mandam usar `dnf` fora do setup (`lib/fsck.sh`, `gui/setup_gui.py`, `AppRun`) por um
  texto que nomeie o pacote da distro detectada, ou genérico quando ela não for conhecida. (Feito: `fsck` e o
  assistente citam o pacote de cada família; a mensagem de "preparação indisponível" do assistente muda junto com o
  Épico 2. O `AppRun` já usava um texto genérico.)

**Aceite.** Um DEB instalado num contêiner Ubuntu 26.04 tem a tela por D-Bus disponível, e nenhuma mensagem do
portbench manda rodar `dnf` num sistema sem `dnf`.

## Épico 2 Setup por família de pacotes

- [x] Reorganizar `lib/setup.sh` em famílias (`dnf`, `apt`, `pacman`), cada uma com a lista de pacotes, o comando que
  confere o que está instalado (`rpm -q`, `dpkg-query -W`, `pacman -Q`) e o comando que instala. Detectar a família por
  `ID` e `ID_LIKE` do `/etc/os-release`, para que derivadas (Linux Mint, Pop!_OS, Manjaro, EndeavourOS, CachyOS,
  Nobara) caiam na família certa.
  *Feito em 29/12.* `setup_familia` lê `ID` e depois `ID_LIKE`. RHEL e clones (que dizem `ID_LIKE=fedora`, mas não
  têm os módulos do QEMU) e o SteamOS (raiz somente leitura) ficam sem família. No apt, só conta o estado `ii`, porque
  o `dpkg-query -W` também acha um pacote removido com a configuração. No pacman, `pacman -T` aceita os `provides`.
  Num sistema ostree (Silverblue, Bazzite), o setup não instala nada e indica o `rpm-ostree install`.
- [x] Usar os nomes do levantamento acima. Manter a lista do Fedora como está (`setup_pacotes_fedora` também gera o
  `Requires` do RPM).
  *Achado no contêiner:* no Arch, os módulos `-gl` não puxam o virtio-gpu base. Sem `qemu-hw-display-virtio-gpu` e
  `qemu-hw-display-virtio-gpu-pci`, o `virtio-gpu-gl-pci` não existe; os dois entraram na lista. O apt e o pacman
  também pedem `dbus-daemon`/`dbus` e `procps`, que o Fedora sempre tem.
- [x] Instalar com `sudo` no terminal e `pkexec` no assistente, como no Fedora: `apt-get install -y` (depois de
  `apt-get update`) e `pacman -S --needed --noconfirm`. Nunca rodar `pacman -Sy` sem `-u` (atualização parcial quebra o
  Arch): usar `pacman -Syu --needed` ou pedir ao usuário que atualize antes.
  *Escolha:* `pacman -S --needed` sem `-y`, com as versões da base já sincronizada, as mesmas do resto do sistema.
  Assim o setup não atualiza o sistema inteiro por conta própria. Se a base estiver velha (404), a mensagem pede um
  `sudo pacman -Syu`. O apt roda com `DEBIAN_FRONTEND=noninteractive`, porque o pkexec não tem terminal.
- [x] `setup --build` nas três famílias: compilador cruzado (`gcc-aarch64-linux-gnu` no Ubuntu,
  `aarch64-linux-gnu-gcc` no Arch), `podman` e o QEMU de usuário para o build do overlay (`qemu-user` e
  `qemu-user-binfmt` no Ubuntu 26.04, onde `qemu-user-static` não existe mais; `qemu-user-static` e
  `qemu-user-static-binfmt` no Arch).
  *Conferido* no Ubuntu 26.04, no Debian 13 e no Arch: a lista instala, o `aarch64-linux-gnu-gcc` responde e o binfmt
  do aarch64 fica em `/usr/lib/binfmt.d`. No Ubuntu, o `qemu-aarch64` é estático, com as flags `OPF` que o podman
  precisa.
- [x] `setup --estado` informa a família detectada e os pacotes que faltam com os nomes daquela distro. Uma distro
  desconhecida responde `disponivel: false` com a lista do que a bancada precisa (programas e módulos do QEMU), para o
  usuário instalar à mão.
  *Campos novos:* `familia`, `motivo` e `necessarios`. O assistente mostra o motivo e a lista em "Ver o que a bancada
  usa".
- [x] Testes sem root: `os-release` e gerenciadores falsos para as três famílias e para derivadas. Teste em contêiner
  (podman, sem root): `portbench setup --estado` dentro de `ubuntu:26.04` e `archlinux` lista os pacotes certos, e a
  instalação dentro do contêiner deixa `--estado` sem pendências.
  *Feito:* [tests/test_setup.py](../tests/test_setup.py), com 17 distros e derivadas. Nos contêineres, o `--estado`
  listou 27 pacotes no Ubuntu e 24 no Arch e ficou sem pendências depois de instalar. Depois disso, `-display help`
  mostra `dbus` e `gtk`, existem `virtio-gpu-gl-pci` e o áudio `pipewire`, e o GTK 4, a libadwaita e a VTE importam
  pelo PyGObject. O contêiner precisa de `python3` antes, porque o `--estado` usa Python; um desktop já o tem.

**Aceite.** Em contêineres Ubuntu 26.04 e Arch, o setup instala tudo o que a bancada usa e `setup --estado` fica sem
pendências. Uma derivada é reconhecida pela família.

## Épico 3 A tela da interface sem `libmks`

Decisão necessária antes do código. Três caminhos:

| Caminho | Como | Custo | Risco |
|---|---|---|---|
| A. Interface sem tela embutida | `Mks` vira opcional. Sem ele, a interface liga a VM com a janela GTK do próprio QEMU ao lado, e a aba Tela mostra um aviso. A captura e o agente seguem pela tela por D-Bus | Baixo | A experiência fica pior: duas janelas e sem tela cheia integrada |
| B. `libmks` como componente | Compilar a `libmks` no workflow de release e baixá-la como os overlays, carregada por `GI_TYPELIB_PATH` e `LD_LIBRARY_PATH` | Médio | ABI: precisa funcionar com o GTK de cada distro. Exige validar em cada uma |
| C. Tela própria | Um ouvinte D-Bus em Python (o mesmo protocolo de `lib/tela.py`) desenha o dmabuf com `Gdk.DmabufTextureBuilder` (GTK 4.14+) e manda teclado e mouse pelas interfaces D-Bus do QEMU | Alto | É reimplementar parte da `libmks`, inclusive a entrada |

Recomendação: A primeiro (destrava as outras distros sem prometer o que não existe) e depois B ou C, conforme a
validação de B.

- [x] Decidir o caminho com o usuário e registrar aqui. (Decidido em 29/12: A agora; B ou C num segundo passo, depois
  da validação do Épico 5. **Revisto no mesmo dia:** a janela separada do QEMU quebra a coerência da interface, então
  o caminho é B, sem passar por A. A `libmks` é compilada uma vez no Debian 13, a distro com o GTK mais antigo das
  três; um binário feito contra um GTK 4 mais velho roda nos mais novos.)
- [x] Compilar a `libmks` no Debian 13 e conferir, no Ubuntu 26.04 e no Arch, que a biblioteca e o typelib carregam
  pelo PyGObject (`GI_TYPELIB_PATH` e `LD_LIBRARY_PATH`).
  *Feito em 29/12.* O Fedora não aplica patches à 0.1.5, só recompila. A 0.1.5 original
  (sha256 `1093b905…41fba0ff`) compila no `debian:trixie` (GTK 4.18, GLib 2.84) com
  `meson -Dintrospection=enabled -Dtests=false -Ddocs=false -Dvapi=false`. O resultado é `libmks-1.so.0.1.5`
  (480 KB) e `Mks-1.typelib`. Pede só glibc 2.4 e depende de GTK 4, GLib, cairo e libepoxy, que toda distro com GTK 4
  tem. Carregou no Ubuntu 26.04 e no Arch, e o `ldd` não acusou falta. No Fedora 45 deste PC, trocada pela do sistema,
  desenhou a tela de uma VM dArkOS ligada (conferido pelo `/proc/self/maps` e por uma captura do próprio widget).
  O `GIRepository` 2.0 não existe no PyGObject novo, então o caminho vai por variáveis de ambiente, definidas antes
  de o Python subir. Atenção: sem `GSK_RENDERER=gl` (a interface já força), a libmks aborta na libepoxy, com
  qualquer build. Falta testar a entrada (teclado e mouse) e uma GPU fora da Intel.
- [x] Componente `libmks` no workflow de release, baixado pelo setup fora do Fedora, com a licença (LGPL-2.1+) e o
  código-fonte correspondente.
  *Feito em 29/12.* A receita fica em `libmks/` (`versao.conf`, `build.sh`, `inner.sh`, `id.sh`). Ela usa a imagem
  amd64 do Debian 13 fixada por digest e o apt no snapshot de 18/12. O comando é `portbench libmks` (compilar) e
  `portbench libmks baixar`. A biblioteca é do PC: fica em `~/.local/share/portbench/comum/libmks`, fora do `tudo` e
  do estado das pastas das VMs. Entrou em `componentes.py` (tipo `libmks`), em `empacotar.sh`, `conferir-build.sh` e
  `fontes.sh` (tarball oficial e receita) e no job `libmks` do `release.yml`. O setup a baixa nas famílias apt e
  pacman, sem parar se falhar, e o `--estado` a lista em `componentes`. O fluxo inteiro rodou numa pasta descartável:
  compilar, conferir, empacotar (120 KB), juntar as fontes (140 KB), conferir o `SHA256SUMS` e instalar pela CLI a
  partir da release local. Num Ubuntu 26.04 em contêiner, o `--estado` pediu a `libmks` e deixou de pedir depois do
  download. Para valer, falta copiar o `release.yml` para o portbench-releases e publicar uma release.
- [x] A interface e o assistente carregam a `libmks` do componente quando a do sistema não existe.
  *Feito:* `gui/libmks_local.py`. A do sistema tem preferência. Sem ela, o processo da interface se reinicia uma vez
  com `GI_TYPELIB_PATH` e `LD_LIBRARY_PATH` apontando para a local, antes de carregar o GTK. Testado num Ubuntu 26.04
  em contêiner: o processo reiniciou e carregou a `libmks` da pasta. Sem a pasta, segue sem reiniciar.
- [ ] Testar com uma instância de teste da interface (outro `application_id`).

**Aceite.** No Ubuntu e no Arch, a interface abre, lista as VMs, liga uma VM com tela e permite jogar; `agente tela`
funciona.

## Épico 4 AppImage e instalação

- [ ] `AppRun`: instalar o mínimo do assistente (PyGObject, GTK4, libadwaita) pela família detectada, com `pkexec`,
  não só pelo `dnf`.
- [ ] `lib/instalar.sh`: avisar quando `~/.local/bin` não estiver no PATH (Arch e outros) e dizer como incluir.
- [ ] Revisar os textos da AppImage, do README, de `docs/pacotes-linux.md` e do site quando o suporte for validado.
- [ ] (Opcional) Um `PKGBUILD` para o AUR, gerado pelo `dist/linux/empacotar.sh`, como o RPM e o DEB.

**Aceite.** A AppImage, aberta num Ubuntu ou Arch recém-instalado, chega ao fim do setup e instala o portbench para o
usuário.

## Épico 5 Validação em instalações reais

O contêiner não tem GPU nem módulo `nbd`: a validação final exige uma máquina (ou um pendrive com a distro instalada)
com Ubuntu 26.04 e outra com Arch.

- [ ] Ubuntu 26.04 limpo: setup sem compiladores, criação de uma VM (com `qemu-nbd` e o módulo `nbd`), boot com tela,
  som e gamepad, abrir o `love-teste`, e uma LAN virtual com duas VMs (`tests/ensaio_m1.py`).
- [ ] Arch limpo: o mesmo roteiro.
- [ ] Uma derivada de cada família (por exemplo, Linux Mint e CachyOS), pelo menos até o boot com tela.
- [ ] Registrar os resultados numa matriz (como `docs/matriz-redes.md`) e só então anunciar o suporte no README e no
  site.

**Aceite.** O roteiro do README ("setup sem compiladores, criação de uma VM, boot com tela, som e gamepad e abertura do
`love-teste`") passa no Ubuntu 26.04 e no Arch.

## Fora do escopo por enquanto

- **Distribuições imutáveis** (Bazzite, Fedora Silverblue/Kinoite, SteamOS): não têm `dnf` nem `apt` no sistema
  base. O caminho provável é rodar o portbench num `distrobox`/`toolbox`, mas o provisionamento precisa do módulo `nbd`
  e de root no host. Investigar depois do Épico 5.
- **openSUSE** (`zypper`): entra na estrutura do Épico 2 com pouco esforço, mas fica para depois da validação das três
  famílias.
- Windows e macOS seguem como no README.
