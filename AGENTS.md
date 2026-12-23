# AGENTS.md — portbench para agentes de código

Instruções para qualquer agente (Claude Code, Codex, Copilot, Gemini, Cursor...) que trabalhe neste repositório ou
use a bancada para testar ports. O projeto é escrito e documentado em português; responda ao usuário em português.

## O que é

O portbench roda CFWs de consoles portáteis (muOS, dArkOS, ROCKNIX, Arch R, AmberELEC, KNULLI) numa VM QEMU ARM64 no Fedora,
com o userland original do CFW, um kernel genérico e GPU virgl. Serve para testar ports do PortMaster sem o aparelho.
Leia [docs/fidelidade.md](docs/fidelidade.md): kernel, GPU e desempenho **não** são os do aparelho.

- `portbench`: a CLI (bash). `gui/portbench_gui.py`: a interface GTK, uma casca sobre a CLI.
- `lib/`: ajudantes (provision, tela, tecla, agente...). `profiles/<cfw>/`: o que é específico de cada CFW.
- `docs/<cfw>.md`: como cada CFW foi adaptado à VM e as armadilhas conhecidas.
- As VMs ficam fora do repositório, em "pastas das VMs" (`./portbench bibliotecas`).

## Interagir com uma VM: `portbench agente`

Use sempre `./portbench agente ...` para operar as VMs. Toda resposta é **um objeto JSON** na saída padrão, com
`"ok": true|false` (e `"erro"` quando falha); código de saída 0 (ok), 1 (falhou) ou 2 (uso errado). Nada ali pergunta no
terminal nem destrói algo, então pode rodar sem pedir licença ao usuário (configure seu agente para liberar
`./portbench agente *`).

| comando | para quê |
|---|---|
| `estado [vm]` | lista as VMs: perfil, `ligada`, `tela` (tela por D-Bus disponível), `ssh_porta`, `pasta` |
| `rede cenarios` e `rede listar` | cenários disponíveis e redes cadastradas |
| `rede criar <rede> [--cenario domestica\|lan-offline] [--subrede IPv4/24]` | cria uma LAN persistente |
| `rede clonar <origem> <nova> [--subrede IPv4/24]` | copia as configurações, sem vínculos |
| `rede editar <rede>` | rede parada, opções `--dhcp INÍCIO FIM`, `--reserva VM IPv4`, `--dns auto` ou IPv4 público, `--isolamento` e `--saida` com on ou off |
| `rede estado <rede>` | vínculos, clientes ativos, DHCP, SSH e política de saída |
| `rede conectar <rede> <vm>` | associa uma VM desligada, substituindo o vínculo anterior |
| `rede desconectar <rede> <vm>` | devolve uma VM desligada ao NAT individual |
| `rede internet <rede> on\|off` | altera a saída da rede ativa para todos os seus clientes |
| `rede familia <rede> ipv4\|ipv6 on\|off` | em `dual-stack` e `ipv6`, corta ou devolve uma família para os jogos (o SSH continua) |
| `rede enlace <rede> <wan\|VM> <envio\|recepcao> limpar` ou `--latencia MS --jitter MS --perda PCT --banda KBIT/S` | atraso, perda e banda num sentido, na rede ativa |
| `rede interromper <rede> internet\|<VM> <segundos> [--em S]` | queda da internet ou do cabo de um console, com restauração automática |
| `rede eventos <rede> [--desde N]` | linha do tempo (com `t` em segundos) e métricas de tráfego e descartes |
| `rede restaurar <rede>` | cancela quedas e volta aos valores do cenário (sem pausas, enlaces nem bloqueios) |
| `rede bloqueio <rede> dns\|udp\|entrada on\|off`, `https <domínio> on\|off` ou `limpar` | bloqueios seletivos da saída, na rede ativa, sem reiniciá-la |
| `ligar <vm> [--sem-menu]` | liga com a tela por D-Bus e espera o QEMU subir (o CFW ainda leva ~20–40 s) |
| `desligar <vm>` | desliga pelo próprio CFW; nunca força |
| `espera-tela <vm> [png] [--estavel S] [--max S]` | captura quando a imagem para de mudar por S s (padrão 1, máximo 15) |
| `tela <vm> [png]` | captura agora |
| `tecla <vm> <passo>...` | aperta botões do controle virtual |
| `botoes <vm>` | nomes dos botões, a tecla do PC de cada um e os atalhos do CFW (ex.: sair do jogo) |
| `ssh <vm> [--stdin] '<comando>'` | shell de root na VM, devolve `codigo` e `saida`. Com `--stdin`, lê um arquivo redirecionado ou pipe, inclusive binário |
| `log <vm> <arquivo> [--linhas N]` | as últimas linhas de um arquivo da VM (ex.: o `log.txt` de um port) |
| `ports <vm>` | os ports instalados e o que está rodando |
| `rodando <vm>` | o port aberto agora (`"rodando": false` = nenhum) |
| `abrir <vm> <port> [--espera S]` | abre o port como o frontend do CFW abriria e diz se ficou `rodando`, se `saiu` (com o código) e o fim do `log.txt` |
| `fechar <vm>` | fecha o port como o CFW fecha e confere que fechou |

**Redes virtuais.** `./portbench agente rede ajuda` lista as operações; o guia é [docs/redes.md](docs/redes.md) e o
que já foi testado em cada CFW está na [matriz](docs/matriz-redes.md).

- **Cenários.** Sem vínculo, a VM usa o NAT individual do QEMU. `domestica` põe as VMs numa LAN /24 com DHCP e saída
  pelo PC. Em `easymesh`, use `rede mover <rede> <vm> ap2 --duracao 0.5` para trocar de ponto e
  `rede ponto <rede> ap2 off` para suspender o ponto. A recuperação fica nula sem confirmação da aplicação.
  O mapeamento é opcional. Use `rede servico <rede> upnp on` ou `rede servico <rede> natpmp on` (inclui PCP).
  Em `rede estado`, confira `servicos` e `mapeamentos`. Em `casas` e `cgnat` o lado externo fica no trânsito virtual.
  Nos demais cenários fica em 127.0.0.1 no PC. Para testar casas distintas, crie uma rede por casa.
  Ambas começam sem saída pelo host e alcançam o refletor TCP/UDP em `203.0.113.1`, porta 7000.
  O [laboratório KMP](docs/laboratorio-kmp.md) é opcional. O campo `transito.laboratorio` indica o servidor.
  Use a cópia KMP-Lab apenas em VMs de teste. A chave do laboratório nunca substitui a oficial.
  Consulte `transito.traducoes` no estado. O IP compartilhado é sintético.
  `lan-offline` começa sem internet. `visitantes` isola os consoles e preserva a saída pelo PC. Nada muda no roteador, nas rotas ou no firewall do PC.
  `dual-stack` e `ipv6` são casas do trânsito com IPv6 de laboratório (SLAAC, sem DHCPv6); em `ipv6` o IPv4 fica só
  para a administração. Espere o endereço em `clientes[].ipv6`. O servidor de teste é `familias.servidor`, porta 7000
  (TCP e UDP), e o nome `teste.portbench.test`. A saída IPv6 externa só existe com `familias.saida_ipv6` verdadeiro
  ([guia](docs/redes.md#dual-stack-e-ipv6)). No muOS, use o endereço: ele troca o DNS por 1.1.1.1 e não tem link-local. A AmberELEC vem com o IPv6 desligado
  no ConnMan: `ssh amberelec 'connmanctl config <serviço> --ipv6 auto'` (o serviço sai em `connmanctl services`).
- **Vínculos.** Confira `rede` em `estado` antes de trocar um vínculo. Editar exige desligadas todas as VMs das redes
  envolvidas (senão `rede_em_uso` ou `vm_ligada`).
- **Depois de ligar.** Espere `clientes[].ipv4` em `rede estado <rede>` para confirmar o DHCP (o CFW leva 20–40 s).
- **Estado da saída.** `internet_permitida` é só a política. `rotas_disponiveis` diz se o VR leu as rotas do PC (sem
  leitura, ele fecha a saída). `internet_observada` nula quer dizer que nada foi medido. Nenhum deles prova que há
  internet: teste com `ssh <vm> 'curl -4 -s -o /dev/null --max-time 7 https://1.1.1.1/; echo $?'`.
- **Corte** (`rede internet <rede> off`). LAN, DHCP e SSH continuam. O DNS da LAN responde na hora com erro, como um
  roteador de casa sem WAN: `curl` dá 6 para um nome e 28 para um IP ou para um nome que já estava em cache. É o
  esperado, não um defeito.
- **Bloqueios seletivos** (`rede bloqueio`). Cada um derruba só uma parte da saída e aparece em `bloqueios` no
  `rede estado`; a tabela do que cai e do que continua está em [docs/redes.md](docs/redes.md#bloqueios-seletivos).
  Com `https <domínio>`, o `curl` falha na hora (RST); com `dns`, nomes dão 6 ou 28 e IPs passam.
- **Quedas programadas** (`rede interromper`). Para medir a recuperação de um port, compare o `t` dos eventos do
  corte e da restauração com o `log.txt` do port. Durante o cabo desligado, o SSH administrativo continua. Ao
  terminar um teste, `rede restaurar` devolve a rede ao cenário.
- **Limites.** IPv4 em todos os cenários; IPv6 só em `dual-stack` e `ipv6`. Até 16 VMs por rede. Ping entre consoles
  funciona; para fora, não (só TCP e UDP saem). Atraso, perda e banda por VM ou na WAN: `rede enlace`
  ([docs/redes.md](docs/redes.md#atraso-perda-e-banda)).
- **Falhas.** Leia `codigo_erro` e `erro`. Com `dependencia_ausente`, confira `./portbench setup --estado`. Com
  `falha_inicio` ou `erro_vr`, o log do VR fica em `$XDG_RUNTIME_DIR/pbvr-<uid>/<id da rede>/log`; ligue de novo.
  `ocupado` quer dizer que o VR anterior ainda está encerrando: espere. Uma VM "ligada sem conexão ao VR" perdeu a
  rede e não reconecta sozinha: `agente desligar` e `agente ligar`.
- **Voltar ao NAT individual.** Com as VMs desligadas, `./portbench agente rede desconectar <rede> <vm>`. O agente não
  remove redes; `rede remover` fica com o usuário.

**Prefira o estado à tela.** Cada captura é uma imagem que o modelo precisa ler (lento e caro); `ports`, `rodando`,
`abrir`, `fechar` e `log` respondem em JSON pelo SSH. Capture a tela só para ver o jogo ou para navegar por um menu que
o estado não descreve. `abrir`/`fechar` dependem do perfil (`PORTS_DIR`, `PORT_OPEN`, `PORT_RUNNING`, `PORT_STOP`);
os seis perfis têm os quatro, todos testados. Onde faltar, `abrir` responde com erro e o caminho é `tecla` + `tela`.
No ROCKNIX, no KNULLI e no AmberELEC o próprio EmulationStation tem uma API em `127.0.0.1:1234` (`/launch`,
`/runningGame`, `/emukill`, `/reloadgames`, `/systems/ports/games`), mas só no KNULLI ela está inteira: no ROCKNIX o
`/emukill` não fecha nada e o AmberELEC não tem `/runningGame`; ali o perfil completa com um `port.sh`.

O ciclo para navegar e jogar é **apertar, esperar, olhar**:

```bash
./portbench agente ligar knulli
./portbench agente espera-tela knulli /tmp/t.png --estavel 2 --max 60   # o menu assentou? abra o PNG e olhe
./portbench agente tecla knulli right right a                            # anda no carrossel e entra
./portbench agente espera-tela knulli /tmp/t.png
./portbench agente log knulli /userdata/roms/ports/love-teste/log.txt
./portbench agente tecla knulli hotkey+start                             # sai do jogo (KNULLI)
```

Passos do `tecla`:

- `a b x y start select hotkey up down left right l1 r1 l2 r2 l3 r3`;
- analógicos: `leftx- leftx+ lefty- lefty+ rightx- rightx+ righty- righty+`;
- juntos: `hotkey+start`;
- segurar: `a@1000` (ms);
- esperar: `espera:2`;
- tecla crua do PC: `pc:f1`.

O padrão é 150 ms por botão e 300 ms entre passos. Para ver um botão "aceso" numa captura, segure-o em segundo plano:
`./portbench tecla <vm> a@3000 & sleep 1; ./portbench agente tela <vm> x.png`.

### Coisas que enganam

- **Duas VMs com o mesmo nome** (ex.: `knulli` no pendrive PORTBENCH e no PC): chame-as por `knulli@cartucho` e
  `knulli@pc` (ou `knulli@<pasta das VMs>`), como o `estado` as mostra. Só `knulli` responde com erro e as opções.
  Elas não ligam ao mesmo tempo (dividem o socket e a porta SSH).
- **Nomes dos botões = etiquetas do aparelho** (o `a` é o botão com a etiqueta A). Nos ports, o CFW pode entregar **por
  posição**: no KNULLI, o A chega ao jogo como SDL `b`, igual ao aparelho de verdade. Não é defeito. O `love-teste`
  mostra os dois nomes. Veja `docs/knulli.md`.
- **`espera-tela` com `"estavel": false`**: a tela não parou de mudar (vídeo de fundo, animação, jogo rodando). Isso é
  normal; use a captura que veio, ou um `--estavel` menor.
- **A tela só existe se a VM foi ligada com tela por D-Bus** (`agente ligar` ou pela interface). Ligada pelo terminal
  com a janela do QEMU (`portbench run <vm>`), não há captura.
- **A interface minimizada podia congelar a imagem.** O QEMU espera cada ouvinte confirmar o quadro. A interface
  atual solta a tela que não está à vista (pode levar ~3 s depois de minimizar); uma interface antiga aberta ainda causa
  isso.
- **Bateria virtual**: a 0% a VM desliga na hora (`desliga em 0%: sim`). `./portbench battery <vm>` mostra e muda
  (`charger on`, `100`). No KNULLI, o número da tela vem do `batteryplus` do CFW (pela tensão,
  suavizado); a curva do perfil foi medida nele, então acompanha a bateria virtual com 1–3 pontos de diferença.
- **O QEMU às vezes aborta com a tela por D-Bus** (`dbus_scanout_texture: Assertion 'tex_id' failed`, código 134):
  é do QEMU, intermitente. Ligue de novo.

## Onde ficam as coisas em cada CFW

| CFW | ports (scripts) | PortMaster | autorun do portbench |
|---|---|---|---|
| muOS | `/mnt/mmc/ROMS/Ports` (dados em `/mnt/mmc/ports`) | `/mnt/mmc/MUOS/PortMaster` | `/mnt/mmc/portbench-autorun.sh` |
| dArkOS | `/roms/ports` | `/opt/system/Tools/PortMaster` | `/roms/portbench-autorun.sh` |
| ROCKNIX | `/storage/roms/ports` | `/storage/roms/ports/PortMaster` | `/storage/portbench-autorun.sh` |
| Arch R | `/storage/roms/ports` (exFAT) | `/storage/roms/ports/PortMaster` | `/storage/portbench-autorun.sh` |
| AmberELEC | `/storage/roms/ports` | `/storage/roms/ports/PortMaster` | `/storage/portbench-autorun.sh` |
| KNULLI | `/userdata/roms/ports` | `/userdata/system/.local/share/PortMaster` | `/userdata/portbench-autorun.sh` |

Os ports do PortMaster gravam a própria saída em `<pasta do port>/log.txt`. O port de exemplo do repositório é
`examples/love-teste`. Para instalá-lo numa VM ligada:

```bash
tar -C examples -cf - love-teste | ./portbench ssh <vm> 'tar -xf - -C /tmp && sh /tmp/love-teste/install.sh'
```

## O que NÃO fazer sem o usuário pedir

Estes comandos ficam com o humano: pedem sudo, demoram muito ou apagam e forçam coisas.

- `create`, `provision`, `fsck`, `sd2`: pedem a senha do sudo.
- `kernel`, `overlay`: compilam por 10–60 min.
- `stop --forcar`: é como tirar a bateria.
- `restore`, `mover`: apagam ou movem o estado de uma VM.
- `apagar <vm>`: apaga a VM inteira (disco, snapshots, imagem copiada), sem volta. Com `--sim` não pergunta nada;
  nunca o use por conta própria.
- `reiniciar <vm>`: reinicia o CFW pelo SSH e derruba o que estiver aberto (um port no meio de um teste do usuário).
  Para trocar de port, use `agente fechar` e `agente abrir`.
- Apagar arquivos nas pastas das VMs (`disco.qcow2`, `imagem.img`, snapshots).
- **Commits**: quem faz é o usuário.

## Mexer no código

- Bash com `set -euo pipefail`; Python 3 sem dependências fora da biblioteca padrão e do PyGObject. Comentários e
  mensagens em português, explicando o porquê.
- **Não edite o `portbench` (ou um script de `lib/`) no lugar enquanto ele roda.** O bash lê o script aos poucos, e uma
  VM ligada (`portbench run`) ou uma criação em andamento quebram com erro de sintaxe. Grave um arquivo novo e troque
  com `rename` (substituição atômica): quem já está lendo continua no antigo.
- Não use `grep -q` dentro de um pipe com `set -o pipefail`: ele sai no primeiro achado, o programa anterior morre com
  SIGPIPE e o pipe "falha". Use `grep ... >/dev/null`.
- Teste o que der sem root e sem VM. Para a interface, uma instância de teste com outro `application_id` não mexe na
  janela do usuário.
- `./portbench help` lista todos os comandos; o README explica o uso para humanos.
