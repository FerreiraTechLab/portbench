# AmberELEC na VM: o que foi descoberto

Notas da inspeção de `AmberELEC-RG351MP.aarch64-20230203.img`. Explicam por que cada passo de
`profiles/amberelec/provision.sh` e do `profile.conf` existe. O AmberELEC é da família EmuELEC/LibreELEC (como o
ROCKNIX) e serve aos Anbernic RG351P/M/V/MP e RG552; esta imagem é a do **RG351MP** (Rockchip RK3326, Cortex-A35).

A imagem foi inspecionada sem montar nada: `sfdisk` (partições), `mtools` (FAT), `unsquashfs` (sistema) e `debugfs`
(STORAGE).

## Imagem

| Partição | Rótulo | Tipo | Conteúdo |
|---|---|---|---|
| p1 | AMBRELC | FAT32, 2 GiB | `KERNEL` (com o initramfs embutido), dtbs do RG351MP, `SYSTEM` (squashfs), `extlinux/`, `boot.ini` |
| p2 | STORAGE | ext4, **32 MiB** | vazia, com `.please_resize_me`: o AmberELEC a expande no 1º boot (`fs-resize`) |

* Mesmo layout do ROCKNIX. A linha do kernel original monta por UUID (`boot=UUID=0302-0832 disk=UUID=345c…`); o
  perfil usa os rótulos (`boot=LABEL=AMBRELC disk=LABEL=STORAGE`), que o init também aceita.
* O `extlinux.conf` já liga o `ssh` na linha do kernel; o perfil repete (`KERNEL_ARGS`), porque usa a sua linha.
* **O portbench não altera o squashfs nem a p1.** O `provision` trabalha só na STORAGE (`ROOT_PART=2`).

## Boot

* **O `SYSTEM` é squashfs com compressão LZO.** O kernel da VM precisa de `SQUASHFS_LZO` (`kernel/virt.config`); sem
  ele, o init para em `Could not mount /flash/SYSTEM` e abre um shell de emergência (sem SSH: desligue com
  `portbench stop amberelec --forcar`, ou o segundo clique no ■ da interface).
* O initramfs vem **embutido no `KERNEL` em gzip** (no ROCKNIX é LZO). `lib/initramfs.py` procura LZO, gzip e xz,
  descompacta e guarda o cpio em `<vm>/amberelec-initramfs.cpio`; o QEMU o passa com `-initrd` (`INITRD`).
  O kernel também embute um cpio vazio de 40 bytes, que o script descarta.
* O init monta o `SYSTEM` como `/` e a STORAGE em `/storage`. Depois, o `mount_games` procura uma partição de jogos
  em **caminhos fixos de `mmcblk`** (`mmcblk1p3`, `mmcblk1p1`, `mmcblk1`, `mmcblk0p3`). Na VM o disco é `vda`: não
  acha nada, e `/storage/roms` fica sendo uma pasta da própria STORAGE (no aparelho, uma partição exFAT/ext4).
* O device tree não importa aqui: só o `emuelec-utils` lê o `compatible`, e só para Amlogic (`g12b`).
  O `model` do dtb do aparelho é `Anbernic RG351MP`.

## Disco novo: a STORAGE cresce no PC

Como no ROCKNIX: o `profile_new_disk` expande a STORAGE até o fim do disco (`sfdisk` + `resize2fs`) e apaga o
`.please_resize_me`. Num pendrive lento, demora alguns minutos.

## Sem `/opt`

A raiz do AmberELEC (squashfs) não tem `/opt`, e não dá para criá-la. Os arquivos do portbench ficam em
`/storage/.portbench/studio` (`STUDIO_HOST=/.portbench/studio` na STORAGE, `STUDIO_GUEST` dentro da VM). O
`launch.sh` e o `battery.sh` acham a própria pasta, e o `portbench battery` usa o `STUDIO_GUEST`.

## Gancho no boot

* `amberelec-autostart.service` roda `/usr/bin/autostart.sh`, que chama **`/storage/.config/custom_start.sh before`**
  antes de iniciar o EmulationStation (`systemctl start emustation`) e `... after` no fim.
* O `/storage/.config` é populado no 1º boot pelo `userconfig-setup` com `rsync --ignore-existing` do
  `/usr/config` (só se não houver `/storage/.configured`). Então o `custom_start.sh` que o portbench cria antes do
  1º boot **não é sobrescrito**, e o resto da configuração é copiado normalmente. O original só tem exemplos
  comentados. Num disco já usado, o `provision` só acrescenta a linha no `before`.
* O `before` chama `/storage/.portbench/start.sh`: monta o Mesa por cima do `/usr/lib` e inicia o `launch.sh`.

## Gráfico: glibc 2.36 e o blob Mali

* O AmberELEC tem **glibc 2.36** e libstdc++ **GLIBCXX_3.4.30** (gcc 12). O overlay comum do portbench é do
  Debian 13 e exige glibc 2.38: **nada dele roda aqui**, a não ser o `studio-pad`, que agora é estático.
* Não há Mesa: `libEGL`, `libGLESv2` (e `v1_CM`, `v3`) apontam para o **`libmali.so.1`**. O SDL é o **2.26.2**, com
  KMSDRM. O EmulationStation é ligado ao `libEGL.so` (o nome sem versão) e escolhe o GLES pelo SDL.
* O portbench compila um **Mesa 23.3.6** com virgl + GLES 1/2, **sem glvnd** (o AmberELEC não tem libglvnd: o Mesa
  precisa fornecer o `libEGL` direto), num container **Debian 12**, que tem a mesma glibc e o mesmo libstdc++
  (`OVERLAY_EXTRA="amber-mesa:23.3.6:/usr::bookworm:nao"`, `portbench overlay amberelec`). Ele fica em
  `/storage/.portbench/usr/lib` e cobre o `/usr/lib` com um overlayfs no boot, como no ROCKNIX.
* **O `libmali` é EGL + GLES + GBM numa biblioteca só**, e há programas que contam com isso:
  * o SDL do AmberELEC carrega o EGL pelo nome **`libmali.so.1`** (e o GLES 1 por `libGLES_CM.so.1`). Com esses
    nomes ainda no Mali, o SDL usava o EGL do Mali e o EmulationStation o do Mesa: `EGL_BAD_DISPLAY` e SIGSEGV
    em "Creating window";
  * o EmulationStation é ligado só ao `libEGL.so` e usa as funções do GLES 2 direto: com o Mesa, morria com
    `undefined symbol: glGetString`.

  Por isso o Mesa sem glvnd traz uma **`libmali-compat.so`** sem código, que só depende de `libEGL.so.1`,
  `libGLESv2.so.2`, `libGLESv1_CM.so.1` e `libgbm.so.1` do Mesa. `libEGL.so`, `libmali.so` e `libmali.so.1` apontam
  para ela; `libGLES_CM.so*` para o `libGLESv1_CM` e `libGLESv3.so*` para o `libGLESv2` (`overlay/inner-mesa.sh`).
  Resultado: o EmulationStation desenha com **OpenGL ES 3.2, Mesa 23.3.6 (virgl)**.
* `SELFTEST=0`: o `kmscube` e o `testgles2` do overlay comum são do Debian 13.

## Controle

* O RG351MP usa o driver `odroidgo3-joypad`, que aparece como **`GO-Super Gamepad`**: é o nome do `es_input.cfg` do
  EmulationStation e do `/usr/config/SDL-GameControllerDB/gamecontrollerdb.txt`. O `studio-pad` cria o dispositivo
  com essa identidade, e o `launch.sh` cria o `/dev/input/by-path/platform-odroidgo3-joypad-event-joystick`
  (`PAD_BYPATH`), como no dArkOS do mesmo aparelho.

## Áudio: sem dmix

* O AmberELEC manda a saída padrão do ALSA para um **dmix** (`/storage/.config/asound.conf`). O dmix escreve no
  buffer da placa por mmap sem avançar o `appl_ptr`, e o `virtio-snd` do kernel 6.x só envia ao QEMU o que o
  `appl_ptr` já cobriu: na VM, a placa fica `RUNNING` com `hw_ptr` e `appl_ptr` parados em 0 e nada toca.
* **E trava o lançamento de jogos:** ao abrir um port, o EmulationStation fecha o áudio e espera a thread do SDL
  (`SDLAudioP2`), presa num `poll` na placa que nunca volta. Todas as threads do ES ficam em `futex_wait_queue`,
  a tela fica preta e o port nem é lançado.
* Como no perfil dArkOS, o `provision` troca o `asound.conf` por uma saída direta na placa (`plug` -> `hw:0,0`), e
  guarda o original em `/storage/.portbench/orig/asound.conf`. Com isso a placa avança (`RW_INTERLEAVED`) e os jogos
  abrem. Perde-se a mistura de dois programas tocando ao mesmo tempo (ver docs/fidelidade.md).

## SSH, bateria, desligar

* `sshd.service` só sobe com `ssh` na linha do kernel (`ConditionKernelCommandLine=|ssh`) ou com
  `/storage/.cache/services/sshd.conf`. Chaves de host em `/storage/.cache/ssh`; a chave da bancada vai para
  `/storage/.ssh` (o home do root é `/storage`). Porta padrão 2225 (cada VM tem a sua no `vm.conf`).
* O `battery.sh` (aviso de bateria fraca) lê `/sys/class/power_supply/battery/{capacity,status}`
  (`BATTERY_NAME=battery`). O nome do carregador (`rk817-charger`) segue o do ROCKNIX no mesmo SoC; não confirmado.
* Desligar: `systemctl poweroff` (`HALT_CMD`).

## PortMaster

* **Não vem instalado.** `/portmaster` é um link para `/roms/ports/PortMaster` (= `/storage/roms/ports/PortMaster`),
  que não existe num disco novo: nesta versão, o usuário instala o PortMaster à mão.
* **`portbench portmaster <vm>`** (ou, na interface, menu ⋮ da VM → Instalar/atualizar o PortMaster), com a VM
  ligada: o PC baixa o zip oficial mais recente, prepara (`lib/portmaster.py`) e manda para a VM num tar pelo SSH
  (`PORTMASTER_DIR=/storage/roms/ports`); depois reinicia o EmulationStation (`PORTMASTER_AFTER`). A preparação:
  * **permissões:** o zip não marca os binários como executáveis (`love.aarch64`, `gptokeyb`, `7zzs`...), e o
    `unzip` do BusyBox nem preserva as que ele marca; sem isso, o PortMaster sai na hora
    (`love.aarch64: Permission denied`). Todo arquivo ELF ou com `#!` vira executável, como no instalador oficial;
  * **`PortMaster.sh` na raiz de `ports`:** é o que o `gamelist.xml` do PortMaster aponta (`./PortMaster.sh`), e o
    que o menu mostra em Ports. Sem ele, o EmulationStation avisa `File "/storage/roms/ports/PortMaster.sh" does not
    exist`. O script acha a pasta do PortMaster sozinho.
* **Tela preta (SDL `offscreen`):** o `pugwash` (a interface) inicia o vídeo do SDL enquanto a abertura do PortMaster
  (Love) ainda é dona do DRM, e só depois a manda sair. O SDL 2.26 descarta a tela de que não consegue virar o dono
  (`SDL_KMSDRM_REQUIRE_DRM_MASTER`, padrão 1) e cai no `offscreen`: no log, `Display size: 1024x768`. Na VM, mais
  lenta, isso acontece sempre. O `start.sh` do portbench põe `SDL_KMSDRM_REQUIRE_DRM_MASTER=0` no
  `/storage/.config/emulationstation/scripts/es_env.sh` (ambiente do EmulationStation e dos ports que ele abre);
  com isso, `Display size: 640x480` e a interface aparece.
* O `portbench bench` usa o 7-Zip do PortMaster (`BENCH_7Z`): só depois de instalado.

## Estado

| | |
|---|---|
| Boot | ✅ initramfs do próprio AmberELEC; SYSTEM (LZO) e STORAGE montados como no aparelho |
| Interface | ✅ EmulationStation com OpenGL ES 3.2, Mesa 23.3.6 (virgl), via `libmali-compat` |
| Rede / SSH | ✅ DHCP e DNS; SSH (porta própria de cada VM) |
| Controle | ✅ `GO-Super Gamepad` reconhecido pelo EmulationStation; `by-path` do `odroidgo3-joypad` |
| Bateria | ✅ carga vista pelo AmberELEC |
| PortMaster | ✅ `portbench portmaster` (zip oficial); interface na tela (640x480) com o `SDL_KMSDRM_REQUIRE_DRM_MASTER=0` |
| Ports | ✅ Angry Drunken Dwarves (runtime Python 3.11, baixado pelo PortMaster) aberto pelo menu do EmulationStation |
| Som | ✅ saída direta na placa (sem dmix) |

## Abrir e fechar ports sem o menu (portbench agente)

O EmulationStation do AmberELEC (um fork antigo do do Batocera) tem a API HTTP em `127.0.0.1:1234`, mas incompleta:

* `/launch`, `/reloadgames` e `/systems/ports/games` funcionam: o perfil abre pelo próprio ES, como o ROCKNIX e o
  KNULLI (com `/reloadgames` e espera quando o port é novo);
* `/runningGame` não existe (404);
* `/emukill` responde 200, mas não fecha ports.

O `profiles/amberelec/port.sh` (instalado em `/storage/.portbench/studio`) cuida do resto. O ES roda o port como
`/usr/bin/bash <.sh> -Pports ...` (o comando do `es_systems.cfg`), e o `-P` marca o fim do nome, que pode ter espaços.
`rodando` lê esse processo; `fechar` encerra a árvore dele (TERM, depois KILL), como o atalho de sair, e o ES volta
sozinho. Testado com o love-teste (virgl, `GO-Super Gamepad` com `gamepad=true`).

## IPv6 nas redes virtuais

A AmberELEC vem com o IPv6 desligado: o ConnMan grava `IPv6.method=off` em todo serviço de rede, e a `eth0` fica com
`disable_ipv6=1`. É configuração do CFW (o aparelho faz o mesmo), então o perfil não muda isso. Para testar os
cenários `dual-stack` e `ipv6`, religue na VM ligada; a escolha fica gravada no disco da VM:

```bash
./portbench agente ssh amberelec 'connmanctl services'          # ex.: ethernet_525400xxxxxx_cable
./portbench agente ssh amberelec 'connmanctl config ethernet_525400xxxxxx_cable --ipv6 auto'
```

Depois disso, o ensaio do E11 passou completo ([matriz](matriz-redes.md#dual-stack-e-ipv6-e11)).
