# muOS na VM: o que foi descoberto

Notas da inspeção da imagem `MustardOS_RG40XX-H_2606.0_ANDROMEDA` e dos primeiros boots no QEMU.
Explicam por que cada passo de `profiles/muos/provision.sh` existe.

## Imagem

| Partição | Rótulo | Tipo | Conteúdo |
|---|---|---|---|
| p1 | spare | exFAT, 8 MiB | vazia |
| p2 | boot-resource | FAT16, 32 MiB | bootlogo, ícones |
| p3 | env | cru | ambiente do U-Boot (sem sistema de arquivos) |
| p4 | boot | cru | boot image com o kernel BSP 4.9.170 do H700 |
| p5 | rootfs | ext4, 8 GiB | o sistema (~4 GiB usados) |
| p6 | roms | exFAT, **4 MiB** | quase vazia; expandida no 1º boot |

* **p3 e p4 não servem para a VM.** O kernel é genérico (`kernel/`); só o rootfs (p5) é reaproveitado.
* **`/etc/os-release` está desatualizado** ("2410 Banana" numa imagem 2606.0). A versão real está em
  `/opt/muos/share/info/integrity/release.txt` (`Release`, `Build`, `Device`).

## Userland

* aarch64 com multilib armhf (`/usr/lib32`, `ld-linux-armhf.so.3`): o kernel precisa de `CONFIG_COMPAT`.
* glibc **2.44** (Buildroot). Bem mais nova que a do ArkOS: binários compilados contra uma glibc antiga
  rodam nos dois, o contrário não.
* OpenSSL 3 (o ArkOS usa 1.1.1).
* SDL **2.28.5 compilado só com o backend `mali`** (sem KMSDRM, X11 ou Wayland). Na VM ele não abre
  janela; por isso o overlay traz um SDL 2.28.5 com KMSDRM.
* `libEGL`/`libGLES*` apontam para o blob `libmali`. Substituídos pelo Mesa (virgl) no overlay.
* Nenhuma Love2D no sistema, mas o PortMaster traz o Love 11.5 em `runtimes/love_11.5` (ver PortMaster).
* exFAT: o muOS traz o `mount.exfat-fuse` (`FUSE exfat 1.4.0`), mas prefere o driver do kernel quando ele
  existe (`EXFAT_NATIVE_READY` em `var/storage.sh`). Como o kernel da VM tem `CONFIG_EXFAT_FS=y`, o
  `factory.sh` remove o auxiliar FUSE no reset de fábrica (`EXFAT_NATIVE_BUILTIN`); no disco já instalado,
  `/mnt/mmc` aparece em `/proc/mounts` como `exfat` (driver do kernel). Antes do reset, o FUSE ainda está na imagem.
  No aparelho deve ser igual: o `modules.builtin` do kernel 4.9.170 lista o exFAT como embutido.

## Boot

```
/sbin/init (BusyBox) → /etc/inittab → /opt/muos/script/init/sysinit
  ├─ muvarctl build (cache de configuração; ~0,2 s na VM)
  ├─ async: S06mount.sh → storage.sh rom/sdcard → bind.sh → mount_ready
  ├─ udev, dbus, pipewire, bluetooth, S81mode
  └─ S99muos.sh → espera mount_ready → manutenção → HOTKEY start → FRONTEND start
```

* **O BusyBox init só abre as linhas `respawn` depois que todos os `sysinit` terminam.** Se o boot do muOS
  travar, um shell em `respawn` nunca aparece. Por isso o shell do serial entra como `sysinit` em
  segundo plano, antes do sysinit do muOS.
* `FRONTEND start` sobe o muX (`mux/frontend.sh` → `muxfrontend`). Na VM essa linha vira
  `/opt/studio/launch.sh &`; o resto do `S99muos.sh` roda original. Com `portbench run muos --frontend native`,
  o `launch.sh` chama o `FRONTEND start` original no fim (`FRONTEND_START` no perfil).
* O muX desenha pelo **SDL**: com o SDL do Mali ele abre `/dev/fb0` e `/dev/ion` (alocador do Allwinner) e sai
  com código 1, sem mensagem; com o SDL KMSDRM do overlay, usa `/dev/dri/card0` e o Mesa (virgl) e funciona.

## O reset de fábrica roda `ldconfig`

`system/factory.sh` roda `ldconfig -v`. O `ldconfig` refaz o link `libSDL2-2.0.so.0` para o arquivo real com
esse SONAME que achar em `/usr/lib`: o `libSDL2-2.0.so.0.2800.5` do Mali. Como o `provision` roda antes do
1º boot, a troca do SDL era desfeita no reset, e o muX e os ports caíam no SDL do Mali (os autotestes do
`launch.sh` não percebiam). Por isso o `provision` tira também o arquivo real versionado de `/usr/lib`
(fica em `/usr/lib/portbench-orig/`) e aponta `libSDL2.so` para o overlay. Os links de GL não sofrem isso:
o arquivo real deles é o `libmali.so`, com outro SONAME.

## Configuração do aparelho

Fica em árvore de arquivos, um valor por arquivo: `/opt/muos/device/config/<grupo>/<chave>`, lida por
`GET_VAR "device" "<grupo>/<chave>"` (`/opt/muos/script/var/config.sh`).
Configuração do sistema: `/opt/muos/config/...` com `GET_VAR "config" ...`.

Armazenamento: `storage/{root,rom,boot,sdcard,usb}/{dev,sep,num,mount,type}`. No aparelho,
`rom = mmcblk0` + `p` + `6` → `/dev/mmcblk0p6` em `/mnt/mmc`. Na VM: `vda` + `` + `6` → `/dev/vda6`.

Referências fixas a `mmcblk` que ignoram a configuração: `checkmsd.sh` (modo de armazenamento USB) e
`tegridy.sh` (integridade). Nenhuma impede o boot.

## Primeiro boot = reset de fábrica

Uma imagem nova tem `/opt/muos/config/boot/factory_reset = 1`. Nesse caso:

1. `S06mount.sh` **sai sem montar nada** (`[ "$FACTORY_RESET" -eq 1 ] && exit 0`).
2. `S99muos.sh` roda `system/factory.sh`, que chama `mux/install.sh`.
3. `install.sh` espera uma ação no arquivo `$ACT_GO` (`/run/muos/action`), que no aparelho é gravada
   pela tela de instalação. Sem frontend, ele espera para sempre.
4. Depois dele, o reset expande a p6 (`reset.sh`: `parted resizepart`, usando `GET_VAR`), extrai
   `/opt/muos/share/archive/muos.init.zip`, roda os créditos (`mucredits`, que morre sem display) e
   grava `factory_reset = 0`. A VM reinicia sozinha.

Gravar `install` no `$ACT_GO` à mão não destravou o processo original (uma cópia rastreada do
`install.sh` lia a ação normalmente; o motivo exato não foi investigado). **Encerrar o `install.sh`
tem o mesmo efeito de confirmar "Instalar"**, e é o que `profiles/muos/autoinstall.sh` faz.

## PortMaster

* Vem em `/opt/muos/share/archive/muos.portmaster.zip` e é instalado em **`/mnt/mmc/MUOS/PortMaster`**
  (`controlfolder`), sem precisar de rede.
* O `control.txt` que vale é o do zip (mais novo que o de `/roms/ports/PortMaster/` no rootfs).
* `directory` dos ports = `mnt/mmc`.
* `libs/` vem vazio: os runtimes squashfs são baixados sob demanda. O Love 11.5 já vem no zip, em
  `runtimes/love_11.5`, e não precisa de rede.

## Controles

* **`Deeplay-keys`** é o controle do hardware do H700. É o que o `control.txt` procura no
  gamecontrollerdb (`SDL_CTRL_NAME`), e o que os ports usam.
* **`muOS-Keys`** é uma cópia virtual criada pelo `muinput` para o frontend.
  GUID `060000006d7500000a0700006f730000` = bus `0x0006` (virtual), vendor `0x756d` ("mu"),
  product `0x070a`, version `0x736f` ("os").
* O `/usr/lib32/gamecontrollerdb.txt` não existe na imagem; é gerado em tempo de execução.
* No aparelho, o `muinput` isola o controle físico e publica o `muOS-Keys`; é ele que o menu (muX) e os ports
  enxergam. O muX procura esse nome via SDL e **não responde a um controle com outro nome**.
* Na VM, o `muinput` não acha o controle do H700 e para. O `studio-pad` cria o `muOS-Keys` com a identidade lida
  da linha do gamecontrollerdb (mesmo GUID e mapeamento da linha `Deeplay-keys` que o `control.txt` procura).

## Mensagens de boot esperadas na VM (inofensivas)

| Mensagem | Motivo |
|---|---|
| `bright.sh … /sys/kernel/debug/dispdbg/…` | brilho pelo debugfs do display Allwinner |
| `rtl_btlpm: Exec format error`, `.gnu.linkonce.this_module…` | módulos do kernel 4.9 não carregam no 6.12 |
| `no supported LED backend found` | não há LED |
| `amixer: Unable to find simple control 'OutputL Mixer DACL'` | controles do codec do H700 não existem na placa virtio |
| `Invalid card number '0'`, `Translate ID error` | só aparecem se a VM rodar sem placa de som |

## Abrir e fechar ports sem o menu (portbench agente)

* O muX abre um jogo gravando o pedido em `/run/muos/content` (o `ROM_GO`, 9 linhas: nome, core, atribuição, dois
  campos vazios, launcher, diretório em duas partes, arquivo) e saindo; o laço do `frontend.sh` chama o
  `RUN_CONTENT_LOADER` no começo de cada volta e roda o `/opt/muos/script/mux/launch.sh`.
* Para um port: core `external`, atribuição `External - Ports`, launcher `ext-external`; o `launch.sh` acha no
  `core.json` o `general.sh` e roda `script/launch/ext-general.sh`, que executa o `.sh`.
* `profiles/muos/port.sh` (em `/opt/studio`): `abrir` grava esse mesmo pedido e encerra o
  `/opt/muos/frontend/muxfrontend` (o nome do processo muda conforme a tela: `muxlaunch`...), como quando o muX sai;
  sem o menu ligado, roda o `launch.sh` direto. `rodando` acha o `bash` de um `.sh` em `ROMS/Ports` (o `ps` do
  BusyBox põe `{nome}` antes da linha de comando). `fechar` encerra o port e os filhos: o `proc_die.sh` do muOS
  mata pelo `foreground_process`, que para ports é só a palavra `external`.
* Testado (01/12/2026) com o love-teste: abre pelo `launch.sh` do muOS, roda com o `muOS-Keys` como gamepad, e o
  menu volta depois de `fechar`. O log.txt dos ports fica em `/mnt/mmc/ports/<port>/` (`PORTS_DATA_DIR`).

Logo depois do boot o menu ainda está subindo. O `port.sh abrir` espera por ele (até 60 s) antes de gravar o pedido:
lançar direto nesse momento fazia o menu subir por cima do port e, às vezes, abrir o port uma segunda vez (fechar um
deixava o outro). Ele também confere que o menu saiu, porque recém-iniciado ele pode perder o sinal.

## Rede: DNS e IPv6

- **O muOS troca o DNS.** Algum tempo depois de conectar, ou depois de mudanças na rede, ele reescreve
  `/tmp/resolv.conf` (para onde aponta `/etc/resolv.conf`) com `nameserver 1.1.1.1`, o DNS configurado no próprio
  CFW. O DNS recebido por DHCP deixa de valer: o DNS personalizado de uma rede editada (T08.1), as respostas do DNS da
  LAN no corte da internet e o nome `teste.portbench.test`. No cenário `ipv6`, o 1.1.1.1 não é alcançável e nenhum
  nome resolve; use os endereços que `rede estado` mostra.
- **Sem link-local.** A `eth0` do muOS só tem o endereço global do SLAAC, sem `fe80::` nem a rota `fe80::/64`. Ele não
  responde a quem fala com ele por link-local (por exemplo, uma busca multicast enviada do link-local de outro
  console). Ele também não usa o DNS IPv6 do anúncio (o `udhcpc` só grava o IPv4). Detalhes na
  [matriz](matriz-redes.md#dual-stack-e-ipv6-e11).
