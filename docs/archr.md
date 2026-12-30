# Arch R na VM: o que foi descoberto

Notas da inspeção de `ArchR-R36S.aarch64-20261127-original.img` (Arch R 3.1.2, de 27/11/2026).
Explicam por que cada passo de `profiles/archr/provision.sh` existe.

O Arch R é um derivado do ROCKNIX: o mesmo boot (`boot.scr`, `KERNEL` com initramfs embutido), o mesmo
autostart, os mesmos quirks por aparelho e o sway como compositor. Muda a base (Arch Linux, `ID_LIKE=arch`),
o sistema (um ext4 gravável em vez do squashfs) e o frontend (`archr-launcher`, no lugar do EmulationStation).

> **Confirmado no 1º boot (30/11/2026):** o archr-launcher abre, o controle navega, a bateria virtual aparece
> no canto, a ARCHR_ROMS monta em exFAT em `/storage/roms` e os quirks do R36S se aplicam. O boot leva cerca de
> 2,5 min na VM (CPU emulada). Os itens ainda marcados com ⏳ não foram testados.

## Imagem

| Partição | Rótulo | Tipo | Conteúdo |
|---|---|---|---|
| p1 | ARCHR | FAT32, 256 MiB | `KERNEL` (com o initramfs), `dtbs/`, `extlinux/`, `boot.scr` |
| p2 | ARCHR_ROOT | ext4, 6 GiB (tipo MBR `da`) | o sistema, gravável |
| p3 | STORAGE | ext4, 32 MiB | os dados; `/storage` é o home do root |
| p4 | ARCHR_ROMS | exFAT | não existe na imagem: o 1º boot cria (ver abaixo) |

## Boot

* `extlinux.conf`: `boot=LABEL=ARCHR root=LABEL=ARCHR_ROOT disk=LABEL=STORAGE`. O kernel sozinho não resolve
  `LABEL=`: quem resolve é o initramfs.
* O initramfs vem embutido no `KERNEL` e comprimido com **zstd** (o ROCKNIX usa LZO, o AmberELEC gzip). O
  `lib/initramfs.py` passou a reconhecer zstd.
* O init (LibreELEC) monta `root=` em `/sysroot` como ext4 gravável. Só sem `root=` ele procuraria um SYSTEM.
* SSH: o `sshd.service` só sobe com `ssh` na linha de comando do kernel ou com `/var/lib/archr/services/sshd.conf`.
  O perfil passa `ssh`.

## 1º boot = partição de ROMs

`fs-resize` (com `/storage/.please_resize_me`) faz o layout novo do Arch R, com as contas de
`/usr/lib/archr/roms-partition`:

* a STORAGE (p3) vai até 8 GiB depois do início dela (`ROMS_STORAGE_MIB=8192`), alinhada em 2048 setores;
* o resto vira a p4 exFAT `ARCHR_ROMS` (cluster de 32K, tipo MBR 7), montada em `/storage/roms` para um PC ler os
  jogos. Cartões pequenos demais (menos de 2 GiB para as ROMs) ficam no layout antigo, ROMs no ext4.

Duas armadilhas para a VM:

1. **O `fs-resize` se recusa a rodar se `/storage/.config` ou `/storage/.cache` já existirem**, e o provision cria
   o gancho em `/storage/.config/autostart`. Por isso o `profile_new_disk` faz o mesmo layout no PC e apaga a
   marca `.please_resize_me`. Diferença: o Arch R também regera os UUIDs do ext4 e o serial da FAT; o provision
   não regera.
2. **O initramfs só monta a `ARCHR_ROMS` quando a STORAGE é `mmcblk*p3`, `nvme*p3`, `loop*p3` ou `sd[a-z]3`.** Com
   o disco virtio ela seria `vda3`, e as ROMs ficariam no ext4 sem aviso. O perfil usa `DISK_BUS=ahci`: o disco
   entra por SATA e vira `/dev/sda` (o kernel da VM já tem `SATA_AHCI`; o virtio-scsi não está compilado).

ExFAT importa para testar ports: não guarda permissões nem dono, como no aparelho.

## Gráfico

* O Mesa do Arch R é o **26.2.7**, só com **panfrost** (inclusive o Vulkan, `libvulkan_panfrost`), sob glvnd e
  com plataformas wayland e x11. Ele também traz o blob **libmali** (`/usr/lib/mali`).
* O `003-gpudriver` (`/usr/bin/gpudriver --start`) escolhe o driver por `gpu.driver` (padrão `libmali`):
  * libmali: carrega o `mali_kbase` e monta as bibliotecas do blob por cima das do Mesa (bind mount);
  * panfrost: desfaz essas montagens e carrega o `panfrost`;
  * se o escolhido não se liga à GPU, tenta o outro.
  Na VM, nenhum dos dois se liga (não há GPU Mali): ele tenta o libmali, cai para o panfrost (que desfaz as
  montagens do blob e sai na hora, sem módulo) e segue com o Mesa. O `/storage/.config/gpudriver.log` termina em
  `fallback to panfrost ALSO FAILED — system will run software-rendered`: é esperado, o Mesa do portbench entra
  logo depois.
* O gancho do portbench (`/storage/.config/autostart/000-portbench`) roda depois do gpudriver e antes da interface,
  e monta o Mesa do portbench (`overlay/mesa.sh`, mesma versão 26.2.7, com virgl, wayland/x11 e GLES 1) por cima do
  `/usr/lib`, a partir de `/storage/.portbench/usr/lib`. A raiz do Arch R não é alterada.
* Tela: o `111-sway-init` acha a GPU pelo nome do conector (`DP|HDMI|DSI`). O perfil apresenta o conector como
  `DSI-1` (`virtio-gpu-connector-type.patch`), como o painel do R36S.

## Aparelho, controle e bateria

* O aparelho vem do `model` do device tree (`/etc/profile.d/002-autostart`): o perfil gera o dtb da máquina virt
  com `model = "Game Console R36S"` e os quirks de `quirks/devices/Game Console R36S` se aplicam.
* Controle: `r36s_Gamepad`, GUID `19003982010000008811000088010000`, a mesma linha do ROCKNIX em
  `/usr/config/SDL-GameControllerDB/gamecontrollerdb.txt`.
* Bateria: `/sys/class/power_supply/battery`; carregador `rk817-charger`. O Arch R tem um
  `archr-battery-guard.service` próprio. ⏳ Ver como ele reage à bateria virtual em nível baixo.

## PortMaster

* O Arch R traz o PortMaster **dentro da imagem** (`/usr/config/PortMaster/release/PortMaster.zip`, versão
  2026.04.01-1426, com o runtime do Love 11.5). Na 1ª vez que ele é aberto pelo launcher (Tools > PortMaster), o
  `portmaster_prepare` o extrai em `/storage/roms/ports/PortMaster` (exFAT) e copia o `control.txt`, o
  `mod_ArchR.txt` e o `libgl_ArchR.txt` do Arch R. Por isso o perfil não define `PORTMASTER_DIR`: o
  `portbench portmaster` instalaria o genérico, sem esses arquivos.
* Ao abrir, ele oferece atualizar e baixa o catálogo (cerca de 94 MB). Mostra "CFW: ArchR (20261127)" e
  "Device: rg351mp" (o nome que o PortMaster do Arch R dá ao R36S).
* Testado (30/11/2026): o `examples/love-teste` instalado em `/storage/roms/ports` aparece na aba Ports do
  launcher, abre pelo `runemu.sh` do Arch R e roda com Mesa 26.2.7 (virgl), 640x480, e o `r36s_Gamepad` como
  gamepad. A etiqueta A chega ao jogo como SDL `a` (botão cru `b1`, pela linha do próprio Arch R). START+BACK fecha
  e o launcher volta.
* O launcher só relê a lista de ports quando um jogo termina: um port copiado para `/storage/roms/ports` (por SSH,
  pela rede ou pelo PC) aparece depois de abrir e fechar qualquer jogo. O menu da aba (Y) não tem "atualizar lista".
* O love-teste leva alguns segundos para abrir (CPU emulada): a tela fica preta antes de o Love desenhar.

## Abrir e fechar ports sem o menu (portbench agente)

* O `archr-launcher` não aceita jogo por linha de comando (`--windowed`, `--window-size`, `--check-module`,
  `--roms-migrate-screen`) e ignora `SIGTERM` e `SIGINT`. Ele só sai quando o usuário escolhe um jogo: grava
  `game <comando>` em `/run/archr-launcher/next` e sai com 0; a `archr-launcher-session` roda o comando num escopo
  do systemd (`archr-game-N.scope`) e reabre o launcher depois.
* Para um port, o comando é `/usr/bin/runemu.sh "$ARCHR_ROM" -Pports --core=portmaster --emulator=portmaster
  --controllers=`, com `ARCHR_ROM`, `ARCHR_BASENAME` e `ARCHR_SYSTEM` exportados.
* `profiles/archr/abrir-port.sh` (o `PORT_OPEN` do perfil) faz o mesmo que a sessão: para a
  `archr-launcher-session`, roda esse comando num escopo com o ambiente do launcher (`/proc/<pid>/environ`) e
  inicia a sessão de novo quando o jogo termina. O código de saída fica em `/run/portbench/port-exit`.
* O port rodando sai de `/run/archr/current-game` (gravado pelo `runemu.sh`); para fechar, o `archr-port-stop`
  oficial. Fechado assim, o `runemu.sh` sai com 1.
* Testado (01/12/2026) com o love-teste e o KMP: rodam em tela cheia (o `portmaster_sway_fullscreen.sh` do Arch R
  age normalmente) e o launcher volta depois de `fechar`.

## Tela por D-Bus congelada

Com a interface do portbench aberta e a VM fora de vista, as trocas de quadro do sway passaram a falhar com
`Atomic commit failed: Device or resource busy` e a imagem parou (as teclas chegavam, a captura não mudava). O
QEMU espera cada ouvinte da tela confirmar o quadro. Fechar a interface destravou na hora. Ver o `AGENTS.md`.

## iwd (Wi-Fi) e o kernel

O `iwd.service` do Arch R falhava em todo boot: o `iwd` pede ao kernel criptografia pela API de sockets (`AF_ALG`) e
pelo `keyctl` (`CONFIG_CRYPTO_USER_API_HASH`, `_SKCIPHER`, `CONFIG_KEY_DH_OPERATIONS`, AES, DES, MD5, SHA1/256/512,
HMAC, CMAC, CBC, ECB), e o kernel genérico não tinha. Ele saía com 1 antes de procurar placa Wi-Fi, o systemd tentava
5 vezes (`Restart=on-failure`) e cada falha disparava o `archr-error-report`. O aparelho tem essas opções.

Desde 29/12/2026 elas estão em `kernel/virt.config` (todas embutidas). Com o kernel da `v0.1.0-teste4`
(`1cc05fa37fee`) a criptografia passou: o `iwd` subiu sem a lista de opções faltando e sem reinícios. Mas saiu logo em
seguida, com sucesso: `Module rfkill failed to start: -2` (sem `/dev/rfkill`, o `CONFIG_RFKILL` era módulo, e o
portbench não instala módulos), e o daemon inteiro encerra ("D-Bus disconnected, quitting" é só o caminho de saída).
Como saía com 0, o `Restart=on-failure` já não repetia, e o laço tinha acabado. O `RFKILL` embutido entrou em seguida
(`v0.1.0-teste5`, `ce4e7b9faa45`). Com ele, o `rfkill` passou e o `iwd` parou no passo seguinte: `Failed to obtain
nl80211` e `Module frame_xchg failed to start: -5`, porque o `CFG80211` também era módulo (o "Found nl80211 interface"
do `-d` enganava). O `CFG80211` embutido entrou depois (58 opções em `=y` no `olddefconfig`, identidade
`f3ef43aa92ac`, na `v0.1.0-teste6`). Testado em 30/12/2026 com o artefato do workflow: o `iwd` ficou `active`, com
`NRestarts=0` e o `iwctl` respondendo, e o boot terminou (`degraded` só pelo `archr-modules-firewall`, sem relação).
Sobrou um aviso, `MD4 support not found, skipping` (o EAP-MSCHAPv2 do Wi-Fi corporativo); o `CRYPTO_MD4` embutido
entrou em seguida (59 opções, identidade `216f4d890249`, ainda sem release).
Vale para VMs já criadas no próximo boot, depois de baixar o kernel de uma release com a identidade nova; não precisa
provisionar de novo.

## Pendências

* `archr-battery-guard` com a bateria virtual em nível baixo.
* Calibrar `BENCH_REF_*` e a curva da bateria no R36S/R36H.

## IPv6 nas redes virtuais

O `/etc/sysctl.d/99-archr-networking.conf` do Arch R liga `net.ipv6.conf.all.forwarding` e põe `accept_ra = 2` só em
`all` e `default`. A `eth0` da VM (virtio, embutida no kernel) já existe quando o sysctl roda e ficaria com
`accept_ra = 1`; com `forwarding` ligado, o kernel ignoraria os anúncios do roteador, e os cenários `dual-stack` e
`ipv6` não dariam endereço. No aparelho, o Wi-Fi é configurado pelo `iwd`, que trata os anúncios por conta própria
(`accept_ra=0` na `wlan0`), então ele pega IPv6 mesmo com o `forwarding` (informação do desenvolvedor, que vai tirar
o `forwarding` num próximo update). Para a VM aceitar os anúncios como o aparelho, o perfil passa `sysctl.net.ipv6.conf.eth0.accept_ra=2` (e o mesmo para `default`) em
`KERNEL_ARGS`: o kernel aplica antes do init, sem tocar na raiz. Vale para VMs já criadas no próximo boot, sem
provisionar de novo. Resultados na [matriz](matriz-redes.md#dual-stack-e-ipv6-e11).
