# portbench

Bancada para testar ports do [PortMaster](https://portmaster.games/) em **CFWs de portáteis retro de
verdade**, numa VM ARM64 no PC. Escolha um perfil (CFW + aparelho), aponte a imagem oficial do
firmware e ligue: o userland original do CFW sobe no QEMU, faz o próprio primeiro boot e instala o
próprio PortMaster.

## Primeiro uso

Num Fedora, do zero até um CFW ligado, **sem compilar nada**:

```bash
./portbench setup --gui    # assistente de instalação GTK4
```

Se o assistente ainda não abrir por falta de GTK4 ou PyGObject, use `./portbench setup` pelo terminal.

Ao abrir o assistente ou a interface, a bancada aparece no menu de aplicativos com o ícone do projeto. Abra o
assistente pelo menu do próprio portbench ou pelo comando acima. No GNOME, as duas janelas usam o ícone no dock.

No fim, o setup **instala o portbench para o seu usuário**: uma cópia em `~/.local/share/portbench-app`, a CLI
`portbench` em `~/.local/bin` (no PATH do Fedora) e o atalho no menu apontando para essa cópia. Depois disso o clone
e a AppImage não são mais necessários: `portbench help`, `portbench gui` e `portbench agente ...` funcionam de
qualquer pasta. Para atualizar, rode `portbench setup` (ou `portbench instalar`) a partir da versão nova; ficam a
versão em uso e a anterior. `portbench desinstalar` tira a cópia, a CLI e os atalhos, sem tocar nas VMs nem nos
componentes. Com o RPM ou o DEB, o próprio pacote já instala a CLI e o atalho, e esse passo é pulado.

Na interface: **+ Nova VM**, escolha a imagem oficial do CFW (baixada do site dele), o CFW e onde salvar. Ela baixa o
que faltar para aquele CFW e pede autorização no diálogo do sistema para preparar o disco. Depois, oferece
**Ligar a VM**. Pelo terminal, a preparação pede autorização via `sudo`:

```bash
./portbench baixar knulli                          # só nos perfis com uma parte própria (tabela abaixo)
./portbench create muos muos ~/Downloads/MustardOS_RG40XX-H_2606.0_ANDROMEDA.img.gz
./portbench run muos --frontend native
```

| Perfil | Imagem usada na validação | `baixar` além do `setup` |
|---|---|---|
| `muos` | muOS 2606, RG40XX-H | nada |
| `darkos` | dArkOS trixie 11182026, RG351MP | nada |
| `rocknix` | ROCKNIX RK3326 20261101-a | `rocknix` |
| `archr` | Arch R 3.1.2 20261127, R36S | `archr` |
| `amberelec` | AmberELEC 20230203, RG351MP | `amberelec` |
| `knulli` | KNULLI Scarab 20260511, H700 | `knulli` |

A tela da VM aparece dentro da janela; a aba **Shell** abre um shell de root nela (SSH) e a aba **Console**
mostra o console serial (boot do CFW). Ao fechar a janela, **Manter ligadas e sair** preserva as VMs iniciadas
pela interface. Ao reabrir, a tela e o SSH voltam a ficar disponíveis. A aba Console não recupera a sessão
serial anterior.

A ideia é a do AVD do Android Studio: **um kernel genérico + perfis declarativos por CFW**, em vez de
tentar emular o hardware de cada aparelho.

## Estado

| Perfil | Boot | Rede | Gráfico (SDL/GL) | Gamepad |
|---|---|---|---|---|
| `muos` (RG40XX-H, H700) | ✅ primeiro boot e reset de fábrica completos | ✅ DHCP, gateway e DNS (download ⏳) | ✅ SDL KMSDRM + GLES 3.2 (virgl) | ✅ SDL recebe botões, direcional, gatilhos e analógicos |
| `darkos` (RG351MP/R36, RK3326) | ✅ systemd; 1º boot (exFAT) feito no provision | ✅ NetworkManager, SSH na 2223 | ✅ SDL do próprio dArkOS + GL 4.3 (virgl); som pela placa direta | ✅ `GO-Super Gamepad` reconhecido pelo PortMaster |
| `rocknix` (R36S, RK3326) | ✅ initramfs do próprio ROCKNIX; STORAGE expandida no provision | ✅ SSH na 2224 | ✅ Sway + EmulationStation com o Mesa virgl do portbench | ✅ `r36s_Gamepad`; love-teste aberto pelo EmulationStation (Mesa 26.2.4, virgl) |
| `archr` (R36S, RK3326) | ✅ initramfs do próprio Arch R; STORAGE de 8 GiB e ARCHR_ROMS exFAT (disco SATA) | ✅ SSH na 2227 | ✅ Sway + archr-launcher com o Mesa virgl do portbench | ✅ `r36s_Gamepad`; PortMaster da imagem e love-teste abertos pelo launcher |
| `amberelec` (RG351MP, RK3326) | ✅ initramfs do próprio AmberELEC; SYSTEM squashfs LZO | ✅ DHCP, SSH, download pelo PortMaster | ✅ EmulationStation e ports, GLES 3.2 com o Mesa virgl do Debian 12 (glibc 2.36) | ✅ `GO-Super Gamepad` no EmulationStation e nos ports |
| `knulli` (RG28XX, H700) | ✅ initramfs com o busybox do próprio KNULLI e um init do portbench; camada do portbench na raiz | ✅ Dropbear na 2226, PortMaster (`portbench portmaster`) | ✅ EmulationStation, RetroArch e ports (Love), GLES 3.2 com o Mesa virgl do Debian 12 + o SDL do KNULLI com KMSDRM; som pelo PipeWire | ✅ `Deeplay-keys` no ES, no RetroArch e nos ports |

Leia [docs/fidelidade.md](docs/fidelidade.md) antes de confiar num resultado: o userland é o original,
mas kernel, GPU e desempenho **não** são os do aparelho.

## Instalação e sistemas hospedeiros

Para instalar por RPM ou DEB, ou abrir o assistente pela AppImage, veja [Pacotes Linux](docs/pacotes-linux.md).

No Fedora, abra **☰ → Preparar o portbench…** ou rode `./portbench setup --gui`. O assistente mostra os pacotes que
faltam e a biblioteca que vai receber o kernel e o overlay. O sistema pede autorização para instalar pacotes. O
download dos componentes ocorre com seu usuário. Para abrir só o assistente em um Fedora sem as bibliotecas da
interface, instale `python3-gobject`, `gtk4` e `polkit` com o DNF.

`./portbench setup` usa o mesmo fluxo pelo terminal. A instalação das dependências já foi validada num Fedora 45
limpo. `./portbench setup --estado` permite consultar a preparação em JSON. Só quem vai **compilar** o kernel ou
os overlays precisa de `./portbench setup --build`; veja [Compilar](#compilar-no-pc).

| Sistema | Instalação e trabalho de portabilidade |
|---|---|
| Fedora | Instalação pelo assistente ou pela CLI com DNF. |
| Ubuntu | Validar primeiro no 26.04 LTS. Mapear pacotes do APT e conferir `libmks`, QEMU com D-Bus, virgl, PipeWire e o módulo `nbd` em uma instalação limpa. [Pacotes do Ubuntu](https://packages.ubuntu.com/resolute-updates/arm64/qemu-system-gui/filelist) |
| Arch Linux | Mapear pacotes do Pacman e testar junto com o QEMU e seus módulos. Definir como distribuir `libmks` caso seja necessário empacotá-lo à parte. [Pacotes QEMU no Arch](https://archlinux.org/packages/extra/x86_64/qemu/) |
| Windows | Investigar WSL 2 com WSLg. Validar `nbd`, montagem, autorização e tela virgl por D-Bus antes de disponibilizar. [Aplicativos gráficos no WSL](https://learn.microsoft.com/windows/wsl/tutorials/gui-apps) |
| macOS | Investigar um hospedeiro Linux em VM. Um porte nativo precisaria substituir o provisionamento que usa `/dev/nbd` e adaptar a integração gráfica. [QEMU NBD](https://www.qemu.org/docs/master/tools/qemu-nbd.html) |

Para anunciar suporte a um sistema, validar numa instalação limpa o setup sem compiladores, a criação de uma VM,
o boot com tela, som e gamepad e a abertura de `love-teste`.

### Pasta das VMs (num pendrive, o "cartucho", para usar em vários PCs)

O repositório é o console; as VMs ficam numa pasta à parte, uma subpasta por VM:

```
<pasta das VMs>/
├── comum/            kernel (Image-virt), overlay/, ssh/: servem para todas as VMs
├── muos/
│   ├── vm.conf       perfil, imagem de origem e ajustes desta VM (CPUS, RAM...)
│   ├── disco.qcow2   o "cartão SD" virtual (copy-on-write sobre a imagem oficial)
│   └── imagem.img    a imagem oficial, quando foi copiada ou descompactada aqui
└── muos-teste/       outra VM do mesmo CFW, com o próprio disco
```

Pastas conhecidas (a lista e a interface mostram as VMs de todas): `~/.local/share/portbench` (sempre), um
pendrive/HD com o rótulo `PORTBENCH` (quando plugado) e as adicionadas neste PC
(`./portbench biblioteca adicionar <pasta>`, ou "Onde salvar" na Nova VM). `create --pasta <pasta>` escolhe
onde criar; sem ela, vai para a padrão (`./portbench bibliotecas` mostra qual). Cada pasta tem o próprio
`comum/`: o que faltar é copiado de outra pasta (~260 MB, uma vez), e uma VM no PC não depende do pendrive.

Se duas pastas têm uma VM com o mesmo nome (ex.: a mesma VM copiada para o pendrive), chame cada uma por
`<vm>@pc`, `<vm>@cartucho` ou `<vm>@<pasta>` em qualquer comando (`./portbench run muos@cartucho`); `./portbench vms`
mostra assim. Só o nome, nesse caso, dá erro com as opções. As duas não ficam ligadas ao mesmo tempo.

```bash
sudo mkfs.ext4 -L PORTBENCH /dev/sdX   # ext4 (FAT/exFAT não guardam links nem permissões); o rótulo é o que conta
sudo tune2fs -m 0 /dev/sdX             # opcional: libera os 5% que o ext4 reserva para o root
./portbench data                       # confere a pasta, o espaço e as VMs
```

* Em cada PC novo, `./portbench setup` uma vez. O kernel e o overlay vão junto na pasta das VMs (`comum/`).
* A fonte do kernel (~2–3 GB) fica em `~/.cache/portbench` no PC, não na pasta das VMs; pode apagar depois.
* A imagem dentro da pasta das VMs é referenciada por caminho **relativo**: funciona com o pendrive montado em
  qualquer lugar. Uma imagem "usada onde está" fora dela só funciona naquele PC.
  A imagem de origem não pode ser apagada nem compactada enquanto o disco existir.
* **Qualquer pendrive ou HD serve**, sem rótulo nem formatação especial: na interface, os discos plugados aparecem em
  "Onde salvar" (cria `<disco>/portbench`). Em **exFAT ou NTFS** (o pendrive como vem de fábrica, que o Windows lê),
  o kernel e o overlay ficam num cache no PC e a pasta leva um `comum.tar` (~300 MB) para outros PCs. **FAT32 não
  serve:** o disco e a imagem da VM passam de 4 GB.
* Mudar uma VM de lugar: `./portbench mover <vm> <pasta> [--levar-imagem]` (ou menu ⋮ → Mover para…). Copia, confere
  o disco e só então apaga a original; `--levar-imagem` copia a imagem de origem para dentro da VM, se ela estiver fora.
* Do formato antigo (`<dados>/build`): `./portbench migrar`.
* Espaço: o dArkOS sozinho passa de 16 GB (imagem de 7,8 GB, rootfs até ~11 GB). Com 16 GB, um CFW por vez.

## Redes virtuais

Sem configuração, cada VM tem o NAT individual do QEMU: sai para a internet pelo PC, mas não enxerga as outras. Para
testar o que depende da rede local (descoberta de partidas, LPD, troca entre consoles), crie uma rede e associe as VMs
desligadas. Não precisa de sudo, e nada muda no roteador, nas rotas ou no firewall do PC.

| Cenário | Para quê |
|---|---|
| NAT individual (sem rede) | o padrão: cada VM sozinha, com internet pelo PC |
| `domestica` | uma LAN como a de casa (DHCP, gateway, DNS), com saída pelo PC |
| `lan-offline` | a mesma LAN, começando sem internet |
| `easymesh` | [dois pontos na mesma LAN](docs/redes.md#easymesh-lógico), com troca durante a sessão |
| `casas` | [uma LAN por casa](docs/redes.md#casas-e-cgnat), com IPv4 externo de laboratório próprio |
| `cgnat` | duas ou mais casas compartilhando o IPv4 da operadora simulada |
| `visitantes` | consoles isolados entre si, com saída pelo PC e SSH administrativo |
| `dual-stack` | [uma casa com IPv4 e IPv6](docs/redes.md#dual-stack-e-ipv6) de laboratório e servidor de teste nas duas famílias |
| `ipv6` | uma casa só IPv6 para os jogos (o IPv4 fica para a administração) |

Para executar o [laboratório offline do KMP](docs/laboratorio-kmp.md) com duas casas, use
`./portbench rede laboratorio ../KMP`. O catálogo assinado, o tracker e o nó de seed ficam na rede de trânsito.

Na tela Redes, use **Clonar** ou **Editar** para personalizar o DHCP, as reservas, o DNS,
o isolamento e a saída de internet. Consulte o [guia de configuração](docs/redes.md#clonar-e-editar-uma-rede).

```bash
./portbench rede criar casa --cenario domestica
./portbench rede conectar casa muos
./portbench rede conectar casa darkos
./portbench agente ligar muos; ./portbench agente ligar darkos
./portbench rede estado casa              # espere o IP de cada console aparecer
./portbench rede internet casa off        # simula a queda; a LAN e o SSH continuam
./portbench rede internet casa on
```

Na interface, abra **Redes → Nova rede**, escolha a rede ao criar a VM ou nos detalhes da VM desligada, e abra a rede
para ver os consoles e cortar ou restaurar a internet.

Com a rede ativa, `./portbench rede bloqueio casa dns|udp|entrada on` ou `rede bloqueio casa https github.com on`
derruba só uma parte da saída ([bloqueios seletivos](docs/redes.md#bloqueios-seletivos)), e
`./portbench rede interromper casa internet 30` simula uma queda com volta automática
([quedas programadas](docs/redes.md#quedas-programadas-eventos-e-métricas)).

**Limites.** IPv4 numa faixa privada /24, com até 16 VMs por rede; IPv6 só nos cenários `dual-stack` e `ipv6`. O ping funciona entre consoles, mas não para
fora (só TCP e UDP saem). O [mapeamento de portas](docs/redes.md#mapeamento-de-portas) por UPnP, NAT-PMP e PCP
é opcional. As portas ficam no trânsito virtual em `casas` e `cgnat`, e no loopback do PC nos demais cenários. Atraso, perda e banda por console ou na saída da casa ficam em `rede enlace`
([docs/redes.md](docs/redes.md#atraso-perda-e-banda)). O isolamento é para testes, não um firewall. Os
CFWs já testados estão na [matriz](docs/matriz-redes.md), e o que a rede virtual não reproduz, em
[fidelidade](docs/fidelidade.md#rede-virtual).

**Quando falha.** `./portbench setup --estado` mostra em `redes` se faltam recursos do QEMU, e `./portbench rede estado
casa` mostra o estado do roteador. A tabela de sintomas está em [docs/redes.md](docs/redes.md#quando-algo-falha).

**Voltar ao NAT individual.** Desligue os consoles e use `./portbench rede desconectar casa muos` (ou escolha **NAT
individual** nos detalhes da VM). A rede continua cadastrada até `./portbench rede remover casa`.

## Uso

```bash
# VM "muos" com o perfil muos; a .img.gz é descompactada na pasta da VM
./portbench create muos muos ~/Downloads/MustardOS_RG40XX-H_2606.0_ANDROMEDA.img.gz
./portbench run muos               # janela 640x480; logs e shell ficam no terminal
./portbench run muos --frontend native   # o menu do próprio muOS (muX) no lugar do autoteste

./portbench snapshot muos instalado    # guarda o estado depois do 1º boot
./portbench restore muos instalado     # volta para ele quando quiser
```

* `create <vm> <perfil> <imagem>` aceita `.img`, `.img.gz` e `.img.xz`. Uma `.img` fora da pasta das VMs
  pede `--copiar` (VM autocontida) ou `--no-lugar` (sem cópia); num terminal, ele pergunta.
* `create` também aceita `--ram <MB>` (padrão: a do aparelho, 1 GB) e `--sd2 <tamanho>` (2º cartão SD, nos CFWs que o
  montam na VM: hoje o muOS, em exFAT). Para uma VM que já existe: `./portbench sd2 <vm> 8G`.
* `run` aceita `--serial` (sem janela), `--display dbus` (tela para a interface), `--no-audio` e `--no-ssh`.
* **Tela cheia**: na aba **Tela**, use o botão de tela cheia ou pressione **F11** para entrar e sair. **F12**
  sai do modo. Também dá para sair pelo botão que aparece ao mover o ponteiro até o topo. Esses atalhos são
  tratados pelo portbench quando o modo pode ser acionado, antes do teclado da VM.
* **Tamanho da tela**: a VM sobe com a resolução do aparelho (`RES` do perfil, 640x480 nos perfis de hoje).
  `./portbench resolucao <vm> 1280x720` muda a dela a partir do próximo boot (grava no `vm.conf`; `perfil` volta à do
  aparelho), e `run --res 1280x720` muda só aquela vez. Na interface: "Tamanho da tela", com a VM desligada. Serve para
  ver um port em outro aparelho da mesma família; o CFW continua achando que é o aparelho do perfil, e nem todo CFW
  se adapta (o KNULLI se redesenha em 1280x720).
* SSH com a VM ligada: `./portbench ssh muos` (shell) ou `./portbench ssh muos 'comando'`. Para copiar
  arquivos: `scp -i <pasta das VMs>/comum/ssh/id_portbench -P <porta> arquivo root@127.0.0.1:/mnt/mmc/`.
  A chave é da bancada (`comum/ssh/`); as suas de `~/.ssh` não são usadas.
* **Cada VM tem a sua porta SSH** no PC (`SSH_HOST_PORT` no `vm.conf`; `./portbench vms` mostra), só em
  `127.0.0.1`: a padrão do perfil (muOS 2222, dArkOS 2223, ROCKNIX 2224, AmberELEC 2225, KNULLI 2226, Arch R 2227) se estiver livre, senão uma de 2230
  a 2299. VMs criadas antes disso ganham a delas na próxima vez que forem usadas desligadas.
* Desligar: `./portbench stop muos` pede o desligamento pelo próprio muOS. Se o sistema não responder, o comando avisa e preserva a VM ligada. O encerramento forçado exige `--forcar`.
* Reiniciar: `./portbench reiniciar muos` ou **⋮ → Reiniciar a VM**. O CFW recebe o pedido por SSH, e o portbench
  espera o novo boot. A VM usa a mesma janela e os mesmos ajustes de execução.
* Apagar: `./portbench apagar muos` ou **⋮ → Apagar a VM…**, com a VM desligada. A confirmação vale para a pasta
  indicada, com discos, snapshots e arquivos locais. Imagens mantidas fora dessa pasta e o `comum/` da biblioteca
  ficam disponíveis. Na CLI, digite `APAGAR` quando solicitado ou use `--sim` para confirmar de antemão.
* **Agentes de código** (Claude Code, Codex, Copilot...): leiam o [AGENTS.md](AGENTS.md). `./portbench agente ...` faz
  o mesmo que os comandos abaixo, com respostas em JSON e nada destrutivo (estado, ligar, desligar, tela,
  espera-tela, tecla, botoes, ssh, log).
* Botões sem ninguém no teclado (testes automáticos, agentes): `./portbench tecla <vm> <passo>...` aperta o controle
  virtual da VM ligada pelo QEMU, como se alguém usasse o teclado da janela. Os nomes seguem as etiquetas do aparelho:

  ```bash
  ./portbench tecla knulli down down a          # desce duas vezes no menu e confirma
  ./portbench tecla knulli hotkey+start         # juntos: sai do jogo no KNULLI
  ./portbench tecla knulli right@1500 espera:2 b  # segura → por 1,5 s, espera 2 s, aperta B
  ./portbench tecla knulli pc:f1                # tecla crua do PC (nome do QEMU)
  ```

  Botões: `a b x y start select hotkey up down left right l1 r1 l2 r2` e os analógicos (`leftx- lefty+ ...`).
  Opções: `--segurar MS` (padrão 150) e `--intervalo MS` entre passos (padrão 300). As teclas são as do
  `guest/keymap.conf` (o padrão que vai para a VM).
* Ver a tela sem olhar a janela: `./portbench tela <vm> [arquivo.png]` grava um PNG do que a VM mostra agora (sem
  arquivo: `tela-<vm>-<data>.png` na pasta atual). Junto com o `tecla`, um agente aperta, olha e decide:

  ```bash
  ./portbench tecla knulli down a && sleep 2 && ./portbench tela knulli agora.png
  ```

  Funciona com a VM ligada pela interface (ou `run --display dbus`). Com o virgl, o screendump do QEMU não tem a
  imagem: o `lib/tela.py` se registra como mais um ouvinte da tela por D-Bus (como a interface) e lê o buffer da GPU
  (dmabuf, linear ou X-tiled da Intel).
* Botão de energia: `./portbench power muos` dá um toque no botão, e o muOS reage como no aparelho
  (no padrão, suspende e volta; o SSH volta sozinho em cerca de 30 s).
* Bateria virtual (o muOS e os ports a veem em `/sys/class/power_supply`):

  ```bash
  ./portbench battery muos              # carga, tensão, carregador e o que o muOS está vendo
  ./portbench battery muos 15           # vai para 15%
  ./portbench battery muos drain 2      # descarrega 2% por minuto (0 = parada)
  ./portbench battery muos charger on   # carregador (carrega a 'charge' %/min)
  ./portbench battery muos cutoff off   # não desligar a VM ao chegar a 0%
  ```

  A carga sobrevive a reinícios. Os valores iniciais ficam no perfil (`BATTERY_*`). A 0%, a VM desliga na hora,
  como um aparelho sem carga, e volta com 5%.
* Sair da VM: `Ctrl-A` e depois `X`. Clique na janela para o teclado virar gamepad.
* Teclas do gamepad: `/opt/studio/keymap.conf` dentro da VM (padrão em [guest/keymap.conf](guest/keymap.conf)).
* `./portbench provision <vm>` sobre um disco existente só atualiza os arquivos do portbench nele.
* Para recomeçar do zero: apague `<vm>/disco.qcow2` e rode `./portbench provision <vm>`.

### Atualizar os componentes e as VMs

São duas coisas separadas. **Baixar** troca o que está na pasta das VMs (`comum/`); **aplicar** leva o gráfico novo ao
disco de cada VM.

| | Interface | Terminal |
|---|---|---|
| Ver o que há de novo | ☰ → **Componentes da VM…** | `./portbench componentes` |
| Atualizar o kernel | **Atualizar kernel** | `./portbench baixar kernel` |
| Atualizar os overlays | marcar e **Atualizar overlays** | `./portbench baixar overlay knulli` (ou `tudo`) |
| Aplicar a uma VM desligada | **Atualizar a VM** (aviso no topo ou menu ⋮) | `./portbench provision <vm>` |

* O kernel não fica no disco da VM: vale no próximo boot. O overlay (SDL, Mesa, gamepad) só vale depois de aplicar.
* Aplicar refaz os arquivos do portbench no disco, sem mexer nos jogos nem no resto do CFW. A interface pede
  autorização no diálogo do sistema e a CLI usa `sudo`. O que foi
  aplicado fica em `<pasta da VM>/provision.id`; se algo falhar no meio, a VM aparece como pendente e é só repetir.
* Um download que cai, é cancelado ou não confere com o SHA-256 não troca nada.
* Sem rede: `--de <pasta>` usa uma release já baixada, e um componente igual em outra pasta das VMs é copiado de lá.
* O portbench baixa a versão feita para o código que você tem. Se nenhuma release tiver essa versão, ele avisa;
  `--mais-nova` aceita a mais recente mesmo assim.
* Disco marcado com erros depois de uma queda: `./portbench fsck <vm>`.

### Compilar no PC

Para mexer no kernel ou nos overlays, ou quando não há release para o seu código:

```bash
./portbench setup --build          # uma vez: compiladores, podman, qemu-user
./portbench kernel                 # ~10–20 min, usa todos os núcleos
./portbench overlay                # ~20–40 min, emulado
./portbench overlay knulli         # a parte só de um CFW (rocknix, archr, amberelec, knulli)
```

O resultado vai para o mesmo lugar dos baixados. Como as releases são feitas: [docs/release.md](docs/release.md);
formato dos pacotes: [docs/formato-pacotes.md](docs/formato-pacotes.md).

### dArkOS (RG351MP / R36S / R36H)

```bash
./portbench create darkos darkos dArkOS_RG351MP_trixie_11182026.img --copiar
./portbench run darkos                      # autoteste e autorun do portbench
./portbench run darkos --frontend native    # o EmulationStation do próprio dArkOS
# PortMaster (instalador offline do próprio dArkOS, como o menu Tools faria):
./portbench ssh darkos 'cd /roms/tools && sudo -u ark -H bash ./Install.PortMaster.sh'
```

Ports em `/roms/ports`; o autorun (`/roms/portbench-autorun.sh`) roda como `ark`, como o EmulationStation.
Detalhes e limitações: [docs/darkos.md](docs/darkos.md).

### ROCKNIX (R36S / RG351M/V / Odroid Go2/Go3)

```bash
./portbench baixar rocknix                 # o Mesa só deste CFW (uma vez)
./portbench create rocknix rocknix ROCKNIX-RK3326.aarch64-20261101-a.img.gz
./portbench run rocknix                     # Sway + EmulationStation do próprio ROCKNIX
```

O PortMaster é instalado pelo próprio menu ("Start PortMaster") na primeira vez, em `/storage/roms/ports/PortMaster`.
O sistema (squashfs) nunca é alterado: o portbench mora na STORAGE. Detalhes: [docs/rocknix.md](docs/rocknix.md).

### Arch R (R36S)

```bash
./portbench baixar archr                   # o Mesa só deste CFW (uma vez)
./portbench create archr archr ArchR-R36S.aarch64-20261127-original.img.gz
./portbench run archr                       # Sway + archr-launcher do próprio Arch R
```

O disco entra por SATA (`/dev/sda`), para o Arch R montar a partição de ROMs exFAT como no aparelho. A raiz do
Arch R não é alterada: o portbench mora na STORAGE. Detalhes: [docs/archr.md](docs/archr.md).

### AmberELEC (RG351MP)

```bash
./portbench baixar amberelec               # o Mesa só deste CFW (uma vez)
./portbench create amberelec amberelec AmberELEC-RG351MP.aarch64-20230203.img.gz
./portbench run amberelec                   # EmulationStation do próprio AmberELEC
./portbench portmaster amberelec            # com a VM ligada: o AmberELEC não traz o PortMaster
```

Na interface: menu ⋮ da VM → **Instalar/atualizar o PortMaster**.

Sem `/opt` no AmberELEC: o portbench mora em `/storage/.portbench`. Detalhes: [docs/amberelec.md](docs/amberelec.md).

### KNULLI (H700: RG28XX, RG35XX Plus/H/SP, RG40XX...)

```bash
./portbench baixar knulli                  # o Mesa só deste CFW (uma vez)
./portbench create knulli knulli knulli-h700-rg28xx-scarab-20260511.img
./portbench run knulli                      # EmulationStation do próprio KNULLI
./portbench portmaster knulli               # com a VM ligada
```

Raiz do KNULLI em RAM (como no Batocera): o portbench mora em `/userdata/.portbench` e entra como uma camada do
overlay da raiz, posta pelo init da VM. Detalhes: [docs/knulli.md](docs/knulli.md).

### Desempenho (paridade parcial)

A CPU ARM é emulada no PC e a GPU é a do PC: a VM **não** tem o desempenho do aparelho. Dá para aproximar a CPU:

```bash
./portbench run muos --cpus 4 --ram 1024 --cpu-limit 150   # 150 = 1,5 núcleo do PC para a VM inteira
./portbench bench muos                                     # 7-Zip na VM ligada; compara com o aparelho
```

* `--cpu-limit` é uma cota do systemd sobre todo o QEMU. Ela corta sobretudo o desempenho com vários núcleos; com
  uma thread só, a VM só fica mais lenta quando o limite chega perto de 100.
* Para calibrar, rode no aparelho o mesmo binário (`7zzs.aarch64 b -mmt1 -md22` e `-mmt4`, vem com o PortMaster) e
  ponha os valores `Tot` em `BENCH_REF_1T` e `BENCH_REF_MT`. O `bench` passa a sugerir o `--cpu-limit`.
* Valores só seus ficam em `profiles/<perfil>/local.conf` (fora do Git), com as mesmas variáveis do `profile.conf`:
  `CPUS`, `RAM`, `CPU_LIMIT`, `BENCH_REF_*`, `BATTERY_*`.

### Testar um port

Cada boot termina rodando o script indicado em `AUTORUN` no perfil, se ele existir. No muOS é
`/mnt/mmc/portbench-autorun.sh`. Também dá para rodar qualquer coisa pelo shell no terminal.

Para um exemplo pronto em Love, rode no shell da VM muOS e ligue-a de novo:

```bash
sh /opt/studio/examples/love-teste/install.sh
```

Para desfazer: `rm /mnt/mmc/portbench-autorun.sh`.

## Como funciona

```
imagem oficial (.img, nunca alterada)
 └── <vm>/disco.qcow2            disco copy-on-write com o tamanho de um cartão SD
      rootfs original do CFW
      + ajustes do perfil          profiles/<perfil>/provision.sh  (nomes de disco, ponto da interface…)
      + /opt/studio                guest/  (launch.sh, DHCP, keymap)
      + overlay                    comum/overlay  (SDL KMSDRM, Mesa virgl, studio-pad)
comum/Image-virt                 kernel genérico, tudo embutido (kernel/virt.config)
```

* **Gráfico:** o QEMU expõe `virtio-gpu-gl`; dentro da VM o Mesa (virgl) desenha na GPU do PC, e o SDL
  usa KMSDRM, como no aparelho, sem X nem Wayland.
* **Gamepad:** o `studio-pad` lê a linha do controle do aparelho no gamecontrollerdb do próprio CFW e
  cria um dispositivo uinput com o mesmo nome, bus, vendor, product e version. O SDL aplica o
  mapeamento original do CFW.
* **Interface do CFW:** no ponto em que o CFW a abriria, roda `guest/launch.sh` (autoteste e autorun). Com
  `--frontend native`, o `launch.sh` abre a interface do próprio CFW no fim (muOS: o muX; dArkOS: o EmulationStation).

## Estrutura

```
portbench               CLI
gui/                    interface gráfica (GTK 4 + libadwaita; tela da VM pelo libmks)
kernel/                 build do kernel genérico + lista de opções
overlay/                build do overlay (container Debian arm64) + studio-pad
guest/                  arquivos comuns instalados em /opt/studio na VM
lib/provision.sh        provisionamento comum
profiles/<perfil>/      profile.conf (hardware, disco, gamepad) + provision.sh (o que é do CFW)
docs/                   achados por CFW e limites de fidelidade
```

## Novo perfil

1. Monte a imagem (`losetup -fP`) e inspecione: partição raiz, init, glibc, backends do SDL, onde fica
   o PortMaster, como a configuração é lida. Veja [docs/muos.md](docs/muos.md), [docs/darkos.md](docs/darkos.md), [docs/rocknix.md](docs/rocknix.md), [docs/amberelec.md](docs/amberelec.md) e [docs/knulli.md](docs/knulli.md) como exemplos.
2. Copie `profiles/muos/` e ajuste `profile.conf`.
3. Reescreva `profile_provision` em `provision.sh`: fazer o CFW montar os discos `vdaN`, achar o ponto
   onde ele abre a interface e colocar `/opt/studio/launch.sh` ali, e garantir um shell no serial.

## Licença

Copyright (C) 2026 FerreiraTechLab.

O portbench é software livre, sob a **GNU General Public License versão 2** (`GPL-2.0-only`), a mesma do kernel Linux:
pode usar, estudar, mudar e distribuir; quem distribuir uma versão modificada precisa oferecer o código dela sob a
mesma licença. Vem sem garantia. Texto completo: [LICENSE](LICENSE).

Os componentes prontos das releases reúnem programas de outros projetos, cada um com a própria licença: Linux (GPL-2.0),
Mesa (MIT), SDL (zlib), glibc (LGPL-2.1), LLVM (Apache-2.0) e outros pacotes do Debian. Cada pacote traz a lista do que
veio de onde e as licenças, e a release traz o código-fonte correspondente; veja
[docs/formato-pacotes.md](docs/formato-pacotes.md).

## Aviso legal

As imagens de firmware dos CFWs e os discos das VMs **não** são distribuídos, nem aqui nem nas releases: baixe as
imagens dos sites oficiais de cada CFW. O portbench não é afiliado ao muOS, ao PortMaster nem a nenhum outro projeto
citado.
