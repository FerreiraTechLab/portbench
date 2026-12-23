# Redes virtuais na interface, CLI e agente

Uma VM sem vínculo usa NAT individual. Para testar descoberta de partidas, coloque dois consoles na mesma LAN. O roteador usa a conexão do PC para sair para a internet. Os comandos não mudam o roteador físico, as rotas do PC ou o firewall do host.

## Usar a interface

1. Abra **Redes → Nova rede** na barra lateral. Escolha `domestica` para iniciar com saída pelo host, `lan-offline` para iniciar sem internet ou `visitantes` para isolar os consoles com saída pelo host. Escolha `easymesh` para testar a troca entre dois pontos, `casas` ou `cgnat` para casas distintas e `dual-stack` ou `ipv6` para testar IPv6. Com IPv6, os detalhes da rede mostram o prefixo, a saída IPv6 externa e os botões **Cortar IPv4** e **Cortar IPv6**. A CLI escolhe a sub-rede automaticamente.
2. Selecione a rede em **Nova VM** ou nos detalhes da VM desligada. Para trocar de rede ou voltar a **NAT individual**, desligue os consoles das redes envolvidas. Se o vínculo falhar depois da criação da VM, repita só a seleção nos detalhes.
3. Em **Redes**, abra a rede para ver o roteador virtual, clientes ativos e vínculos offline. Uma reserva de IPv4 pode aparecer antes de o console obter o endereço por DHCP.
4. Com o roteador ativo, use **Cortar internet** ou **Restaurar internet**. Confira os consoles na confirmação. A mudança vale para toda a LAN até o último console sair. Saída permitida indica a política configurada, sem garantir acesso externo.
5. No grupo **Testes de rede** (só com o roteador ativo): **Bloqueios seletivos → Alterar**, **Atraso, perda e banda → Ajustar** (alvo WAN ou um console, e o sentido), **Quedas programadas → Programar** (a internet da casa ou o cabo de um console, com duração e início), **Eventos e métricas → Abrir** e **Valores do cenário → Restaurar**. Cada controle chama o mesmo comando da CLI descrito abaixo; um console com efeito de enlace aparece como "enlace alterado" na lista.

A janela consulta `portbench json --redes` periodicamente em segundo plano. Esse comando inclui redes, cenários e perfis no inventário. Se a consulta das redes falhar, o campo `erro_redes` informa o motivo e a lista de VMs continua disponível.

Para testar a integração GTK com uma biblioteca temporária, execute

```bash
GDK_BACKEND=x11 GSK_RENDERER=cairo PORTBENCH_TESTE_GTK=1 dbus-run-session -- xvfb-run -a python3 -m unittest discover -s tests -p test_gui_redes.py
```

## Criar uma LAN e testar uma queda

Escolha duas VMs desligadas em `./portbench agente estado`. Neste exemplo, ambas começam sem vínculo. Se houver homônimas, use a referência completa, como `muos@pc`.

```bash
./portbench rede cenarios
./portbench rede criar casa --cenario domestica
./portbench rede conectar casa muos
./portbench rede conectar casa darkos
./portbench rede listar
./portbench agente ligar muos
./portbench agente ligar darkos
./portbench rede estado casa
```

A primeira VM inicia o roteador. Aguarde os IPs aparecerem em estado. A presença do encaminhamento SSH não garante que o servidor do firmware já terminou o boot.

```bash
./portbench rede internet casa off
./portbench agente rede estado casa
./portbench rede internet casa on
```

O corte afeta todos os clientes de casa. A LAN e o SSH continuam funcionando. Como num roteador de casa com a WAN caída, o DNS da LAN continua respondendo na hora: NXDOMAIN para o reverso de IPs privados e SERVFAIL para os demais nomes. A política volta ao padrão do cenário quando o roteador encerra. O cenário `domestica` começa com saída permitida e `lan-offline` começa com saída bloqueada. Para escolher a faixa na criação, use por exemplo `--subrede 10.30.40.0/24`. O MVP aceita IPv4 privado /24 e até 16 reservas por rede.

## Clonar e editar uma rede

Em **Redes**, abra a rede e use **Clonar** para criar outra LAN com as mesmas configurações.
O novo cadastro recebe outro ID e uma sub-rede livre. A faixa DHCP mantém os últimos octetos.
Os vínculos, endereços reservados e MACs ficam na rede original. A cópia usa a política salva,
mesmo se a origem estiver com uma interrupção temporária.

Para editar, desligue os consoles da rede e escolha **Editar**. A CLI e o agente oferecem
os mesmos controles. O exemplo parte de uma rede `casa` já criada e pressupõe que a sub-rede
esteja livre. Vincular `muos` transfere a VM se ela já pertencer a outra rede.

```bash
./portbench rede clonar casa visita --subrede 192.168.61.0/24
./portbench rede editar visita --dhcp 192.168.61.100 192.168.61.110 --isolamento on --saida on
./portbench rede conectar visita muos
./portbench agente rede editar visita --reserva muos 192.168.61.109 --dns auto
./portbench rede estado visita
```

- Para começar diretamente com os consoles isolados e saída permitida, use
  `./portbench rede criar convidados --cenario visitantes`.
- A faixa admite até 16 endereços consecutivos entre .4 e .254. Repita `--reserva VM IPv4`
  para permutar IPs ou mudar a faixa e as reservas em uma operação. Nenhuma alteração é salva
  se houver IP duplicado ou reserva fora da nova faixa.
- `--dns auto` anuncia o DNS virtual .3. Um IPv4 público anuncia esse servidor aos convidados
  via DHCP. A resposta imediata de erro no corte só vale para o DNS virtual. Um servidor
  externo pode demorar a responder e afetar clientes que fazem consulta reversa no SSH.
- `--isolamento on` impede a troca direta de quadros entre consoles, inclusive ARP, broadcast
  e multicast. Mantém DHCP e administração pelo host. Use `off` para liberar a LAN novamente.
- `--saida off` inicia cada sessão sem internet. `rede internet visita on` permite a saída
  somente durante a sessão ativa. As edições preservam o nome do cenário de origem.

## Bloqueios seletivos

Com a rede ativa, um bloqueio derruba só uma parte da saída, para ver como o port se recupera. Vale para todos os
consoles da rede, combina com os outros e com o corte da internet, e some ao desligar o último console. Ligar ou
desligar um bloqueio não reinicia a rede nem derruba o SSH administrativo.

```bash
./portbench rede bloqueio casa dns on                # só o DNS
./portbench rede bloqueio casa udp on                # só o UDP
./portbench rede bloqueio casa https github.com on   # só o HTTPS de um domínio (e subdomínios)
./portbench rede bloqueio casa entrada on            # só as conexões vindas de fora
./portbench rede bloqueio casa dns off
./portbench rede bloqueio casa limpar                # desfaz todos
./portbench rede estado casa                         # mostra os bloqueios ativos
```

| Bloqueio | O que cai | O que continua |
|---|---|---|
| `dns` | UDP e TCP na porta 53, para qualquer servidor, inclusive o DNS virtual .3. Os nomes deixam de resolver (`curl` 6 ou 28) | Conexões por IP, a LAN e o SSH. O .3 ainda responde NXDOMAIN ao reverso de IPs privados, para o SSH de CFWs que consultam o nome do cliente (KNULLI) não cair |
| `udp` | Todo UDP para fora: trackers UDP, DHT, uTP, QUIC, um DNS público consultado direto | O TCP inteiro, inclusive o HTTPS, e o DNS virtual .3 (como o DNS de um roteador, que fica na LAN). A LAN, com descoberta UDP entre consoles |
| `https <domínio>` | Conexões TLS novas na porta 443 cujo SNI é o domínio ou um subdomínio dele. O console recebe um RST na hora (`curl` 35). Um ClientHello sem SNI é barrado se o IP de destino veio de uma resposta DNS desse domínio | Outros domínios, inclusive no mesmo IP, e conexões que já estavam abertas antes do bloqueio |
| `entrada` | Conexões TCP abertas de fora para um console | Tudo o que o console abre para fora e o SSH administrativo. Aplica-se às conexões TCP novas nas portas mapeadas |

O bloqueio de HTTPS olha só o começo da conexão, como um filtro por SNI de verdade: ele não decifra nada. Com `--dns`
apontando para um servidor público, o bloqueio de DNS também corta esse servidor, mas a resposta ao reverso privado
só existe no DNS virtual.

## Atraso, perda e banda

Com a rede ativa, `rede enlace` degrada um sentido de um enlace. O alvo é uma VM (o "cabo" daquele console) ou `wan`
(a saída da casa para a internet). Os efeitos são temporários: somem ao desligar o último console.

```bash
./portbench rede enlace casa muos envio --latencia 90 --jitter 5   # o que o muOS manda
./portbench rede enlace casa muos recepcao --perda 2,5              # o que o muOS recebe
./portbench rede enlace casa wan recepcao --banda 2000              # o download da casa inteira
./portbench rede enlace casa muos envio limpar
./portbench rede estado casa                                        # mostra os efeitos ativos
```

| Opção | Unidade | Faixa | Efeito |
|---|---|---|---|
| `--latencia` | ms, inteiro | 0 a 60000 | atraso fixo somado a cada quadro |
| `--jitter` | ms, inteiro | 0 a 60000 | variação uniforme de ±jitter em torno da latência, sem reordenar os quadros (um quadro nunca passa o anterior) |
| `--perda` | %, aceita decimal (`2,5` ou `2.5`) | 0 a 100 | cada quadro é descartado com essa probabilidade, de forma independente |
| `--banda` | kbit/s (1 kbit = 1000 bits), inteiro | 0 a 10000000 | limite de vazão; 0 é sem limite |

Uma nova chamada muda só as opções informadas e mantém as outras; `limpar` zera aquele sentido. Mudar um sentido
descarta os quadros que ainda esperavam na fila dele.

**Onde cada alvo age.**

- **VM, `envio`**: tudo o que o console manda, tanto para a LAN quanto para a internet.
- **VM, `recepcao`**: tudo o que o console recebe, da LAN e da internet.
- **`wan envio`** e **`wan recepcao`**: só o que sai para a internet ou volta dela. A LAN e os outros consoles da
  mesma casa não sentem nada.

Um quadro entre dois consoles passa pelo `envio` de quem manda e pela `recepcao` de quem recebe; um quadro para a
internet passa pelo `envio` da VM e depois pelo `envio` da WAN (e a volta, pela `recepcao` da WAN e depois a da VM).
Assim, um ping de A para B com 90 ms no envio de A e 40 ms na recepção de B soma ~130 ms ao RTT. O SSH administrativo,
o DHCP e as respostas do DNS no corte não passam pelas filas, então o acesso pelo agente continua mesmo com 100% de
perda.

Cada fila guarda até 1024 quadros ou 2 MB; o que passar disso é descartado na chegada. Com pouca banda, essa fila
também vira atraso, como num roteador doméstico com buffer grande. A precisão é a do relógio do VR (alguns ms) e o
efeito é medido no comutador, não no rádio: não há Wi-Fi para simular.

## Casas e CGNAT

Cada rede representa **uma casa**. Em **Redes → Nova rede**, crie duas redes no cenário `casas` ou duas
em `cgnat`. Ligue um console em cada uma. Os exemplos abaixo usam nomes de VMs de uma bancada de teste.
Conferir os vínculos atuais antes de conectar evita substituir uma associação que você queira manter.

```bash
./portbench agente estado
./portbench rede criar azul --cenario casas
./portbench rede criar verde --cenario casas
./portbench rede conectar azul darkos
./portbench rede conectar verde muos
# Depois de ligar as VMs
./portbench agente rede estado azul
./portbench rede estado verde
```

O trânsito conecta automaticamente as redes desses dois cenários, e as de `dual-stack` e `ipv6`
([Dual stack e IPv6](#dual-stack-e-ipv6)), no mesmo cadastro e diretório de execução.
As demais redes ficam fora. Os VRs usam sockets Unix privados. Cada casa tem DHCP, LAN e firewall próprios.
Broadcast e multicast ficam na casa de origem. A saída pelo PC começa desligada e pode ser habilitada por
casa com `rede internet azul on`. O refletor continua acessível com essa saída desligada.

| Campo em `transito` | `casas` | `cgnat` |
|---|---|---|
| `wan` | IPv4 individual de 192.0.2.0/24 | IPv4 individual de 100.64.0.0/24 |
| `publico` | Mesmo IP da WAN | 198.51.100.1 compartilhado |
| `nat` | Porta estável para destinos diferentes | Porta pública por destino, com filtro por IP e porta |
| Regra do E12 | Recebe conexões pelo IPv4 individual | Fica atrás do NAT da operadora |

O refletor distribuído em **203.0.113.1, porta 7000**, responde com uma linha `IPv4:porta` vista após
as traduções. Em UDP envie um datagrama. Em TCP basta conectar e ler. Em um CFW com Python 3, experimente

```bash
./portbench agente ssh darkos 'python3 -c "import socket; print(socket.create_connection((\"203.0.113.1\",7000),4).recv(64))"'
```

A GUI mostra as **Traduções observadas** e a CLI mostra os mesmos dados em `rede estado`.
Em `transito.traducoes`, siga `interna` → `porta_wan` → `externa` e confira o destino mais recente.
O estado resume até 32 traduções ativas. `recusados` conta tentativas sem regra, falhas de entrega
ao outro VR e bloqueios de retorno. O campo `transito` fica nulo com o VR parado.

Sem regra explícita, só um IP e porta já contatados podem responder. Para aceitar uma conexão nova em
`casas`, habilite o mapeamento e solicite uma porta na aplicação. Para bloquear novas conexões TCP use
`rede bloqueio azul entrada on`. O comando `rede enlace azul wan envio --latencia 80` acrescenta atraso
também ao trânsito. As regras do laboratório nunca abrem uma porta de aplicação no PC nesses dois cenários.

Há até 48 casas por trânsito. Cada VR reserva um bloco de 1024 portas por protocolo. A tradução dinâmica
expira após 120 s sem envio e mantém até 32 destinos por porta. Os endereços dependem da ordem de ativação.
O trânsito aceita TCP e UDP IPv4 sem opções nem fragmentação. O refletor TCP é uma sonda curta para medir
o endereço de saída. Os consoles usam suas próprias pilhas TCP para as sessões entre casas.

### Laboratório offline do KMP

Em `casas` e `cgnat`, o [laboratório do KMP](laboratorio-kmp.md) acrescenta serviços em 203.0.113.2.
A GUI e `rede estado` exibem o endereço enquanto o servidor está ativo.
No agente, consulte `transito.laboratorio`. O refletor de 203.0.113.1 continua independente.

## Dual stack e IPv6

Os cenários `dual-stack` e `ipv6` acrescentam IPv6 a uma casa. Eles fazem parte do trânsito, como `casas`:
cada rede tem um console por casa, e as casas se alcançam entre si. A saída pelo PC começa desligada.

```bash
./portbench rede criar azul --cenario dual-stack
./portbench rede criar verde --cenario ipv6
./portbench rede conectar azul darkos
./portbench rede conectar verde muos
# Depois de ligar as VMs
./portbench agente rede estado azul      # familias e clientes[].ipv6
```

| | `dual-stack` | `ipv6` |
|---|---|---|
| IPv4 do jogo | IPv4 individual no trânsito, como em `casas` | Nenhum: o IPv4 fica só para a administração |
| IPv6 | prefixo de laboratório `fd42:7062:0:N::/64` | o mesmo |
| `teste.portbench.test` | 203.0.113.1 e o servidor IPv6 | só o servidor IPv6 |

- **Endereços.** O VR anuncia o prefixo a cada 10 s, com o gateway em `fe80::2` e o DNS em `::3` (opção RDNSS).
  Os consoles se configuram sozinhos (SLAAC), sem DHCPv6. `N` segue a ordem de ativação da casa no trânsito. O
  estado mostra o prefixo, o DNS e o servidor em `familias`, e os endereços vistos de cada console em
  `clientes[].ipv6`.
- **Servidor de teste.** Em `[prefixo]::7000`, porta 7000, um refletor TCP e UDP responde com o `[endereço]:porta`
  que viu. Ele funciona sem internet e sem IPv6 no PC. O nome `teste.portbench.test` resolve pelo DNS da LAN, tanto
  pelo IPv4 quanto pelo IPv6.
- **Entre casas.** Não há NAT no IPv6: um console alcança o endereço global do outro diretamente. Conexões que
  chegam de outra casa passam, a menos que haja isolamento ou `rede bloqueio <rede> entrada on`. Multicast fica
  na casa de origem.
- **IPv6 externo.** A saída IPv6 pelo PC é uma capacidade detectada. São três condições, e `familias.saida_ipv6`
  só fica verdadeiro com as três: o PC tem rota IPv6 padrão (`rota_host`), o QEMU aceitou o IPv6 no SLIRP
  (`backend`) e a internet da rede está ligada. Só saem destinos globais (`2000::/3`) fora das redes locais do PC.
  Sem IPv6 no provedor, o laboratório continua funcionando.
- **Administração.** O SSH usa sempre o IPv4 do gateway, nos dois cenários e com qualquer família cortada.

**Cortar uma família.** `rede familia <rede> ipv4|ipv6 on|off` (ou os botões **Cortar IPv4** e **Cortar IPv6** nos
detalhes da rede) simula a perda de uma família: o tráfego dela some sem aviso, como numa queda da operadora. Um
cliente que tenta as duas famílias só passa para a outra quando esgota o próprio prazo. No ensaio, com 2 s por
tentativa, a conexão chegou pelo IPv4 em 2,03 s. Mesmo com a família cortada, o DNS da LAN continua respondendo na
hora (NXDOMAIN para o reverso de endereços privados e SERVFAIL para o resto), como um roteador doméstico. No cenário
`ipv6`, o IPv4 não pode ser religado. `rede restaurar` volta às duas famílias do cenário.

**Corte total e bloqueios.** `rede internet <rede> off` derruba a saída externa das duas famílias. A LAN, o servidor
de teste, o tráfego entre casas e o SSH continuam. Os bloqueios de [T08.5](#bloqueios-seletivos) também valem no IPv6:

| Bloqueio | Efeito no IPv6 |
|---|---|
| `dns` | O DNS em `::3` só responde o reverso privado, como no IPv4 |
| `udp` | Todo UDP cai, exceto o DNS da LAN |
| `https <domínio>` | O IPv6 não confere o nome do site: **todo** HTTPS por IPv6 cai, e o cliente volta ao IPv4, onde o filtro por domínio vale |
| `entrada` | Conexões TCP novas vindas de outra casa caem |

Em `rede eventos`, os descartes `familia` contam o que caiu por uma família cortada, `corte` o que sairia pela
internet desligada e `pausa` o que caiu com o cabo desligado. Os limites conhecidos de cada CFW estão na
[matriz](matriz-redes.md#dual-stack-e-ipv6-e11).

Limites: só o prefixo de laboratório (sem delegação de prefixo nem DHCPv6) e até 12 endereços por console. Cabeçalhos
de extensão e fragmentos IPv6 são descartados. O ping (ICMPv6) funciona entre consoles e para os endereços do VR, mas
não para fora.

## Mapeamento de portas

Os serviços começam desligados em todas as redes. Em **Redes → Editar**, escolha os serviços que devem
iniciar com a rede parada na próxima sessão. Com a rede ativa, abra **Mapeamento de portas → Configurar**
para mudar só a sessão atual. As portas criadas pelos consoles aparecem nos detalhes da rede.

```bash
# Com as VMs desligadas, salve o padrão da rede.
./portbench rede editar casa --upnp on --natpmp off
# Com o VR ativo, altere a sessão.
./portbench rede servico casa upnp off
./portbench agente rede servico casa natpmp on
./portbench agente rede estado casa
./portbench rede eventos casa
```

O agente aceita os mesmos comandos. `servicos` mostra a configuração atual e `mapeamentos` informa VM, IPv4,
método, protocolo, portas externa e interna e segundos restantes. A opção `natpmp` controla também o PCP.
O console pede a publicação. Em `casas` e `cgnat`, veja a WAN virtual acima. Nos demais cenários, do PC, conecte-se a **127.0.0.1** na porta externa indicada. Outros processos
locais do PC também podem acessá-la. O QEMU auxiliar abre as portas exclusivamente no loopback.
O SSH administrativo usa regras separadas. A queda da WAN ou a suspensão do console interrompe a entrega dos
dados mapeados. Uma regra pode continuar listada até expirar.

* UPnP usa descoberta SSDP, descrição HTTP e WANIPConnection com adição, remoção, IP externo e listagem
  por índice. O HTTP do VR aceita um pedido por conexão e até 32 KiB por pedido.
* NAT-PMP e PCP usam UDP 5351 no gateway. O VR atende consulta de endereço e mapeamento TCP/UDP no
  NAT-PMP e ANNOUNCE e MAP IPv4 sem opções no PCP. Se a porta sugerida for zero, tenta a porta interna.
* Cada rede aceita até 64 regras por até 24 horas. O prazo zero do UPnP vale 24 horas. No NAT-PMP e no PCP,
  zero remove a regra. Renovar atualiza o prazo. Desligar o serviço, desconectar a VM ou restaurar o cenário
  remove as regras correspondentes. O VR recusa portas abaixo de 1024, portas SSH da rede, 1900, 5000,
  5001 e 5351, conflitos de publicação e pedidos em nome de outro console.

### Aparelho SSDP simulado

Use `./portbench rede servico casa ssdp malformado` e inicie a descoberta no cliente. Esse aparelho é
independente do anúncio principal. O modo `off` o remove. Para testar o silêncio total, desligue também
`upnp` e `natpmp`. Os casos usam destinos fixos e o VR não faz consultas externas.

| Modo | Resposta à busca |
|---|---|
| `segundo` | Outro IGD no mesmo gateway, porta 5001, compartilhando o serviço UPnP |
| `externo` | LOCATION em 100.64.0.1, fora da LAN e bloqueado pela política de saída |
| `malformado` | XML incompleto |
| `grande` | XML maior que 1 MiB |
| `inesperado` | Serviço de impressora |

## EasyMesh lógico

O cenário `easymesh` tem dois pontos, `ap1` (controlador) e `ap2` (agente), na mesma LAN com DHCP único e saída
pelo host. Cada console começa no `ap1`. Em **Redes**, abra a rede, confira quais consoles estão em cada ponto
e use **Mover para ap2** durante uma sessão. Na CLI, com duas VMs disponíveis e desligadas, use por exemplo

```bash
./portbench rede criar casa --cenario easymesh
./portbench rede conectar casa darkos
./portbench rede conectar casa rocknix-2
# Ligue as duas VMs e inicie a sessão entre elas antes da troca.
./portbench rede mover casa darkos ap2 --duracao 1
./portbench agente rede estado casa
./portbench rede eventos casa
./portbench rede ponto casa ap2 off
./portbench rede ponto casa ap2 on
```

O agente aceita as mesmas operações com `./portbench agente rede`. A duração padrão é 0,5 s e o intervalo
aceito vai de 0 a 86400 s. Zero troca o ponto sem pausa. O destino precisa estar ligado. Uma troca em curso
impede desligar o destino ou programar uma queda para a mesma VM. Desligar um ponto suspende os dados dos
seus clientes até religar o ponto ou movê-los manualmente. DHCP e SSH administrativo continuam. A associação
dura até o console desconectar. `rede restaurar casa` cancela trocas, liga ambos os pontos e volta todos ao `ap1`.

Em `clientes[]`, `ponto` indica o destino desde o início da troca. Consulte `troca` para a última medição e
`rede eventos` para a cronologia da sessão. O VR usa um único relógio monotônico para medir os dois intervalos.

* `interrupcao_ms` mede do início da suspensão pela troca até a liberação. Fica nulo durante a troca.
* `perdidos` conta quadros de dados descartados pelo VR na entrada e na saída da VM durante a troca.
  Exclui ARP, tráfego administrativo e quadros já enfileirados antes do corte.
* `recuperacao_aplicacao_ms` mede da liberação até a confirmação da aplicação. Fica nulo sem confirmação.
  Para instrumentar um cliente como em `tests/ensaio_mesh.py`, envie ao par por UDP na porta 32309
  `PB09?` seguido de quatro bytes de sequência. Após validar o eco, envie `PB09!` com a mesma sequência
  pelo mesmo socket ao mesmo destino. Só vale o último pedido observado depois da liberação.
  O VR confia nessa indicação do cliente. Um jogo sem essa instrumentação requer medição própria.

## Quedas programadas, eventos e métricas

Uma queda programada corta a internet da casa, ou o "cabo" de um console, por um tempo definido e depois restaura
sozinha o estado de antes. Serve para medir quanto o port leva para perceber a queda e para se recuperar.

```bash
./portbench rede interromper casa internet 30          # sem internet por 30 s, a partir de agora
./portbench rede interromper casa muos 8 --em 60        # cabo do muOS desligado por 8 s, daqui a 1 min
./portbench rede eventos casa                           # linha do tempo e métricas
./portbench rede eventos casa --desde 12                # só os eventos depois do número 12
./portbench rede restaurar casa                         # volta aos valores do cenário
```

- **Tempos** em segundos, com decimal (`2,5` ou `2.5`): duração de 0,1 a 86400, início (`--em`) de 0 a 86400.
- **Internet**: como `rede internet off`, a LAN e o SSH continuam. **Cabo de um console**: ele some da LAN e da
  internet (nada entra nem sai), mas o SSH administrativo continua, para o agente acompanhar o que o port faz. A VM
  precisa estar conectada à rede; se ela se desligar antes do início, a queda é cancelada e isso aparece nos eventos.
- **Restauração**: volta ao estado de antes da queda, não ao padrão. Se a internet já estava cortada à mão, continua
  cortada. Só uma queda por alvo de cada vez (a internet e cada console são alvos diferentes); a segunda é recusada
  com `conflito`.
- **`restaurar`** cancela as quedas agendadas e em curso e volta aos valores do cenário: a saída padrão (`domestica`
  com internet, `lan-offline` sem), sem pausas, sem efeitos de `rede enlace` e sem bloqueios.

Os eventos guardam os últimos 500 acontecimentos da rede desde que o roteador subiu: cada mudança de internet, pausa,
enlace e bloqueio, com a `origem` (`manual` para a CLI, o agente e a interface; `agendada` para o início de uma queda;
`restauracao` para a volta), além das conexões e do DHCP de cada console (`console`). Cada evento tem a hora e `t`,
os segundos desde o início do roteador no relógio monotônico; a janela de uma queda é a diferença de `t` entre o corte
e a restauração (no ensaio, 20,001 s para 20 s pedidos).

As métricas contam, desde o início do roteador, os quadros e bytes de dados que cada console mandou e recebeu e os que
passaram pela WAN (sem ARP, DHCP nem SSH administrativo), e os descartes por motivo: `corte` (iria para a internet
cortada), `pausa` (cabo desligado), `bloqueio`, `enlace_perda` e `enlace_fila` (perda sorteada e fila cheia de `rede
enlace`). Para medir um intervalo, guarde as métricas antes e subtraia. Tudo isso some quando o último console
desliga.

## Voltar ao NAT individual

```bash
./portbench agente desligar muos
./portbench agente desligar darkos
./portbench rede desconectar casa muos
./portbench rede desconectar casa darkos
./portbench rede remover casa
```

O último desligamento libera o roteador. A configuração fica salva até a remoção explícita. Para editar vínculos, desligue a VM e aguarde a parada das redes envolvidas. Conectar uma VM já vinculada a outra rede transfere o vínculo. Se quiser preservar a configuração anterior de um teste, registre primeiro a rede original.

Repetir uma conexão na mesma rede mantém MAC e reserva. Desconectar uma VM já sem vínculo mantém o NAT individual. Indicar a rede errada ao desconectar gera erro. Criar uma rede já existente retorna conflito e conserva a original. Somente a CLI permite remover uma rede vazia e parada. A remoção não apaga VMs, imagens ou snapshots.

## Quando algo falha

As respostas JSON trazem `codigo_erro` e `erro`. O `<id>` da rede aparece em `./portbench rede estado <rede>`.

| Sintoma | O que fazer |
|---|---|
| `dependencia_ausente` ao ligar, ou `redes` incompleto em `./portbench setup --estado` | Instale o que falta pelo setup (`ip` e o QEMU com `user`, `hubport` e `stream`). Enquanto isso, a VM funciona no NAT individual. |
| `falha_inicio` ou `erro_vr` | O roteador não subiu ou parou. O motivo (por exemplo, uma porta SSH ocupada por outro programa) fica em `$XDG_RUNTIME_DIR/pbvr-$(id -u)/<id>/log`. Corrija e ligue a VM de novo; um roteador que falhou pode ser iniciado outra vez. |
| `ocupado` | O roteador anterior ainda está encerrando. Espere alguns segundos e repita. |
| `rede_em_uso` ou `vm_ligada` | Desligue todas as VMs das redes envolvidas antes de editar vínculos. |
| `ipv4` nulo em `clientes` | O CFW ainda não pediu o endereço (leva 20–40 s depois de ligar). Se não vier, confira a rede no console da VM. |
| VM "ligada sem conexão ao VR" | O roteador caiu com a VM ligada. A VM não reconecta sozinha: desligue-a e ligue de novo. Sem SSH, o desligamento usa o botão virtual. |
| `rotas_disponiveis` falso | O roteador não conseguiu ler as rotas do PC e fechou a saída. A LAN e o SSH continuam. Confira `ip -j -4 route show table all`. |
| Saída permitida, mas sem internet | A política não garante conectividade. Confira a internet do PC e teste de dentro da VM com `curl`. |
| No corte, o `curl` dá 6 (nome) ou 28 (IP) | Esperado: o DNS da LAN responde com erro na hora e a saída fica bloqueada. |

Se nada disso resolver, volte a VM ao NAT individual (seção anterior) para continuar testando o port sem a LAN.

## Automação

`./portbench rede ajuda` mostra as operações. Use `--json` na CLI ou `./portbench agente rede` com os mesmos argumentos, exceto remover. Ambos usam [a mesma implementação](../lib/rede_cli.py). Cada chamada JSON produz um objeto em stdout. O código de saída é 0 para sucesso, 1 para falha e 2 para uso incorreto. Em erros de rede, consulte `codigo_erro` e `erro`.

| Campo de estado | Como interpretar |
|---|---|
| id, rede, cenario | Identificador estável, nome e cenário |
| subrede, gateway, dns, dhcp | Configuração da LAN |
| isolamento, saida_padrao | Isolamento entre consoles e política de saída persistente |
| dns_configurado, dns | Escolha salva (auto ou IPv4) e endereço anunciado por DHCP |
| estado | Estado do roteador. A rede pode estar cadastrada e parada |
| vinculos | Todas as VMs cadastradas, inclusive de bibliotecas desconectadas |
| clientes | Vínculos com conexão ao VR neste momento |
| ipv4_reservado, ipv4 | Reserva persistente e IP atribuído pelo DHCP nesta sessão. Antes da concessão, ipv4 é nulo |
| ssh_configurada, ssh_porta, ssh_ativo | Porta configurada, encaminhamento atual em 127.0.0.1 e disponibilidade do encaminhamento |
| internet_permitida | Política de saída do roteador |
| internet_observada | Resultado de medição, nulo quando desconhecido. O gerente não faz sondas externas automaticamente |
| rotas_disponiveis | Leitura das rotas do host pelo VR. Sem leitura válida o filtro fecha a saída |

`./portbench agente estado [vm]` mantém os campos anteriores e inclui `rede` por VM. O valor nulo significa ausência de vínculo. Uma falha de leitura pode aparecer em `erro_rede` sem impedir a consulta ao estado básico.

O [ensaio automatizado](../tests/ensaio_cli.py) usa cópias temporárias dos discos e consome somente JSON para criar, conectar, ligar, suspender a saída, restaurar e desligar. Requer duas VMs de teste desligadas da mesma biblioteca, com curl e espaço para as cópias. Usa HTTPS em 1.1.1.1. Para testes sem convidados, execute `python3 tests/test_rede_cli.py`.

Veja também o [formato do cadastro](cadastro-redes.md) e os [limites de isolamento e fidelidade do roteador](roteador-virtual.md).
