# dArkOS na VM: o que foi descoberto

Notas da inspeção de `dArkOS_RG351MP_trixie_11182026.img` e dos primeiros boots no QEMU.
Explicam por que cada passo de `profiles/darkos/provision.sh` existe.
A imagem do RG351MP é a mesma que os clones R36S/R36H usam (Rockchip RK3326, Cortex-A35).

## Imagem

| Partição | Rótulo | Tipo | Conteúdo |
|---|---|---|---|
| p1 | BOOT | FAT32, 100 MiB | kernel BSP, dtb, `boot.ini`, `firstboot.sh`, `expandtoexfat.sh`, `fstab.exfat` |
| p2 | ROOTFS | **btrfs** (`compress=lzo`), 7,3 GiB | o sistema (~5 GiB usados) |
| p3 | EASYROMS | FAT32, 300 MiB | vira exFAT no 1º boot |

* O kernel da VM precisa de **`BTRFS_FS=y`**: sem initramfs, ele não carrega módulos.
* MBR, não GPT. Por isso o `lib/provision.sh` só roda `sgdisk -e` em disco GPT.

## Userland

* **Debian 13 trixie**, a mesma base do overlay do portbench (glibc, libstdc++ e Mesa iguais).
* **systemd** (não BusyBox). O frontend é o `emulationstation.service` (EmulationStation-fcamod, usuário `ark`).
* Usuário `ark` (uid 1000, sudo sem senha). Os ports rodam como `ark`, não como root.
* SSH: OpenSSH do Debian (`ssh.service`), que não vem habilitado.

## Primeiro boot = expansão das partições

`firstboot.service` roda `/boot/firstboot.sh`, que chama `/boot/expandtoexfat.sh`. O script:

1. expande o rootfs (p2) até cerca de 11 GB do cartão;
2. recria a p3 no resto e formata em exFAT (`EASYROMS`);
3. extrai `/roms.tar` e os temas (`/tempthemes`) na p3;
4. troca o `/etc/fstab` pelo `/boot/fstab.exfat`, que também monta `/roms/tools` em `/opt/system/Tools`;
5. desabilita o `firstboot.service` e reinicia.

**Ele fixa `/dev/mmcblk0`**, e na VM o disco é `vda`. O `profile_new_disk` e o passo 1 do
`profile_provision` fazem o mesmo trabalho no PC. Além dele, só os dois scripts "Switch to SD2/Main SD
for Roms" citam `mmcblk` direto.

## PortMaster

* Não vem instalado: o instalador offline é `/roms/tools/Install.PortMaster.sh` (Makeself).
* Rodado como `ark`, instala em **`/opt/system/Tools/PortMaster`** (que é `/roms/tools/PortMaster`).
  Traz o Love 11.5 em `runtimes/love_11.5` e o `7zzs.aarch64` do `portbench bench`.
* Os ports ficam em `/roms/ports` (script e dados juntos).
* O `control.txt` reconhece o RG351MP pelo caminho **`/dev/input/by-path/platform-odroidgo3-joypad-event-joystick`**.
  Sem ele, `get_controls` não acha o aparelho e o SDL não recebe o mapeamento (`gamepad=false`).
  O `launch.sh` cria esse link para o controle virtual (`PAD_BYPATH` no perfil).

## Controle

* `GO-Super Gamepad`, GUID `190000004b4800000011000000010000` (driver `odroidgo3-joypad`),
  linha em `/opt/inttools/gamecontrollerdb.txt`. O `studio-pad` usa essa identidade.

## Gráfico

* O dArkOS traz o **Mesa 25.0.7 do Debian** inteiro (com `virtio_gpu_dri.so`), mas `libEGL`, `libGLESv2`,
  `libGLESv1_CM` e `libgbm` são links para o blob `libMali.so`. O `profile_overlay` põe as quatro bibliotecas
  do mesmo pacote Debian no lugar dos links. Os links originais ficam em `/usr/lib/portbench-orig`.
* O SDL do dArkOS (2.32.10, compilado em `rk3326_core_builds`) abre o gbm pelo nome do arquivo do blob
  (`dlopen("libmali-bifrost-g31-rxp0-gbm.so")`). Esse nome passa a apontar para o `libgbm` do Mesa;
  com o gbm do Mali e o EGL do Mesa juntos, o `eglInitialize` falha e nenhuma janela abre.
* O SDL 2.30+ registra o framebuffer em ARGB8888; o plano principal da virtio-gpu só aceitava XRGB8888.
  O 1º `drmModeSetCrtc` falhava e toda troca de quadro dava `-EINVAL` (tela parada).
  Corrigido no kernel da VM: `kernel/patches/virtio-gpu-primary-argb.patch`. O SDL do dArkOS fica intacto.
* `video=Virtual-1:640x480@60` (no `portbench run`): sem ele, o modo da tela segue o tamanho da janela do QEMU.

* **O Mesa do Debian vem sem GLES 1** (`-Dgles1=disabled`): até no llvmpipe, `eglCreateContext` com
  `EGL_CONTEXT_CLIENT_VERSION=1` dá `EGL_BAD_ALLOC`. O `overlay/mesa.sh` compila o Mesa 25.0.7 com GLES 1
  (só virgl e softpipe, sem LLVM) em `/opt/portbench-mesa`, e o glvnd (`50_mesa.json`) e o `libgbm` apontam
  para ele. O Mesa do Debian continua instalado; o `50_mesa.json` original fica em `/usr/lib/portbench-orig`.

## Interface nativa (EmulationStation)

`portbench run darkos --frontend native`: o `launch.sh` prepara controle, bateria e rede e, no lugar do
autoteste e do autorun, roda `systemctl start emulationstation` (`FRONTEND_START` no perfil).

* O ES-fcamod desenha só em **GLES 1** (`glMatrixMode`, `glVertexPointer`...) e se liga só ao `libEGL.so`:
  no aparelho, o `libMali.so` junta EGL e GLES. Um drop-in do systemd
  (`emulationstation.service.d/portbench.conf`) pré-carrega o `libGLESv1_CM.so.1` só nesse serviço.
* Os ports abertos pelo menu rodam como `ark`, com o ambiente do serviço, como no aparelho.
* Mensagens `Device "wlan0" does not exist` vêm das informações de rede do ES e são inofensivas.

## Áudio

* O dArkOS manda tudo para um `dmix` (`/home/ark/.asoundrc`; `/etc/asound.conf` é um link para ele).
* O `dmix` escreve no buffer da placa sem avançar o `appl_ptr`, e o virtio-snd do kernel 6.x só envia ao
  QEMU o que o `appl_ptr` já cobriu (callback `ack`). Resultado: fluxo `RUNNING`, `hw_ptr` parado em 0, silêncio.
  Não depende do backend de áudio do PC (testado com `pipewire` e `pa`).
* Na VM, a saída padrão vai direto para a placa (`plug:hw:0,0`). Original em `/opt/studio/orig`.
  Correção definitiva possível: virtio-snd lendo o anel continuamente (patch no kernel, pendente).

## Bateria

* O dArkOS lê `/sys/class/power_supply/battery`. O kernel recebe `test_power.battery_name=battery`
  (`kernel/patches/test_power-names.patch`).
* O `batteryplus` (modo `voltage`) estima a carga pela tensão e guarda a última leitura. Se subir antes da
  bateria virtual, lê a tensão padrão do `test_power` (3,3 V) e mostra ~3% por muito tempo. Por isso
  `portbench-battery.service` sobe antes dele.
* A curva de tensão do perfil é aproximada: com a virtual em 75%, o `batteryplus` mostra ~97%.
  Calibrar com a tensão real do R36H em alguns níveis de carga.

## Energia e desligamento

* O `ogage` abre `event0` a `event10` sozinho, então o `gpio-keys` do QEMU já chega nele.
* `portbench stop` usa `/usr/local/bin/finish.sh`, o mesmo do menu (cerca de 8 s).

## Pendências

* Calibrar `BENCH_REF_1T`/`BENCH_REF_MT` e a curva da bateria no R36H.
* Patch do virtio-snd para o `dmix` funcionar sem trocar o `asound.conf`.

## Abrir e fechar ports sem o menu (portbench agente)

* O ES-fcamod não tem API. Ele abre um port com o comando do `es_systems.cfg`,
  `sudo perfmax %GOVERNOR% %ROM%; nice -n -19 %ROM%; sudo perfnorm`, como `ark` (o processo aparece como
  `sh -c -- sudo perfmax ...`), e larga a tela (KMSDRM) até o port sair. Com o ES ligado, outro programa não pega a tela.
* `profiles/darkos/port.sh` (instalado em `/opt/studio`):
  * `abrir` roda esse mesmo comando como `ark` (com o governor `performance`) e, se o ES estiver ligado, para o ES
    antes e o liga de novo no fim. O código de saída fica em `/run/portbench/port-exit`;
  * `rodando` acha o lançador (o `sh -c` do ES ou o `bash -c` do `abrir`, os dois começam com `sudo perfmax`) e lê o
    `.sh` da linha de comando dele. O lançador fica vivo até o port sair, mesmo que o `.sh` dê `exec` no jogo, o que o
    `bash <.sh>` não garante;
  * `fechar` encerra os filhos do lançador (TERM, depois KILL) e deixa o lançador, que roda o `perfnorm` e religa o ES.
* Testado com um port mínimo aberto pelo agente e pelo menu do ES; nos dois casos o menu volta.
* O `perfmax`/`perfnorm` apagam e restauram o `/home/ark/.asoundrc` a cada jogo no RK3326. Na VM isso não roda: o
  device tree da máquina virt não diz `rk3326`, e a saída de áudio direta do portbench fica.
