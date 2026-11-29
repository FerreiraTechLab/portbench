# KNULLI na VM

Inspecionado em `knulli-h700-rg28xx-scarab-20260511.img` (KNULLI Scarab, Batocera 42, buildroot 2024.11,
glibc 2.40). A imagem é a do RG28XX, mas o sistema é o mesmo da família H700; só o RetroArch e o DraStic
mudam (tela girada).

## A imagem

GPT com 4 partições:

| | nome | conteúdo |
|---|---|---|
| p1 | boot | Android bootimg: kernel 4.9.170 do aparelho + ramdisk (busybox 1.22) |
| p2 | env | ambiente do U-Boot |
| p3 | boot-resource (`KNULLI`, FAT32) | `boot/knulli` (o sistema, squashfs **gzip**, 1,9 GB), `knulli-boot.conf` |
| p4 | userdata (`SHARE`, ext4, 512 MiB) | `/userdata`: configurações, roms, saves |

O init do ramdisk monta a p3, monta `boot/knulli` como base de um overlay em RAM (tmpfs de 256 MB) e faz o
`switch_root`. Tudo o que é gravado fora de `/userdata` some no reboot, a não ser que se use o
`boot/overlay` do Batocera.

## Boot na VM

O kernel do aparelho não serve (`docs/fidelidade.md`). O init do ramdisk também não:

* carrega `/modules/squashfs.ko`, que é do kernel 4.9;
* abre um `/bin/ash` antes de montar: no aparelho ele sai sozinho, mas no console serial da VM fica
  esperando;
* espera `/dev/mmcblk0p3`.

O provision monta um initramfs (`<vm>/knulli-initramfs.cpio`) com o busybox e as bibliotecas do ramdisk do
próprio KNULLI (`lib/bootimg.py`) e troca o `/init` pelo [lib/knulli-init.sh](../lib/knulli-init.sh). Ele faz
o mesmo que o original, com `/dev/vda3` (ou `portbench.boot=`) e com a camada do portbench, descrita abaixo.

O kernel da VM precisa de `SQUASHFS_ZLIB` (em `kernel/virt.config`). Um `Image-virt` compilado antes disso não
monta o sistema: rode `./portbench kernel`.

A SHARE é achada pelo próprio KNULLI como "a partição depois da de boot" (`knulli-part`): `/dev/vda4`. O
provision já a estende até o fim do disco e desliga o `autoresize` do `knulli-boot.conf`.

## A camada do portbench

O `rcS` do KNULLI roda os `S??*` do `/etc/init.d` em segundo plano, um logo depois do outro. Um script
nosso que montasse o Mesa antes do `S31emulationstation` chegaria tarde. Por isso o init da VM monta a SHARE
(rw, em `/overlay/portbench-share`) e põe `/userdata/.portbench/root` como `lowerdir` entre o overlay em RAM e o
squashfs. O `S11share` monta a mesma ext4 de novo em `/userdata`, o que o Linux aceita.

| na SHARE | na VM | o que é |
|---|---|---|
| `.portbench/root/usr/lib/` | `/usr/lib/` | Mesa 23.3.6 (virgl, sem glvnd), `libmali-compat`, SDL 2.32.8 e `libdrm.so.2` |
| `.portbench/root/etc/init.d/S30portbench` | `/etc/init.d/S30portbench` | inicia o `launch.sh` |
| `.portbench/studio/` | `/userdata/.portbench/studio/` | `launch.sh`, `studio-pad`, bateria, `gamecontrollerdb.txt` |
| `system/.ssh/authorized_keys` | `/userdata/system/.ssh/` | chave da bancada (`/etc/dropbear` é um link para lá) |

Sem a camada, ou com a SHARE ilegível, o KNULLI sobe como no aparelho (sem gráfico na VM).

O `S02ldconfig` do boot refaz cada link `<SONAME>` para o arquivo de versão mais alta com aquele SONAME. Sem
cuidado, o `libEGL.so.1` voltava para o `libEGL.so.1.4.0` do Mali e o `libmali.so.0` para o blob, e o
EmulationStation reiniciava em loop. Por isso a camada esconde os originais que substitui (*whiteout* do overlayfs,
dispositivo 0/0). O provision monta o squashfs do disco e lista os arquivos reais de EGL, GLES, Mali, gbm, drm e
SDL que a camada não cobre com o mesmo nome.

## GPU e SDL

O KNULLI só traz o blob Mali (fbdev), sem `libdrm`. O `libEGL`, o `libGLESv2` e o `EmulationStation` ligam em
`libmali.so.0`. Como no AmberELEC, vai o Mesa sem glvnd compilado no Debian 12, e o `libmali-compat.so`
responde pelos nomes do Mali, incluindo `libmali.so.0`.

O SDL do KNULLI (2.32.8) tem os patches do Batocera, mas só o driver de vídeo `mali`. O EmulationStation usa
quatro funções que só existem com esses patches (`SDL_JoystickDevicePathById`,
`SDL_Joystick{Axis,Button,Hat}EventCodeById`), então o SDL do overlay comum (2.28.5, oficial) não serve. O
`portbench overlay knulli` compila o mesmo SDL 2.32.8 com os patches de `board/batocera/patches/sdl2` do
[knulli-cfw/distribution](https://github.com/knulli-cfw/distribution), fixados no commit `d0e0324` (branch
`knulli-main`, o último antes da imagem). Fica de fora só o do Raspberry Pi, que mexe no vídeo `rpi`. O build
usa `--enable-video-kmsdrm --disable-video-mali`. O arquivo tem o mesmo nome do original
(`libSDL2-2.0.so.0.3200.8`), então o cobre e o `ldconfig` do boot não volta para o dele.

## Gamepad

O controle do H700 é o `Deeplay-keys` (GUID `19000000010000000100000000010000`), com o mapeamento interno do
`es_input.cfg`. O KNULLI não traz a linha dele num `gamecontrollerdb` (o Batocera gera os mapeamentos a partir
do `es_input.cfg`). O provision grava uma (`PAD_MAPPING` no perfil) com os mesmos índices, e o studio-pad cria
o controle com essa identidade.

## Bateria

O `charger` do boot e o KNULLI leem `/sys/class/power_supply/axp2202-battery`. A bateria virtual usa esse
nome, e o carregador é `axp2202-usb`. Com o carregador ligado, o `charger` do `rcS` mostra a tela de
carregamento e espera o botão de energia ("Press Power Button to Boot"). A bateria virtual começa desligada do
carregador, então o boot segue direto.

## Ainda não testado

Nada disto foi ligado ainda: boot, Dropbear, EmulationStation com o Mesa e SDL do portbench, áudio
(PipeWire com o virtio-snd) e o `fbset` que o `rcS` roda para o RG28XX.
