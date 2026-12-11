# ROCKNIX na VM: o que foi descoberto

Notas da inspeção de `ROCKNIX-RK3326.aarch64-20261101-a.img` e dos primeiros boots no QEMU.
Explicam por que cada passo de `profiles/rocknix/provision.sh` e do `profile.conf` existe.
A imagem "-a" serve ao R36S, R33S, RG351M/V, Odroid Go2/Go3 e RGB10 (Rockchip RK3326, Cortex-A35).

## Imagem

| Partição | Rótulo | Tipo | Conteúdo |
|---|---|---|---|
| p1 | ROCKNIX | FAT32, 2 GiB | `KERNEL` (com o initramfs embutido), dtbs, `SYSTEM` (squashfs do sistema) |
| p2 | STORAGE | ext4, **32 MiB** | dados do usuário; o ROCKNIX a expande no 1º boot (`.please_resize_me`) |

* MBR, não GPT. Base **LibreELEC**: o sistema é o squashfs `SYSTEM`, montado somente leitura como `/`;
  tudo que muda fica na STORAGE (`/storage`). A p1 aparece como `/flash`, também somente leitura.
* **O portbench não altera o squashfs nem a p1.** O `provision` trabalha só na STORAGE (`ROOT_PART=2`).

## Boot

O ROCKNIX não sobe direto do rootfs: o init dele roda num **initramfs**, que monta o `SYSTEM` como raiz e a
STORAGE em `/storage` (`boot=LABEL=ROCKNIX disk=LABEL=STORAGE` na linha do kernel).

* O initramfs vem **embutido no `KERNEL`** da p1, compactado com LZO. O `provision` procura a assinatura LZO
  no arquivo, descompacta com `lzop` e guarda o cpio em `<vm>/rocknix-initramfs.cpio`. O QEMU o passa ao
  kernel genérico com `-initrd` (`INITRD` no perfil). Por isso o `provision` precisa do **`lzop`** no PC.
* O ROCKNIX reconhece o aparelho pelo **`model` do device tree** (quirks, controle, PortMaster). O
  `portbench run` gera o dtb da máquina `virt` com a mesma CPU e memória da execução e troca o `model` por
  `Game Console R36S` (`DT_MODEL`, `lib/dtb-model.py`). Na VM: `/proc/device-tree/model` = `Game Console R36S`.
* **A tela é achada pelo nome do conector.** O `111-sway-init` procura o painel DSI do aparelho. O kernel da VM
  recebe `virtio_gpu.connector_type=16` (patch `kernel/patches/virtio-gpu-connector-type.patch`), e o conector
  vira `DSI-1` (`DRM_CONNECTOR_TYPE`, `DRM_CONNECTOR`).
* **SSH:** o `sshd` do ROCKNIX só sobe com `ssh` na linha do kernel (`ConditionKernelCommandLine`), que o perfil
  põe em `KERNEL_ARGS`. A chave da bancada vai para `/storage/.ssh` (o home do root é `/storage`). Porta padrão
  2224 (cada VM tem a sua: `SSH_HOST_PORT` no `vm.conf`).

## Disco novo: a STORAGE cresce no PC

No aparelho, o 1º boot expande a STORAGE até o fim do cartão e reinicia. O `profile_new_disk` faz isso no PC
antes do 1º boot (`sfdisk` + `resize2fs`, e apaga `.please_resize_me`): assim o Mesa do portbench cabe e não há
o reboot extra. **Num pendrive lento, este passo demora alguns minutos** (o `sfdisk` fica em espera de disco);
não é travamento.

## Gráfico: o Mesa do ROCKNIX

* O ROCKNIX usa **Sway** (Wayland) e o EmulationStation dentro dele (`sway.service` + `essway.service`).
* O Mesa 26.2.4 do sistema só traz **panfrost** (a GPU Mali do RK3326). Sem virgl, a VM não tem gráfico.
* O portbench compila um Mesa da **mesma versão** com virgl + Wayland/X11 + GLES 1
  (`OVERLAY_EXTRA="rocknix-mesa:26.2.4:/usr:wayland,x11"`, `portbench overlay rocknix`). Ele fica em
  `/storage/.portbench/usr/lib` e **cobre o `/usr/lib` com um overlayfs** no boot:
  `/storage/.config/autostart/000-portbench` roda antes da interface, monta
  `portbench-lib on /usr/lib (lowerdir=/storage/.portbench/usr/lib:/usr/lib)` e inicia o `launch.sh`.
* O `create` recusa a VM se o `rocknix-mesa` não existir em nenhuma pasta das VMs, e a interface avisa no topo.
* `SELFTEST=0`: a tela é do Sway, então o `launch.sh` não roda `kmscube`/`testgles2` no boot.

## Userland

* glibc **2.44**; SDL **2.32.10** do próprio ROCKNIX (o portbench não troca o SDL neste perfil).
* `/opt` é um link para `/storage/.opt` (gravável): os arquivos do portbench ficam em `/storage/.opt/studio`
  (`STUDIO_HOST`) e aparecem como `/opt/studio`.
* systemd; desligamento limpo por `systemctl poweroff` (`HALT_CMD`).

## Controle

* O controle do R36S é o `r36s_Gamepad` (driver `rocknix-singleadc-joypad` no aparelho). O `studio-pad` cria
  um dispositivo com o mesmo nome e a mesma identidade lidos de
  `/usr/config/SDL-GameControllerDB/gamecontrollerdb.txt` (`PAD_NAME`, `GCDB_PATHS`).

## Bateria

* O ROCKNIX lê `/sys/class/power_supply/battery` e o carregador `rk817-charger` (o PMIC do RK3326). O kernel da
  VM recebe `test_power.battery_name=battery test_power.usb_name=rk817-charger`
  (`kernel/patches/test_power-names.patch`), e o `portbench battery` muda a carga que o ROCKNIX vê.

## PortMaster

* Vem dentro do sistema, em `/usr/config/PortMaster/release/PortMaster.zip`, e **não está instalado** num disco
  novo. O "Start PortMaster" do menu (`/usr/bin/start_portmaster.sh`) copia a configuração para
  `/storage/.config/PortMaster` e extrai o zip em **`/storage/roms/ports/PortMaster`** na primeira vez.
* Por isso o `portbench bench` (7-Zip em `/storage/roms/ports/PortMaster/7zzs.aarch64`, `BENCH_7Z`) só funciona
  depois de abrir o PortMaster pelo menu uma vez.
* O zip não marca os binários como executáveis: quem faz isso é o próprio `PortMaster.sh` (`chmod -R +x .`), na
  primeira vez que a interface dele abre. Sem isso, os ports em Love param com `love.aarch64: Permission denied`.
  Sem abrir a interface (pelo SSH): rode o `start_portmaster.sh` sem as duas últimas linhas e depois
  `chmod -R +x /storage/roms/ports/PortMaster`.

## Estado

| | |
|---|---|
| Boot | ✅ initramfs do próprio ROCKNIX, SYSTEM e STORAGE montados como no aparelho |
| Interface | ✅ Sway + EmulationStation na tela da VM (Mesa virgl do portbench) |
| Rede / SSH | ✅ SSH (porta própria de cada VM; `portbench ssh`, aba Shell da interface) |
| Bateria | ✅ carga e carregador vistos pelo ROCKNIX |
| Controle | ⏳ `r36s_Gamepad` criado pelo `studio-pad`; falta testar ports |
| PortMaster | ✅ preparado pelo `start_portmaster.sh` do sistema; love-teste aberto e fechado pelo agente (2026-12-11) |

## Atualização pelo menu (Updates & Downloads)

Testada em 2026-12-11, da 20261101 para a 20261201: o ROCKNIX baixa o `.tar` (1,4 GB) em `/storage/.update` e, no
boot seguinte, o init dele confere os md5, o espaço da partição de boot e troca o `KERNEL` e o `SYSTEM`, como no
aparelho. A VM voltou em ~3,5 min, com sway, EmulationStation e o love-teste funcionando.

* O `KERNEL` novo é gravado, mas a VM segue com o kernel do portbench (e com o initramfs extraído no último
  provision; o próximo provision extrai o novo).
* **O ponto frágil é o Mesa:** o `rocknix-mesa` do portbench é feito para a versão do Mesa do ROCKNIX (26.2.4, em
  `OVERLAY_EXTRA`) e entra por cima do `/usr/lib`. A 20261201 manteve o 26.2.4. Uma atualização que troque o Mesa pede
  um `rocknix-mesa` novo (versão nova no `OVERLAY_EXTRA`, release e provision); até lá, o sway e o EmulationStation
  podem não subir (o SSH continua).
* O nome do perfil continua dizendo 20261101: é a imagem com que o perfil foi validado.

## Abrir e fechar ports sem o menu (portbench agente)

O EmulationStation do ROCKNIX tem a API HTTP do Batocera em `127.0.0.1:1234` (a mesma do KNULLI). O perfil usa:

* `/launch` para abrir (o próprio ES abre o port, pelo `runemu.sh`, como no menu); se o port é novo, antes vem
  `/reloadgames` e a espera até ele aparecer em `/systems/ports/games`;
* `/runningGame` para saber o que roda.

**O `/emukill` não fecha nada no ROCKNIX:** ele chama o `batocera-es-swissknife`, que o ROCKNIX não tem, e responde
mesmo assim. O `profiles/rocknix/port.sh fechar` (instalado em `/opt/studio`) faz como o atalho de sair: encerra o port
e os filhos dele (TERM, depois KILL), que rodam sob o `runemu.sh`. O `runemu.sh` fica, desfaz o que preparou
(governor, mapper do PortMaster) e devolve a tela ao ES. Testado com um port mínimo (esta VM não tinha o PortMaster).
