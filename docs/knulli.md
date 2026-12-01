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

O controle do H700 é o `Deeplay-keys` (GUID `19000000010000000100000000010000`). As teclas do PC seguem as
**etiquetas** do aparelho (X = botão A), com os índices do `es_input.cfg`: A = `b3`, B = `b4`, X = `b6`, Y = `b5`. O
provision grava essa linha (`PAD_MAPPING` no perfil) para o studio-pad, e o EmulationStation confirma com o A e volta
com o B, como no aparelho.

Nos ports, o KNULLI mapeia por **posição**: o `/tmp/gamecontrollerdb.txt` que ele gera, e que o PortMaster passa aos
ports, diz `b:b3, a:b4`. O SDL chama de `a` o botão de baixo (o do Xbox), que no Anbernic tem a etiqueta B. Então o
botão A (tecla X) chega aos ports como SDL `b`, igual num RG28XX de verdade. Um port que mostra o nome SDL (como o
`love-teste`) mostra "b" para o A. Não é erro do portbench.

## Teclas na VM

O teclado do PC vira o controle `Deeplay-keys` ([guest/keymap.conf](../guest/keymap.conf); clique na tela da VM
antes). Os botões do aparelho e as combinações do KNULLI (Batocera), com o **Hotkey** (o botão `guide`) segurado:

| PC | botão |
|---|---|
| setas | direcional |
| X / Z | A / B |
| S / A | X / Y |
| Q / W | L1 / R1 |
| 1 / 2 | L2 / R2 |
| ENTER / BACKSPACE | Start / Select |
| **ESC** | **Hotkey** |
| I J K L | analógico esquerdo |
| T F G H | analógico direito |

| no jogo (RetroArch; `retroarchcustom.cfg` do KNULLI) | PC |
|---|---|
| **sair do jogo** | segure **ESC** e aperte **ENTER** (Hotkey + Start) |
| menu do RetroArch | ESC + Z (Hotkey + B) |
| salvar estado | ESC + A (Hotkey + Y) |
| carregar estado | ESC + S (Hotkey + X) |
| trocar o slot do estado | ESC + ↑ / ↓ |
| voltar no tempo / avançar rápido | ESC + ← / → |
| captura de tela | ESC + Q (Hotkey + L1) |

Nos ports, o PortMaster usa os próprios atalhos (em geral, Select + Start fecha o port).

Na interface, o botão de teclado no topo mostra estas tabelas para a VM selecionada: os atalhos vêm de
`profiles/<perfil>/atalhos.txt` (um por linha: ação, TAB, teclas) e o controle, de `guest/keymap.conf`.

## PortMaster

O KNULLI traz só o instalador (`/usr/share/portmaster`). `portbench portmaster knulli` (ou o menu ⋮ → Instalar/
atualizar o PortMaster) instala o oficial como esse instalador faria: a pasta em
`/userdata/system/.local/share/PortMaster` (o `$XDG_DATA_HOME` do Batocera, onde o `PortMaster.sh` e os ports a
procuram), com o override `PortMaster/batocera` (o `control.txt` com `directory="userdata/roms"`), e o
`PortMaster.sh` em `/userdata/roms/ports`. Uma pasta `PortMaster` deixada em `roms/ports` por um portbench antigo é
removida: com ela, o `control.txt` genérico procurava `/roms/ports/PortMaster`, que não existe no KNULLI. Depois o
EmulationStation reinicia para ele aparecer em Ports. O reinício roda fora da sessão SSH (`setsid`): o `S31emulationstation` inicia o
`emulationstation-standalone` em segundo plano, e como filho do SSH ele morria quando a sessão fechava. O ES ficava
em loop ou não voltava. Se isso acontecer (portbench antigo), reinicie a VM ou rode:
`./portbench ssh knulli 'setsid /etc/init.d/S31emulationstation restart </dev/null >/dev/null 2>&1 &'`.

## Bateria

O `charger` do boot e o KNULLI leem `/sys/class/power_supply/axp2202-battery`. A bateria virtual usa esse
nome, e o carregador é `axp2202-usb`. Com o carregador ligado, o `charger` do `rcS` mostra a tela de
carregamento e espera o botão de energia ("Press Power Button to Boot"). A bateria virtual começa desligada do
carregador, então o boot segue direto.

O número na tela vem do `batteryplus` (`S21batteryplus-daemon`, modo `voltage`), que calcula a carga pela tensão e a
grava em `/tmp/battery.percent`. Três coisas dele explicam o "travado em 4%" das primeiras versões:

* **guarda estado entre boots**: ao desligar, grava o número visível e a média da tensão em
  `/userdata/system/configs/batteryplus/batteryplus-restore.state`, e o restaura no boot seguinte, acima da tensão lida;
* **descarregando, o número nunca sobe** (só desce, e devagar: é suavizado);
* **o `rcS` roda os serviços em paralelo** (menos S00–S12): o `S21` lia a bateria antes do `battery.sh` do `launch.sh`
  (`S30portbench`), via a tensão padrão do `test_power` (3300, "4%") e guardava esse número para sempre.

Correções: o init da VM (`lib/knulli-init.sh`) roda `battery.sh --once` antes do `rcS`, para a carga e a tensão salvas já
estarem no `test_power`; o `provision` apaga o estado salvo velho. A curva de tensão do perfil foi medida no próprio
`batteryplus` (com o mapa padrão, cheia em 4000 mV e vazia em 3250 mV), e a tela acompanha a bateria virtual (95%→96%,
70%→67%, 45%→45%, 20%→20%). Como o número não sobe sem carregador, `portbench battery knulli <carga>` recomeça o
`batteryplus` do zero depois de mudar a carga (`BATTERY_SET_AFTER` no perfil).

Com 0% na tela, o próprio KNULLI desliga, como o aparelho, mesmo com a bateria virtual em outro valor.

## Estado

Testado: boot pelo init do portbench, Dropbear, EmulationStation com o Mesa virgl e o SDL do portbench,
controle (o ES passa `Deeplay-keys` com 16 botões, 1 direcional e 4 eixos aos emuladores), um jogo de C64 no
RetroArch (`vice_x64`) com imagem, controle e som (PipeWire no virtio-snd, tocando), e a instalação do PortMaster.
Ainda não testado: um port pelo PortMaster.

## Abrir e fechar ports sem o menu (portbench agente)

O EmulationStation do KNULLI tem a API HTTP do Batocera em `127.0.0.1:1234` (o `install.sh` do love-teste já usa
`/reloadgames`), e é o único dos três CFWs com essa API em que ela está inteira. O perfil usa:

* `/launch` para abrir (o próprio ES abre o port, pelo `emulatorlauncher`, como no menu). Se o ES ainda não lista o
  port (recém-instalado), antes vem `/reloadgames` e a espera até ele aparecer em `/systems/ports/games`: o
  recarregar é assíncrono, e um `/launch` antes disso não abre nada;
* `/runningGame` para saber o que roda;
* `/emukill` para fechar (chama o `knulli-es-swissknife --emukill`).

Testado com um port mínimo, inclusive com espaço no nome. O love-teste abre, mas sai logo nesta VM porque o PortMaster
não estava instalado (falta o `control.txt`).
