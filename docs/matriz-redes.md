# Matriz de redes virtuais do M1

Ensaios de 22 a 24/12/2026 em Fedora 45, QEMU 11.1.3. A matriz do M1 (T07.3) passou nos seis perfis. A única
combinação ainda sem validação é o KNULLI com o bloqueio de DNS ([T08.5](#bloqueios-seletivos-t085)).

## Reprodução

Em um clone, use duas VMs desligadas com portas SSH diferentes, sem outro ensaio rodando. Reserve espaço temporário para os dois discos. Os nomes abaixo são exemplos. Confira os identificadores em `./portbench agente estado`.

```bash
python3 tests/ensaio_m1.py muos darkos
python3 tests/ensaio_m1.py rocknix knulli
python3 tests/ensaio_m1.py archr amberelec
```

As VMs podem estar em bibliotecas diferentes. Se uma biblioteca não aparecer no inventário, use o caminho absoluto, como `muos@/caminho/da/biblioteca`. Mantenha as duas bibliotecas montadas durante o ensaio.

Acrescente `nat` ou `lan` para executar só uma etapa. O teste inicia cópias temporárias pelo agente e usa curl no convidado para HTTPS por IP e por nome. O teste LAN também exige timeout no convidado e aarch64-linux-gnu-gcc no host. O binário da demonstração vai pela entrada padrão do `agente ssh --stdin` (a AmberELEC não tem base64). O compilador só é necessário para a [demonstração](../examples/rede/dupla.c). O roteador virtual e o NAT individual funcionam sem ele.

Na LAN `domestica`, o servidor escuta na porta 32309. O cliente envia um broadcast UDP e usa o endereço da resposta para abrir a sessão TCP. Ambos conferem a mensagem de retorno. O terminal mostra a confirmação por sentido. O ensaio troca os papéis e repete o ciclo com a saída cortada e restaurada. As sondas usam 1.1.1.1 e example.org. Um erro de certificado ou a ausência de curl exige investigação separada. O corte deve manter o SSH e as partidas locais.

O ensaio encerra as cópias pelo agente e remove apenas a biblioteca temporária após verificar o desligamento. Se uma VM continuar ligada, use o caminho informado em `PORTBENCH_DATA` e o subdiretório `cfg` em `XDG_CONFIG_HOME`. Confira `./portbench agente estado` antes de pedir `./portbench agente desligar boot1` ou `boot2`. Não force o encerramento. Não publique logs brutos de boot.

## Cobertura de firmware

Ensaios de 22, 23 e 24/12/2026 com `tests/ensaio_m1.py`. "LAN" = boot, DHCP com o IP reservado, SSH, descoberta UDP e troca TCP
nos dois sentidos (cada console como servidor e como cliente), com a saída ligada, cortada e religada.

| Perfil | NAT individual | LAN compartilhada | Dupla |
|---|---|---|---|
| muOS 2606 | ✅ boot, SSH, HTTPS por IP e por nome | ✅ completa; no corte, LAN ✅ e saída bloqueada (curl 28) | dArkOS ✅ |
| dArkOS trixie 11182026 | ✅ | ✅ completa | muOS ✅ |
| ROCKNIX 20261101 | ✅ | ✅ completa | KNULLI ✅ |
| KNULLI Scarab 20260511 | ✅ | ✅ completa (no corte, nomes externos falham na hora: curl 6) | ROCKNIX ✅ |
| Arch R 3.1.2 20261127 | ✅ | ✅ completa; no corte, saída bloqueada (curl 28) | AmberELEC ✅ |
| AmberELEC 20230203 | ✅ | ✅ completa (no corte, nomes externos falham na hora: curl 6) | Arch R ✅ |

### KNULLI: o SSH caía no corte da internet (corrigido em 23/12)

Nos ensaios de 22/12, logo depois do corte, o SSH do KNULLI dava "Connection timed out during banner exchange" e só
voltava quando a internet era religada. O registro de `eth0`, rotas e ConnMan no console serial mostrou que a rede do
convidado não mudava (mesmo IP, mesma rota, ConnMan "online") e que cada tentativa chegava a criar um processo do
Dropbear. O ROCKNIX, na mesma rede, não era afetado.

Causa: o Dropbear do KNULLI procura o nome do cliente (`192.168.50.2`, o gateway) antes de mandar o banner. Com a saída
cortada, o VR descartava as consultas ao DNS da LAN (`.3`), e a consulta ficava presa até o cliente desistir. Pôr o
gateway no `/etc/hosts` do KNULLI fez o SSH passar 6/6 no corte, o que confirmou a causa.

Um roteador doméstico com a WAN caída não fica mudo: o DNS dele responde na hora. Agora o VR faz o mesmo no corte
(`resposta_dns_offline` em `lib/rede_ipv4.py`): NXDOMAIN para o reverso de IPs privados e SERVFAIL para os outros
nomes. Por isso, no corte, o KNULLI vê `curl 6` (nome não resolvido) em vez de esperar; o ROCKNIX ainda mostra `curl
28` para `example.org` porque o nome já estava no cache local dele. Um cliente "pausado" continua sem resposta
nenhuma, como cabo desligado. Com isso o ensaio de 23/12 passou completo.

## Troca da conexão do PC (T03.3)

Em 24/12/2026, `tests/ensaio_troca_host.py darkos rocknix-2` (dArkOS trixie 11182026 e ROCKNIX 20261101, LAN
`domestica`, QEMU 11.1.3). O PC tinha cabo (`enp63s0`, métrica 100) e Wi-Fi (`wlp62s0`, métrica 600) na mesma rede
doméstica, além do Tailscale. A pessoa trocou a conexão à mão; o ensaio detectou cada estado pelas rotas padrão do PC,
avisou o passo seguinte por notificação e conferiu cada estado depois de 15 s. Cada console abria uma conexão TCP
nova com 1.1.1.1:443 a cada segundo durante todo o ensaio.

| Estado do PC | Conexões novas que falharam | SSH | Isolamento | VR leu as rotas |
|---|---|---|---|---|
| Cabo e Wi-Fi (início) | 0 | ✅ | ✅ | ✅ |
| Só Wi-Fi (cabo tirado) | 0 | ✅ | ✅ | ✅ |
| Cabo e Wi-Fi (cabo de volta) | 0 | ✅ | ✅ | ✅ |
| Só cabo (Wi-Fi desligado) | 0 | ✅ | ✅ | ✅ |
| Cabo e Wi-Fi (Wi-Fi de volta) | 0 | ✅ | ✅ | ✅ |

O isolamento foi conferido com serviços que escutam de verdade: o SSH do PC pelo IP do cabo e pelo do Wi-Fi, o
roteador doméstico (porta 80), um serviço do Tailscale e o CUPS e o SSH do loopback do PC vistos pelo gateway do
SLIRP. Todas as tentativas expiraram, nos dois consoles e nos cinco estados.

Limite do ensaio: as duas interfaces estavam no mesmo roteador, então o IP público não mudou. Numa troca entre
redes diferentes (por exemplo, do Wi-Fi de casa para o celular), as conexões já abertas pelo SLIRP caem, como as de
qualquer programa do PC; as novas saem pela rota nova.

## Multicast e descoberta local (T03.6)

Em 23/12/2026, duas cópias temporárias de muOS 2606 e dArkOS trixie 11182026 usaram o
`kmp-torrentd` ARM64 0.2.11 do KMP 0.2.68. A LAN `lan-offline` começou sem saída externa.
O teste gerou um arquivo aleatório de 4 MiB e um torrent local sem tracker. Nenhum par foi cadastrado manualmente.

| Verificação | Resultado |
|---|---|
| SSDP em `239.255.255.250:1900` | Cada console recebeu do outro a busca M-SEARCH com o conteúdo e o IP de origem esperados. A sonda testa entrega, sem solicitar mapeamento de portas. |
| LPD em `239.192.152.143:6771` | Os dois daemons registraram `Lpd` em TCP/IPv4 com bytes úteis em `kmp.getPeerTotals`. O dArkOS já tinha recebido 344.064 bytes na amostra de progresso antes da restauração. |
| Retorno da saída | A transferência local continuou e o SHA-256 do arquivo recebido coincidiu com o original. A LAN permaneceu ativa durante o corte. |
| Outra LAN | Dois VRs QEMU simultâneos. Quadros LPD e SSDP de teste chegaram ao par da LAN de origem e não chegaram ao cliente da segunda rede, antes, durante e depois do corte. |
| Host | O teste de `Roteador.cliente` substituiu a saída para SLIRP por um coletor. Nenhum quadro dos dois grupos foi enviado a essa saída, com ou sem internet. Não houve captura na interface física. |

Para repetir no clone, use duas VMs desligadas com Python 3, curl e sha256sum. Informe o caminho
de um binário ARM64 confiável do KMP. O ensaio o executa nas cópias como root. A restauração
da saída permite que o daemon use a internet, inclusive para DHT.

```bash
python3 tests/ensaio_lpd.py muos darkos ../KMP/KMP/libs.aarch64/kmp-torrentd
PORTBENCH_TESTE_REDE=1 python3 -m unittest discover -s tests -p test_roteador.py
```

O ensaio usa `agente ssh --stdin` para enviar o binário e os dados sintéticos. O binário fica fora
do repositório.

## Carga com várias VMs (T07.6)

As [medições com o KMP](carga-kmp.md) cobrem duas, três e quatro cópias de dArkOS, com
200 MiB por receptor. Para a rotina neste host, recomenda-se até três consoles no PC e dois
no pendrive testado. Com quatro no pendrive, a primeira consulta de progresso que excedeu
200 s invalidou a etapa. A repetição isolada passou.

## Rede de visitantes (T08.1)

Em 23/12/2026, `python3 tests/ensaio_visitantes.py darkos rocknix-2` clonou uma rede doméstica
e ativou o isolamento em uma biblioteca temporária. O dArkOS recebeu a reserva .109 e o
ROCKNIX recebeu .101 na faixa .100–.110. Ambos acessaram HTTPS por IP e por nome e nenhum
recebeu resposta ao ping do outro. A edição com a rede ativa foi recusada. O SSH funcionou
com a internet cortada, com uma segunda tentativa no ROCKNIX.

Os testes com QEMU sem disco verificaram o perfil `visitantes` com quadros unicast, broadcast,
LPD e SSDP. A opção de DNS personalizado foi verificada na resposta DHCP. O ensaio com os
dois firmwares usou o DNS virtual. O teste GTK clonou a rede e confirmou o isolamento e a
reserva editada pelo agente.

## Atraso, perda e banda (T08.2)

Ensaio de 23/12/2026 com `python3 tests/ensaio_enlace.py darkos muos`, em cópias descartáveis (dArkOS trixie 11182026
e muOS 2606, QEMU 11.1.3). RTT pelo ping de A (dArkOS) para B (muOS) na LAN; internet pelo `curl` de dentro das VMs.

| Etapa | Configuração | Medido | Resultado |
|---|---|---|---|
| Linha de base | nenhuma | RTT 1,1 ms; HTTPS ok | — |
| Efeito no cliente | A envio 90 ms ± 5, B recepção 40 ms | RTT 130,5 ms (+129,4; esperado +130) | ✅ |
| Perda só em um console | A envio 100% | A sem internet (`curl` 28), B com (`curl` 0); SSH de A ok | ✅ a outra VM fica na linha de base |
| Efeito só na saída | WAN recepção 100% | A sem internet; RTT da LAN 1,29 ms | ✅ a LAN não sente |
| Restauração | `limpar` | RTT 1,13 ms; HTTPS ok | ✅ sem efeito residual |
| Banda | WAN recepção 2000 kbit/s | download de 2 MB a 1785 kbit/s (sem limite: 25306) | ✅ 89% do limite |

A diferença na banda vem dos cabeçalhos (o limite conta o quadro Ethernet inteiro) e da partida lenta do TCP num
download curto. Tolerância usada no ensaio: RTT +110 a +170 ms para +130 configurado; banda entre 60% e 110% do limite.
Os testes unitários (`tests/test_enlace.py`) cobrem a ordem com jitter, a perda estatística, a fila de 1024 quadros e
a separação entre a LAN e a WAN.

## Quedas programadas (T08.3)

Ensaio de 23/12/2026 com `python3 tests/ensaio_interrupcao.py muos darkos`, em cópias descartáveis (muOS 2606 e
dArkOS trixie 11182026, QEMU 11.1.3). A janela é a diferença de `t` entre o corte e a restauração nos eventos do VR.

| Etapa | Pedido | Medido | Resultado |
|---|---|---|---|
| Queda da internet | 20 s, já | janela 20,001 s; as duas VMs com `curl` 28 no meio; `curl` 0 depois | ✅ |
| Cabo do muOS | 8 s, com o dArkOS pingando a cada 0,2 s | janela 8,001 s; ping perdeu 39 de 75 (esperado ~40); SSH do muOS ok no meio | ✅ |
| Queda agendada | 60 s, `--em 5` | internet ok antes do início, cortada depois | ✅ |
| `restaurar` no meio | — | queda cancelada, internet de volta na hora | ✅ |

As métricas do fim do ensaio (quadros e bytes por console e na WAN, descartes `corte` 14 e `pausa` 4) bateram com o
tráfego gerado. Desde então, os quadros da LAN destinados a um console com o cabo desligado também contam como
`pausa`.

## Tolerâncias da emulação (T08.4)

Medidas contra a linha de base de cada ensaio (dArkOS e muOS, PC com Fedora 45 e QEMU 11.1.3). Valem para o
comutador; o que acontece dentro do convidado (o kernel e o CFW) soma o seu próprio atraso.

| Controle | Pedido | Medido | Tolerância usada nos ensaios |
|---|---|---|---|
| Latência | +130 ms no RTT (90 + 40) | +129,4 ms e +131,9 ms em duas rodadas | ±20 ms sobre o RTT da linha de base |
| Jitter | ±5 ms | sem reordenação (por construção) | — |
| Perda | 100% num console ou na WAN | nada passa; o outro alvo segue na linha de base (RTT 1,1–1,3 ms) | exata |
| Perda parcial | 30% | 1250–1550 de 2000 nos testes unitários | estatística |
| Banda | 2000 kbit/s | 1785 kbit/s num download de 2 MB (89%) | 60% a 110% do limite |
| Queda programada | 20 s e 8 s | 20,001 s e 8,001 s | ±0,3 s |
| Bloqueio por SNI | `https github.com` | falha em 1,8 s (RST), contando ~1,7 s do SSH | menos de 5 s |
| Bloqueio de DNS | `dns` | nomes falham no tempo limite do resolvedor do CFW (9,5 s no dArkOS) | depende do CFW |

O relógio do VR é o do Python no PC: sob carga do host, as filas podem atrasar alguns milissegundos a mais. A banda
conta o quadro Ethernet inteiro, então a vazão útil do TCP fica abaixo do limite. Os controles estão na CLI
(`rede enlace`, `rede bloqueio`, `rede interromper`, `rede eventos`, `rede restaurar`), no agente (os mesmos, em
JSON) e na interface (grupo **Testes de rede** da rede ativa, coberto por `tests/test_gui_redes.py`).

## Bloqueios seletivos (T08.5)

Ensaio de 23/12/2026 com `python3 tests/ensaio_bloqueios.py darkos muos`, em cópias descartáveis (dArkOS trixie
11182026 e muOS 2606, QEMU 11.1.3). Medido no dArkOS pelo SSH: `curl` a `https://1.1.1.1/` (IP), `example.org`
(nome), `github.com` e `api.github.com`, mais a sonda `tests/sonda_udp.c` (DNS direto a 1.1.1.1:53). A LAN foi
conferida com o `dupla` (descoberta UDP e troca TCP entre os dois consoles). Os tempos incluem ~1,7 s do SSH.

| Bloqueio | IP | Nome | GitHub e API | UDP para fora | LAN | Resultado |
|---|---|---|---|---|---|---|
| nenhum | 0 | 0 | 0 | ok | ✅ | ✅ linha de base |
| `dns` | 0 | 28 (9,5 s) | 28 | falha | ✅ | ✅ só os nomes caem |
| `udp` | 0 | 0 | 0 | falha | ✅ | ✅ o HTTPS ao catálogo continua |
| `https github.com` | 0 | 0 | 35 em 1,8 s (RST) | ok | — | ✅ só o GitHub cai, na hora |
| `entrada` | 0 | 0 | 0 | ok | ✅ | ✅ nada muda para o console (ainda sem mapeamentos do E12) |
| `limpar` depois de `dns` + `udp` | 0 | 0 | 0 | ok | — | ✅ volta à linha de base com a rede ativa |

Cada bloqueio foi desfeito sem reiniciar a rede, e o SSH administrativo funcionou em todas as etapas.

Complemento de 24/12/2026 com `python3 tests/ensaio_bloqueios_extra.py darkos rocknix-2` (só o dArkOS é ligado):

| Caso | Medido | Resultado |
|---|---|---|
| `https github.com` e `curl -k` ao IP resolvido do GitHub (ClientHello sem SNI) | 35 em 1,8 s (RST) | ✅ cai na hora |
| mesmo bloqueio, sem SNI a `1.1.1.1` e com SNI a `example.org` | 0 e 0 | ✅ passam |
| bloqueio desfeito, sem SNI ao IP do GitHub | 0 | ✅ volta |
| `rede servico natpmp on` e mapeamento TCP e UDP pedido pelo console (opcodes 1 e 2) | os dois em `mapeamentos` | ✅ |
| conexão de fora pelo `127.0.0.1` do PC, sem bloqueio | TCP e UDP chegam | ✅ |
| `entrada` on | TCP novo cai, UDP chega, o console sai e o SSH responde; `descartes` `bloqueio: 2` | ✅ como documentado: só TCP novo |
| `entrada` off | TCP volta | ✅ |

Ainda não testado: KNULLI com o bloqueio de DNS (o reverso privado deve manter o SSH); fica para quando o pendrive
estiver no PC. A reação do KMP a cada bloqueio não é medida aqui: a bancada entrega os bloqueios, e o comportamento
do cliente fica com quem testa o KMP.

## Distribuição e recuperação

`./portbench setup --estado` informa em `redes` se há `ip` e os recursos QEMU `user`, `hubport` e `stream`. A consulta não inicia VMs. O instalador por usuário, RPM e DEB usam a seleção de arquivos de `lib/instalar.sh`. O RPM foi gerado sem instalação e conferido com `rpm -qlp` e `rpm -qpR`. Inclui o diagnóstico, a tela GTK e o exemplo, com dependências iproute e qemu-system-aarch64. O DEB declara iproute2 e qemu-system-arm. Conforme o [registro do E07](plano-redes.md#e07--validação-e-distribuição-do-mvp), o DEB foi gerado em um contêiner Debian trixie e o diagnóstico de rede respondeu com o QEMU 10.0.

A LAN usa sockets Unix e SLIRP sem privilégios adicionais. A instalação de pacotes pelo setup mantém a autorização existente. Se faltar um recurso opcional, consulte o [guia de redes](redes.md) e desligue os consoles antes de desconectar a VM. O retorno ao NAT exige retirar o vínculo explicitamente.

## EasyMesh lógico (E09)

Em 23/12/2026, `python3 tests/ensaio_mesh.py darkos rocknix-2` usou cópias temporárias no QEMU 11.1.3.
O cliente dArkOS passou do `ap1` ao `ap2` durante uma sessão UDP com o eco no ROCKNIX. Conservou MAC,
IPv4 `192.168.50.15` e porta UDP 60887. Para uma pausa solicitada de 1 s, o VR mediu 1.000,502 ms de
interrupção, 10 quadros descartados e mais 66,085 ms até a confirmação da aplicação. O cliente aguardava
50 ms entre tentativas, com timeout de 50 ms. É uma amostra da sonda nessa bancada. Ao desligar o
`ap2`, só o cliente associado ficou suspenso e o SSH continuou disponível. Religar o ponto retirou a suspensão.

## Mapeamento de portas (E12)

Em 23/12/2026, o ensaio abaixo executou o `port_mapper.py` original do KMP no dArkOS com Python 3 e
QEMU 11.1.3. O ensaio usa a infraestrutura de duas cópias temporárias e liga apenas a primeira.

```bash
python3 tests/ensaio_portas.py darkos rocknix-2 ../KMP/KMP/port_mapper.py
```

| Configuração | Resultado |
|---|---|
| UPnP e descrição malformada antes do IGD válido | KMP escolheu UPnP, abriu e renovou TCP e UDP |
| Só NAT-PMP | KMP registrou indisponibilidade do UPnP e usou NAT-PMP para TCP e UDP |
| Serviços desligados | KMP informou os dois métodos indisponíveis, sem regras |
| Apenas o aparelho externo, serviço inesperado ou XML acima de 1 MiB | Cada caso terminou sem mapeamento |

Nos dois casos positivos houve troca de dados TCP e UDP entre um cliente no PC e o eco da VM.
O IP externo informado foi 127.0.0.1. Após a remoção, a tabela ficou vazia e a conexão TCP foi recusada.
O ensaio usa a implementação de mapeamento do KMP com uma aplicação de eco, sem depender de pares públicos.
PCP, renovação, expiração, conflito de titularidade e portas reservadas têm testes sem VM em `tests/test_portas.py`.

## Casas e CGNAT (E10)

Em 23/12/2026, no QEMU 11.1.3, o ensaio sem disco `python3 tests/ensaio_slirp.py` enviou da mesma
porta da VM para duas portas de loopback do PC. No UDP o SLIRP conservou a porta 58414 e aceitou
um datagrama de uma terceira porta. No TCP escolheu 41068 e 33884. Uma conexão nova à primeira porta
recebeu recusa. A observação vale para destinos no mesmo IP.

Em seguida, duas cópias temporárias, dArkOS trixie 11182026 e muOS 2606, obtiveram o endereço visto
pelo refletor TCP e UDP. O agente trocou os resultados entre os consoles e coordenou a abertura simultânea.
A saída pelo PC ficou desligada nas duas redes. O broadcast de descoberta ficou isolado nos dois cenários.

```bash
python3 tests/ensaio_transito.py darkos muos casas
python3 tests/ensaio_transito.py darkos muos cgnat
```

| Cenário | Endereços observados | UDP direto | TCP direto |
|---|---|---|---|
| NAT independente | 192.0.2.1 e 192.0.2.2 | Sim, 6,66 e 866,86 ms | Sim, 12,21 e 8,47 ms |
| CGNAT simétrico | 198.51.100.1 nas duas casas | Sem sessão em 30 tentativas de 100 ms | Sem sessão em 4 s |

Cada tempo vai do início da tentativa até o recebimento dos dados do par, na ordem dArkOS e muOS.
É uma amostra por console. O início por SSH pode ter defasagem entre os consoles. Sob CGNAT, a porta UDP
vista pelo servidor mudou de 16384 para 16386 ao contatar o par na primeira casa e de 17408 para 17410
na segunda. Na WAN doméstica, ambos mantiveram 40000 em IPs distintos. O teste de dois VRs sem discos
confirmou que a regra NAT-PMP doméstica só permitiu entrada direta no cenário `casas`.

A coordenação pelo nó público real do KMP depende de T13.1. A medição atual usa sondas Python nos CFWs.

## Laboratório KMP (E13)

Em 23/12/2026, duas cópias por rodada, dArkOS trixie 11182026 e muOS 2606, executaram o sincronizador
do Client e o `kmp-torrentd` 0.2.11 no QEMU 11.1.3. A saída pelo host ficou desligada nas duas redes,
e o servidor ficou em namespace sem rota externa. Os dois consoles recusaram o head com a raiz oficial
e ativaram a sequência 3 com a raiz de teste. Os oito downloads passaram na verificação SHA-256.

| Cenário | UPnP | dArkOS | muOS |
|---|---|---|---|
| casas | Desligado | 530.744 bytes do nó | 530.744 bytes do nó |
| casas | Ligado | 530.744 bytes do nó | 235.832 bytes do dArkOS e 294.912 do nó |
| cgnat | Desligado | 530.744 bytes do nó | 530.744 bytes do nó |
| cgnat | Ligado | 530.744 bytes do nó | 530.744 bytes do nó |

Na segunda transferência de `casas` com UPnP, o tracker omitiu o seed para favorecer a descoberta direta.
O muOS encontrou o dArkOS pelo tracker e também obteve o nó pela troca de pares. A contagem usa
`kmp.getPeerTotals`. Sob CGNAT, as regras domésticas não produziram transferência direta nessa rodada.

As duas amostras de RSS dos serviços do laboratório sob CGNAT foram 85.648 e 87.056 KiB após os downloads.
A soma pode contar páginas compartilhadas mais de uma vez e exclui os QEMUs. Mantivemos dois consoles.
O runtime LÖVE estava ausente na cópia do dArkOS. O teste Lua executou a validação do catálogo e
`love.draw()` com funções gráficas simuladas. A navegação visual no CFW não foi medida.
[Reprodução e limpeza](laboratorio-kmp.md).

## Dual stack e IPv6 (E11)

Ensaios de 23/12/2026 com `tests/ensaio_ipv6.py <vm1> <vm2>` (QEMU 11.1.3, PC com IPv6 nativo), em cópias de
dArkOS trixie 11182026 + muOS 2606, de ROCKNIX 20261101 + KNULLI Scarab 20260511, de Arch R 3.1.2 + ROCKNIX e de AmberELEC 20230203 + ROCKNIX. O primeiro console fica numa casa
`dual-stack`, o segundo numa casa `ipv6`. Depois os dois vão para a mesma LAN `dual-stack` e, por fim, para a mesma
LAN com isolamento. As sondas são Python no convidado: o refletor do laboratório (TCP e UDP na porta 7000, prazo de
0,6 s), Cloudflare na porta 443 (`2606:4700:4700::1111` e `1.1.1.1`) e um par servidor/cliente com busca multicast
em `ff02::7d` e TCP.

| Verificação | dArkOS + muOS | ROCKNIX + KNULLI | Arch R + ROCKNIX | AmberELEC + ROCKNIX |
|---|---|---|---|---|
| Linha de base: refletor nas famílias do cenário | ✅ | ✅ | ✅ | ✅ |
| Corte de uma família: só ela cai, e volta ao religar | ✅ | ✅ | ✅ | ✅ |
| Reação de um cliente que tenta IPv6 e depois IPv4 (2 s por tentativa) | IPv6 em 0,02 s; sem IPv6, IPv4 em 2,03 s | IPv6 em 0,03 s; sem IPv6, IPv4 em 2,03 s | IPv6 em 0,07 s; sem IPv6, IPv4 em 2,04 s | IPv6 em 0,04 s; sem IPv6, IPv4 em 2,04 s |
| TCP IPv6 entre casas, multicast fica na casa | ✅ | ✅ | ✅ | ✅ |
| Internet ligada: IPv6 externo; IPv4 externo só em `dual-stack` | ✅ | ✅ | ✅ | ✅ |
| Corte total: as duas famílias caem; refletor, SSH e contagem `corte` ok | ✅ | ✅ | ✅ | ✅ |
| Reconexão da internet | ✅ | ✅ | ✅ | ✅ |
| Mesma LAN: descoberta multicast IPv6 e TCP nos dois sentidos | ✅ | ✅ | ✅ | ✅ |
| Cabo desligado 12 s: sem descoberta, SSH ok; volta depois | ✅ | ✅ | ✅ | ✅ |
| Isolamento: sem tráfego IPv6 entre consoles; refletor e SSH ok | ✅ | ✅ | ✅ | ✅ |

O SSH administrativo usou o IPv4 do gateway em todas as etapas, inclusive com o IPv6 ou o IPv4 dos jogos cortado. O
corte de uma família é um descarte silencioso, como uma queda da operadora: quem tenta as duas famílias só passa para
a outra quando esgota o próprio prazo.

### Limitações de cada CFW

| CFW | Endereço IPv6 | Link-local | DNS do anúncio (RDNSS) | `teste.portbench.test` |
|---|---|---|---|---|
| dArkOS | SLAAC com privacidade estável (NetworkManager) | sim | usado, depois do DNS IPv4 | ✅ nas duas famílias |
| muOS | SLAAC EUI-64 do kernel | **não** | ignorado (`udhcpc` só grava o IPv4) | ✅ no início; falha depois que o muOS troca o DNS por 1.1.1.1 |
| ROCKNIX | SLAAC com privacidade estável (systemd-networkd) | sim | via systemd-resolved (`127.0.0.53`) | ✅ nas duas famílias |
| KNULLI | SLAAC EUI-64 do kernel | sim | usado; o ConnMan põe IPv4 ou IPv6 primeiro, conforme o que chegar antes | ✅ |
| Arch R 3.1.2 | SLAAC EUI-64 do kernel (com o ajuste do perfil abaixo) | sim | via systemd-resolved (`127.0.0.53`) | ✅ nas duas famílias |
| AmberELEC 20230203 | **desligado pelo CFW**; religado, SLAAC EUI-64 | sim, depois de religar | usado, depois do DNS IPv4 | ✅ depois de religar |

- **muOS sem link-local.** O muOS não tem endereço `fe80::` na `eth0`, nem a rota `fe80::/64`. Ele não consegue
  responder a quem fala com ele por link-local: uma busca multicast enviada do link-local do outro console fica sem
  resposta. Num roteador real seria igual. O ensaio faz a busca a partir do endereço global, como um jogo que
  escolhe a interface. Com o muOS como cliente, a busca já sai pelo endereço global.
- **muOS e o DNS.** Algum tempo depois de ligar, ou depois de mudanças na rede, o muOS reescreve `/tmp/resolv.conf`
  com `nameserver 1.1.1.1`, ignorando o DNS do DHCP. No cenário `ipv6`, o 1.1.1.1 não é alcançável e nenhum nome
  resolve; use o endereço de `familias.servidor`. O mesmo vale para o DNS personalizado de T08.1 e para o DNS da LAN
  no corte da internet: o muOS deixa de usá-los.
- **KNULLI: o SSH caía com o IPv6 cortado (corrigido em 23/12).** Quando o ConnMan põe o DNS IPv6 do VR em primeiro
  lugar, o Dropbear consulta o reverso do cliente por ele. Com a família IPv6 cortada, o VR descartava a consulta, e
  o SSH esgotava o prazo no banner. Um desligamento pedido nesse estado ficava preso. Reproduzido de propósito, com
  o DNS IPv6 forçado no topo do `resolv.conf`: 8 de 8 tentativas falharam. Como no IPv4 (seção do KNULLI acima), o VR
  agora responde ao DNS da LAN mesmo com a família cortada. Depois disso, 8 de 8 passaram, e o ensaio completo
  passou com o DNS IPv6 primeiro.
- **Arch R ignora os anúncios.** O `/etc/sysctl.d/99-archr-networking.conf` liga `forwarding` e põe `accept_ra = 2` só
  em `all` e `default`. A `eth0` da VM já existe quando ele roda e fica com `accept_ra = 1`, e com `forwarding` ligado o
  kernel descarta os anúncios: sem SLAAC, o console fica só com o link-local. No aparelho é diferente: segundo o
  desenvolvedor da Arch R (23/12), quem configura a `wlan0` é o `iwd` (`EnableNetworkConfiguration` e `EnableIPv6`),
  que põe `accept_ra=0` e trata os anúncios por conta própria; o aparelho dele pegou endereço e rota pelo anúncio,
  numa rede com DHCPv6. Uma rede só com SLAAC, como a da bancada, ainda não foi confirmada no aparelho. O
  `forwarding=1` não é intencional e deve sair num próximo update da Arch R. Na VM, a rede é a `eth0` com ConnMan, sem
  `iwd`; para ela aceitar os anúncios como o aparelho, o perfil passa
  `sysctl.net.ipv6.conf.eth0.accept_ra=2` (e o mesmo para `default`) na linha de comando do kernel, aplicado antes do
  init, sem tocar na raiz do Arch R. Com isso, o ensaio completo passou.
- **AmberELEC desliga o IPv6.** O ConnMan da AmberELEC grava `IPv6.method=off` em todo serviço de rede, inclusive
  num recém-criado, e a `eth0` fica com `disable_ipv6=1` (nem link-local). É configuração do CFW, então o aparelho
  deve fazer o mesmo, e o perfil não muda isso. Para testar IPv6, religue pelo ConnMan:
  `connmanctl config <serviço> --ipv6 auto` (o serviço aparece em `connmanctl services`; a escolha fica gravada no
  disco da VM). O ensaio faz isso sozinho, registra `ipv6_desligado_pelo_cfw` no relatório e depois passou completo.
- **KNULLI e a bateria.** Nas cópias do ensaio, o `batteryplus` do KNULLI mostrou 4% a 8%. Não afetou a rede, mas
  a 0% na tela o próprio KNULLI desliga ([knulli.md](knulli.md#bateria)).

Ainda sem validação: o PC sem IPv6 nativo, caso em que a etapa externa do
ensaio é pulada e `familias.saida_ipv6` fica falso.
