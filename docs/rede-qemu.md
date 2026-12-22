# E01 — Prova de rede com o próprio QEMU

Em Fedora com QEMU ARM64 11.1.3, a bancada conseguiu usar três processos sem máquina convidada (`-M none`), sem discos, sem TAP e sem sudo. Um processo representa o roteador e os outros dois representam as conexões dos consoles. O teste usa apenas a biblioteca padrão do Python.

```bash
PORTBENCH_TESTE_REDE=1 python3 tests/test_rede_qemu.py -v
```

O teste cria sockets Unix em um diretório temporário privado e abre uma porta TCP temporária em 127.0.0.1. Precisa de permissão para sockets locais. A restrição do backend de usuário fica ligada e IPv6 fica desligado durante toda a execução.

## Como funciona

- O processo do VR liga um backend `user` (SLIRP) e dois `stream` a um mesmo hub com `hubport`. Cada cliente se conecta ao VR por um socket Unix próprio.
- Cada cliente usa um segundo socket para o teste injetar e ler quadros Ethernet. Numa VM de verdade, o dispositivo virtio-net-pci ocuparia esse lugar, conectado diretamente ao stream.
- O hub replica os quadros entre as portas, inclusive unicast. Essa configuração serve para a LAN de teste compartilhada. O isolamento entre clientes exigirá filtragem ou outra topologia.
- O QEMU pode avisar que o hub está sem placas de rede. Neste teste só há backends. A prova de funcionamento é a entrega dos quadros.

## Resultados e limites do teste sem discos

| Verificação | Resultado |
|---|---|
| UDP de descoberta | Broadcast recebido intacto nos dois sentidos |
| DHCPv4 | Duas ofertas distintas na faixa 192.168.50.0/24 para MACs diferentes |
| Gerenciamento | Com `restrict=on`, a conexão local gerou um SYN para 192.168.50.15 na porta 22 do primeiro cliente simulado |
| Ainda sem prova | Concessão completa e estável, autenticação SSH, saída pelo host, corte ao vivo e recuperação, IPv6 e boot dos CFWs |

O teste repete os pedidos DHCP em ordem inversa e confere as ofertas por MAC. Uma oferta DHCP por ordem de chegada não basta como identidade.

## Pontos de integração

- Em `portbench`, o caminho de `run` monta `NET` com `user,id=n0`, acrescenta `hostfwd` e usa `virtio-net-pci`. Para VMs vinculadas, usar stream com MAC exclusivo e transferir o encaminhamento para o VR. Preservar o NAT individual e `--no-ssh`.
- O reinício procura o argumento literal de rede no processo da VM. Com um VR separado, esse teste precisa considerar o encaminhamento do roteador. SSH, desligamento e agente devem continuar usando a porta local da VM.
- Em `guest/launch.sh`, a primeira interface esperada é eth0. Quando disponível, udhcpc chama `guest/udhcpc.script` para configurar endereço, rota e DNS. O muOS adapta wlan0 para eth0 durante o provisionamento e o dArkOS usa NetworkManager. Conferir a sequência de boot nos demais perfis antes de alterar o convidado.

### Caminho de boot em cada perfil

O provisionamento comum instala `guest/launch.sh` e `guest/udhcpc.script`. O primeiro preserva o IPv4 que o CFW já tiver configurado. Se faltar IPv4 e existir udhcpc, tenta DHCP em eth0. Nesse caso o segundo script instala o endereço, a primeira rota padrão e os servidores DNS recebidos. O levantamento abaixo combina leitura dos scripts com observação dos dois convidados disponíveis.

| Perfil | Entrada no boot e configuração |
|---|---|
| muOS | S99muos.sh inicia o launcher. O provisionamento adapta wlan0 para eth0 e delega DHCP ao launcher. |
| dArkOS | Serviço após NetworkManager. No ensaio, rota DHCP e DNS 192.168.50.3 pelo NetworkManager. |
| ROCKNIX | O script de inicialização do perfil chama /opt/studio/launch.sh. No ensaio, systemd-resolved em 127.0.0.53 com 192.168.50.3 em eth0. |
| Arch R | O script do perfil monta Mesa e executa o launcher comum antes da interface. |
| AmberELEC | O start.sh inicia o launcher no armazenamento gravável antes do EmulationStation. |
| KNULLI | S30portbench inicia o launcher antes do S31emulationstation. |

Nos quatro perfis sem execução real, confirmar em E07 qual serviço obtém a concessão primeiro e se o CFW reescreve rota ou DNS.

## Decisão para o MVP

Usar **um QEMU sem convidado por rede**, com SLIRP para DHCP, DNS, NAT e encaminhamentos administrativos. Conectar cada console a um socket Unix próprio no comutador em Python. O comutador encaminha a LAN e aplica o corte por cliente antes de entregar quadros ao QEMU ou aos pares.

A primeira prova usava um segundo QEMU como hub. Os quadros entre consoles não passavam pelo filtro da saída. A nova disposição permite interromper também a comunicação entre consoles e elimina esse processo extra. Cada console conserva uma única placa eth0. Uma segunda placa administrativa exigiria configurar os seis CFWs e verificar se o jogo escolhe a interface certa. A porta SSH de cada VM continua em 127.0.0.1, em 2223 e 2224 neste ensaio.

| Alternativa | Avaliação para a bancada |
|---|---|
| SLIRP e comutador por sockets Unix | Validado sem sudo, TAP ou regras no host. Broadcast e isolamento por cliente funcionaram. IPv6 e simulação de atraso precisam de testes próprios. |
| Bridge em namespace Linux | Boa candidata para filas e perda com tc/netem, IPv6 e regras com nftables. Exige preparar TAP, bridge e permissões administrativas no namespace, além de DHCP e saída. Aumenta o trabalho de instalação e limpeza. |
| passt ou pasta | Candidatos para saída em espaço de usuário ou integração com um namespace. Ainda exigiriam organizar a LAN compartilhada, reservas e política por cliente. Reavaliar se o SLIRP limitar IPv6 ou desempenho. |

No Fedora de teste estavam disponíveis /dev/net/tun, tc, nft, dnsmasq, passt e pasta. A comparação das alternativas é arquitetural. Somente a opção escolhida foi executada com os CFWs. Nenhuma bridge, regra de firewall ou interface física foi alterada.

## Resultados com dois firmwares

O VR antecipa DHCPDISCOVER em ordem fixa para os dois MACs e confere as ofertas antes do boot. O ROCKNIX foi iniciado primeiro e aguardou 60 segundos no initramfs. O dArkOS terminou o boot antes. O teste sem discos cobre a inversão efetiva dos pedidos DHCP.

| Cliente | Porta local | IPv4 em eth0 | Gateway |
|---|---|---|---|
| teste1 • dArkOS | 2223 | 192.168.50.15/24 | 192.168.50.2 |
| teste2 • ROCKNIX | 2224 | 192.168.50.16/24 | 192.168.50.2 |

| Prova | Observação |
|---|---|
| DNS e saída pelo host | Ambos resolveram example.org e receberam HTTP 200 via HTTPS. Por IP, ambos receberam HTTP 301 de 1.1.1.1. |
| Pausa individual, alternada | Os pings entre os consoles falharam nas duas direções. HTTPS expirou no console suspenso e o outro recebeu HTTP 200. SSH permaneceu disponível. Após cada retorno, ping e HTTPS funcionaram. |
| Queda geral | As duas novas conexões a 1.1.1.1 expiraram em 7 s. Descoberta por broadcast UDP, resposta direta e leitura de logs pelo agente funcionaram. Com a saída restaurada, ambos receberam HTTP 301. |
| TCP em curso | No dArkOS, a sonda estabeleceu TLS, cortou a saída, enviou HEAD e esperou 2 s sem resposta. Após reabrir a saída recebeu HTTP 301 no mesmo socket. A perda temporária permite retransmissão. Uma queda longa pode encerrar a sessão. |
| Limpeza | Os dois desligamentos pelo agente tiveram sucesso. O VR encerrou e a biblioteca temporária foi descartada. As gravações dos convidados usaram -snapshot. |

### Custo do VR

| Janela | Duração | CPU média de um núcleo | RSS ao final |
|---|---:|---:|---:|
| Duas VMs em repouso, saída bloqueada | 30,1 s | 0,10% | 55,3 MiB |
| Sequência de sondas, incluindo esperas | 77,9 s | 0,67% | 55,3 MiB |

A medição soma tempo de usuário e sistema de /proc/PID/stat do comutador Python e do QEMU do VR, dividido pelo tempo monotônico decorrido. A soma de RSS pode contar páginas compartilhadas duas vezes. Exclui os consoles, o agente e o processo da sonda. É uma amostra de carga leve, sem estimativa de vazão máxima.

## Limites do protótipo

- A saída permite TCP e UDP para IPv4 global, DNS no VR e tráfego de administração. IPv6, fragmentos IPv4, opções IPv4 e ICMP externo ficam fora da prova. A LAN tem encaminhamento próprio.
- Os filtros descartam destinos privados e compartilhados na saída. O ensaio pressupõe convidados de confiança. Antes de uso geral, tratar rotas privadas com endereços globais, validar o estado dos fluxos administrativos e testar isolamento entre redes. O filtro experimental não substitui um firewall do host.
- A pausa é lógica. O enlace continua ativo para ARP, DHCP e SSH. Não há simulação de remoção da placa.
- As ofertas antecipadas não garantem reservas persistentes. Validar concessões antigas e reinício do VR antes do MVP. A integração normal ainda precisa tratar --no-ssh e a detecção de hostfwd no reinício.
- Os arquivos de controle pertencem ao ensaio. Em E03, substituir o laço síncrono por filas limitadas por cliente e tratar falhas de conexão sem afetar os demais.

### Como repetir

Usar duas VMs desligadas da mesma biblioteca, com imagem.img, chave comum, portas SSH distintas e livres, curl e Python 3 nos convidados. Reservar os nomes teste1 e teste2. Não usar as VMs originais ao mesmo tempo. O ambiente temporário referencia seus discos. Não interromper o VR enquanto houver convidados ligados.

No primeiro terminal, na raiz do projeto, executar `python3 tests/ensaio_rede.py darkos rocknix-2`, ajustando os nomes conforme `./portbench agente estado`. Manter o processo aberto. No segundo terminal, exportar as duas variáveis impressas pelo ensaio com `export` antes da linha. Conferir se a biblioteca exibe apenas teste1 e teste2.

```bash
./portbench agente estado
./portbench agente ligar teste2 --sem-menu
./portbench agente ligar teste1 --sem-menu
./portbench agente ssh teste1 'hostname; ip -4 addr show eth0; ip route'
./portbench agente ssh teste2 'hostname; ip -4 addr show eth0; ip route'
```

Esperar que ambos respondam por SSH. Executar `python3 tests/sonda_rede.py`. A sonda alterna a saída do VR e restaura o estado anterior ao terminar. Mesmo se a sonda falhar, desligar os clientes ativos pelo agente. Depois de confirmar o desligamento de ambos, encerrar o ensaio.

```bash
./portbench agente desligar teste1
./portbench agente desligar teste2
./portbench agente estado
touch "${PORTBENCH_DATA:?}/encerrar"
unset PORTBENCH_DATA PORTBENCH_ENSAIO_REDE
```

Para medir uma etapa, criar o arquivo vazio `medir` na biblioteca temporária antes dela e renomeá-lo ao final. O VR imprime os valores no primeiro terminal. O arquivo `online` habilita a saída e os arquivos `pausa1` e `pausa2` suspendem os dados de cada console. A sonda gerencia esses três arquivos durante a execução. Para repetir a leitura de logs com a saída fechada, usar `agente ssh` para gravar algumas linhas de journalctl em /tmp no convidado e consultar esse arquivo com `agente log`.
