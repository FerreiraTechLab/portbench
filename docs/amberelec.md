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
* `SELFTEST=0`: o `kmscube` e o `testgles2` do overlay comum são do Debian 13.

## Controle

* O RG351MP usa o driver `odroidgo3-joypad`, que aparece como **`GO-Super Gamepad`**: é o nome do `es_input.cfg` do
  EmulationStation e do `/usr/config/SDL-GameControllerDB/gamecontrollerdb.txt`. O `studio-pad` cria o dispositivo
  com essa identidade, e o `launch.sh` cria o `/dev/input/by-path/platform-odroidgo3-joypad-event-joystick`
  (`PAD_BYPATH`), como no dArkOS do mesmo aparelho.

## SSH, bateria, desligar

* `sshd.service` só sobe com `ssh` na linha do kernel (`ConditionKernelCommandLine=|ssh`) ou com
  `/storage/.cache/services/sshd.conf`. Chaves de host em `/storage/.cache/ssh`; a chave da bancada vai para
  `/storage/.ssh` (o home do root é `/storage`). Porta padrão 2225 (cada VM tem a sua no `vm.conf`).
* O `battery.sh` (aviso de bateria fraca) lê `/sys/class/power_supply/battery/{capacity,status}`
  (`BATTERY_NAME=battery`). O nome do carregador (`rk817-charger`) segue o do ROCKNIX no mesmo SoC; não confirmado.
* Desligar: `systemctl poweroff` (`HALT_CMD`).

## PortMaster

* Vem dentro do sistema, em `/portmaster`, que aparece como `/storage/roms/ports/PortMaster` (link do squashfs).
  O `portbench bench` usa o 7-Zip de lá (`BENCH_7Z`).

## Estado

| | |
|---|---|
| Inspeção da imagem | ✅ partições, initramfs, gancho de boot, GL, controle, SSH, bateria |
| Mesa do Debian 12 | ⏳ compilado pelo `portbench overlay amberelec` |
| Boot na VM | ⏳ ainda não testado |
