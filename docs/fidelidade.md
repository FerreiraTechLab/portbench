# Fidelidade: o que a VM reproduz e o que não reproduz

O portbench roda o **userland original** do CFW sobre um **kernel e uma pilha gráfica genéricos**.
Isso define o que um teste nele prova e o que não prova.

## Original do CFW

* glibc, libstdc++ (quando for a mais nova), OpenSSL, Python, BusyBox, udev, PipeWire
* scripts de boot e de configuração, incluindo o reset de fábrica
* PortMaster instalado pelo próprio CFW: `control.txt`, `device_info.txt`, `funcs.txt`
* caminhos de diretório, variáveis de ambiente que os ports recebem
* identidade do aparelho (nome, resolução, número de analógicos). A resolução da tela da VM pode ser outra
  (`portbench resolucao`), mas o resto da identidade continua sendo a do aparelho do perfil: um port que escolhe o
  layout pelo nome do aparelho (`device_info.txt`) não vê a mudança
* mapeamento do controle (a linha do gamecontrollerdb do aparelho)

**Um port que funciona na VM acerta caminhos, bibliotecas, dependências e controles do CFW.**

## Substituído

| Camada | No aparelho | Na VM | Consequência |
|---|---|---|---|
| Kernel | BSP antigo (4.9 no H700, 4.4 no RK3326) | 6.12 genérico | syscalls novas (`io_uring`, `statx`…) passam na VM e falham no aparelho |
| GPU | Mali (blob ou Panfrost) | Mesa virgl na GPU do PC | bugs e limites de driver, precisão de shader e extensões diferem |
| SDL | build do CFW (no muOS, só Mali e com patches) | muOS: 2.28.5 oficial com KMSDRM. dArkOS: o SDL do próprio CFW | no muOS, patches do CFW (rotação, scaler) não estão presentes |
| Áudio | placa do aparelho | virtio-snd | dArkOS: o `dmix` não toca no virtio-snd; na VM a saída vai direto para a placa e dois programas não tocam ao mesmo tempo |
| CPU | ARM real | ARM emulado (TCG) num PC x86 | **desempenho não representa o aparelho** |
| Controle | gpio/adc do aparelho | teclado do PC via uinput | só os códigos de evento mudam; quem lê evdev cru (ex.: `muinput`) não reconhece |
| Rede | Wi-Fi | NAT individual ou LAN compartilhada com SLIRP | IPv4 virtual (IPv6 de laboratório em `dual-stack` e `ipv6`), sem rádio, roaming ou medição do CGNAT da operadora |
| Interface | muX e outros frontends | não roda | testa-se o port, não o menu do CFW |
| Bateria | PMIC do aparelho (axp2202 no H700, rk817 no RK3326) | `test_power` do kernel, guiado por `guest/battery.sh` | carga, tensão (pela curva do perfil) e carregador são simulados; consumo real não |
| Botão de energia | tecla do PMIC | `gpio-keys` do QEMU, ligado ao nó que o CFW lê | suspender na VM não economiza nada: só exercita o caminho de suspender e voltar do CFW |

## O que ainda exige o aparelho

* desempenho e uso de memória real
* código de rede sensível a socket e kernel
* qualquer coisa que dependa do driver Mali
* hotkeys e integrações com o frontend do CFW

## Rede virtual

**O que é reproduzido.** Na LAN compartilhada, cada console recebe um IPv4 fixo por DHCP numa /24 privada, com o
gateway em `.2` e o DNS em `.3` por padrão. Com isolamento desligado, broadcast, multicast e sessões TCP/UDP circulam entre os consoles da mesma rede, e só
entre eles. O cenário `visitantes` bloqueia a comunicação direta entre consoles. Em `domestica` a saída usa a conexão do PC; em `lan-offline` começa bloqueada. O corte da internet vale para
a LAN inteira, como a queda da WAN num roteador de casa: a LAN, o DHCP e o SSH administrativo continuam, e o DNS da LAN
responde na hora com erro (NXDOMAIN para o reverso de IPs privados, SERVFAIL para os outros nomes) em vez de ficar
mudo. Isso importa: o Dropbear do KNULLI procura o nome de quem conecta, e com o DNS mudo o SSH caía.

**O que é diferente do aparelho.**

* Wi-Fi: não há rádio, sinal, latência variável, roaming nem economia de energia da placa. A interface no convidado é
  uma placa cabeada virtual, e um CFW que espera `wlan0` pode se comportar diferente.
  O [EasyMesh lógico](redes.md#easymesh-lógico) mantém a mesma placa e interrompe a entrega de dados no VR.
  A troca é manual. Os tempos da sonda dependem também do agendamento das VMs e da frequência dos pedidos.
* A saída passa pelo SLIRP do QEMU, que faz NAT no espaço do usuário: não é o NAT do roteador de casa nem o CGNAT da
  operadora. O [mapeamento](redes.md#mapeamento-de-portas) do VR simula um subconjunto de UPnP IGD, NAT-PMP e PCP.
  Em [casas e CGNAT](redes.md#casas-e-cgnat), o VR traduz os quadros entre processos locais e as regras
  de porta ficam na WAN virtual. Nos demais cenários o endereço externo é 127.0.0.1 no PC.
  O NAT simétrico é um modelo escolhido para a bancada. Outras operadoras podem usar políticas diferentes.
  A conexão externa opcional pelo PC segue o caminho normal do SLIRP. Atraso, perda e banda
  são simulados no comutador ([redes.md](redes.md#atraso-perda-e-banda)): perda independente por quadro, jitter
  sem reordenação e um buffer fixo, sem as rajadas de perda, a retransmissão da camada de enlace nem a variação de
  sinal de um Wi-Fi real. Os bloqueios seletivos (só DNS, só UDP, só o HTTPS de um domínio, só a
  entrada) existem, mas o de HTTPS olha só o SNI: um cliente com ECH ou sem SNI só é barrado pelo IP resolvido.
* Só TCP e UDP saem. ICMP para fora (ping, traceroute), fragmentos e opções IPv4 são descartados; entre consoles,
  o ping funciona. Fora de `dual-stack` e `ipv6`, o IPv6 também é descartado.
* No IPv6 (`dual-stack` e `ipv6`), o prefixo é de laboratório (`fd42:7062::/32`), sem DHCPv6 nem delegação de prefixo
  da operadora. A saída IPv6 externa depende de o PC ter IPv6. No cenário `ipv6`, o console ainda recebe um IPv4 por
  DHCP para a administração; os jogos o veem, mas o VR descarta o tráfego deles por IPv4. Numa rede só IPv6 de
  verdade, não haveria IPv4 nenhum, e uma conexão IPv4 falharia na hora em vez de esgotar o prazo. O bloqueio de
  HTTPS por domínio não confere o nome no IPv6 e derruba todo HTTPS por IPv6.
* O kernel do convidado é o genérico da VM, então o comportamento fino de sockets (buffers, temporizações, opções)
  pode diferir do kernel do aparelho.
* O isolamento é para convidados de confiança: a saída bloqueia os endereços locais do PC, mas não substitui um
  firewall, e não cobre todas as VPNs com prefixos públicos.

**Recuperação.** Uma falha na leitura das rotas do PC fecha a saída; consulte `portbench setup --estado` e
`portbench rede estado <rede>`. Os sintomas e as saídas estão em [redes.md](redes.md#quando-algo-falha). Para voltar
ao NAT individual, desligue os consoles e retire o vínculo (`portbench rede desconectar <rede> <vm>` ou nos detalhes da
VM). Os CFWs já validados estão na [matriz](matriz-redes.md).
