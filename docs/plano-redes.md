# Plano de execução das redes virtuais do portbench

O usuário poderá colocar consoles em uma mesma LAN virtual, testar descoberta de partidas e cortar a internet sem perder o controle das VMs. Cada rede terá um roteador virtual (VR), um cenário e uma lista persistente de VMs. A saída para a internet usará a conexão do host. O laboratório deve funcionar sem configurar o roteador físico.

Este documento descreve trabalho planejado. Os comandos são propostas. Cada caixa representa uma tarefa que pode virar uma issue. Os identificadores permanecem estáveis entre entregas.

## Entregas e dependências

| Entrega                    | Épicos        | Demonstração para encerrar a entrega                                                       |
| -------------------------- | -------------- | -------------------------------------------------------------------------------------------- |
| M0 • Viabilidade          | E01            | Dois convidados trocam dados e continuam gerenciáveis durante uma queda simulada            |
| M1 • MVP                  | E02 a E07      | Criar a rede pela CLI, conectar duas VMs pela GUI e testar a partida e o LPD pelo agente     |
| M4 • Condições de rede  | E08 e E09      | Repetir a partida com bloqueios seletivos, atraso, perda e troca de ponto de acesso          |
| M2 • Mapeamento de portas | E12            | Um cliente pede um mapeamento por UPnP ou NAT-PMP e um aparelho falso responde à busca SSDP |
| M3 • Redes distintas      | E10, E13 e E11 | Hole punching e nó público sob CGNAT, com catálogo e tracker no laboratório offline      |

E02 pode começar com dados simulados durante E01. E03 depende da decisão técnica de E01. E05 e E06 podem preparar seus testes assim que E02 definir os contratos. A tabela segue a [ordem de execução](#ordem-de-execução) e preserva os identificadores das entregas.

A matriz de T07.3 passou nos seis perfis em 24/12. O desenvolvimento de E08 pode avançar com a dupla muOS e dArkOS já validada em M1. E09 usa as interrupções e métricas de E08 para simular a troca de ponto de acesso. E12 depende do canal de monitor do VR e de T03.6. E10 e E13 podem avançar juntos. E11 pode começar pelo dual stack de uma casa antes de E10 terminar.

## E01 — Provar a arquitetura e preservar o gerenciamento

**Prioridade P0.** Ponto de partida para a implementação.

**M0 validado.** [Resultados e decisão técnica](rede-qemu.md). Um QEMU com SLIRP por rede e um comutador em Python por sockets Unix. dArkOS e ROCKNIX mantiveram o gerenciamento durante a queda geral e a pausa individual. A comparação das alternativas foi arquitetural.

- [X] T01.1 Mapear em `portbench` a criação de `NET`, `-netdev`, `virtio-net-pci`, `--no-ssh`, `SSH_HOST_PORT` e a detecção literal de `hostfwd` no reinício. Levantar como cada perfil configura interfaces, DNS e rotas no boot.
- [X] T01.2 Comparar uma LAN em espaço de usuário com bridge em namespace Linux. Medir dependências, permissões, isolamento, descoberta UDP, saída pelo host e suporte futuro a IPv6 e controle de tráfego. Avaliar passt/pasta como opção de saída.
- [X] T01.3 Prototipar o acesso administrativo por encaminhamento local independente da saída do VR. Comparar com uma segunda interface restrita ao SSH se necessário. Preservar a porta de cada VM em 127.0.0.1 e impedir uma rota alternativa para jogos.
- [X] T01.4 Executar a prova com duas VMs de teste de perfis diferentes. Registrar endereços, rotas, descoberta, acesso externo, comportamento sem internet, uso de recursos e limpeza. Documentar a escolha e as alternativas descartadas.

**Aceite.** Com a internet cortada, as VMs trocam UDP na LAN, o agente consulta logs por SSH e uma conexão externa nova falha. Com a conexão de dados de uma VM suspensa, o gerenciamento continua disponível. Se isso falhar, revisar a arquitetura antes de E03.

## E02 — Modelo de dados e contratos

**P0.** Depende do levantamento T01.1.

[Cadastro e contratos implementados](cadastro-redes.md) em `lib/redes.py`. Os testes de `tests/test_redes.py` usam inventários temporários. A integração com o ciclo de vida das VMs fica em E04.

- [X] T02.1 Definir configuração versionada por usuário, fora do repositório. Separar dados persistentes (ID, nome, cenário, sub-rede, DHCP, vínculos e MACs) do estado de execução (processos, concessões e falhas).
- [X] T02.2 Resolver VMs por biblioteca e nome, inclusive homônimas. Definir como reencontrar vínculos após mover uma VM ou retirar e reconectar um disco externo. Distinguir vínculo indisponível de VM apagada.
- [X] T02.3 Implementar validação de endereços, conflitos de portas e sub-redes, MACs duplicados e nomes inválidos. Proteger alterações concorrentes com trava e substituição atômica. Testar configuração inválida sem perder a última válida.
- [X] T02.4 Definir estados da rede, transições e erros comuns à CLI, ao agente e à GUI. Distinguir internet permitida pelo cenário, conectividade observada e resultado ainda desconhecido.
- [X] T02.5 Criar os cenários `domestica` e `lan-offline`. Manter o NAT individual como padrão para VMs sem vínculo. No MVP, permitir uma rede de testes por VM e trocar o vínculo com a VM desligada.

**Aceite.** Testes sem root e sem VM cobrem persistência, concorrência, duas VMs homônimas, biblioteca ausente e leitura de configurações antigas. Nenhuma migração é necessária para continuar usando o NAT individual.

## E03 — Roteador virtual e saída pelo host

**P0.** Depende de E01 e E02.

[Backend e testes do E03](roteador-virtual.md). Critérios de aceite observados em duas redes simultâneas e no ensaio com dArkOS e ROCKNIX. Em T03.3, a troca real da conexão do PC (cabo → Wi-Fi → cabo e Wi-Fi → só cabo → cabo e Wi-Fi) foi feita com o VR ligado em 24/12, sem perda de conexões novas e sem quebra do isolamento ([matriz](matriz-redes.md#troca-da-conexão-do-pc-t033)). A integração automática ao boot normal pertence ao E04.

- [X] T03.1 Implementar o backend escolhido com operações de iniciar, consultar, suspender a saída, restaurar e encerrar. Iniciar a rede com a primeira VM e liberar recursos após a última sair, mantendo sua configuração.
- [X] T03.2 Entregar LAN compartilhada com DHCPv4, gateway, DNS e NAT de saída. Atribuir MAC estável por vínculo e oferecer reservas de IP. Conter DHCP, broadcast e multicast dentro de cada LAN.
- [x] T03.3 Isolar redes entre si, da LAN física, de redes privadas do host e de serviços locais por padrão. Permitir os serviços explícitos do VR. Testar a troca de conexão do host entre cabo e Wi-Fi.
- [X] T03.4 Implementar corte e retorno da internet em tempo de execução, incluindo sessões existentes, DNS externo e qualquer família IP disponível. Preservar descoberta e tráfego local.
- [X] T03.5 Tratar inicialização simultânea, falha parcial e processos encerrados inesperadamente. Identificar recursos por rede e usuário. Limpar apenas recursos próprios, sem alterar regras globais do host.
- [X] T03.6 Comprovar a entrega de multicast entre VMs da mesma LAN e a contenção na rede de origem. [Ensaio de 23/12 com muOS e dArkOS](matriz-redes.md#multicast-e-descoberta-local-t036) com LPD do KMP (`239.192.152.143:6771`), busca SSDP (`239.255.255.250:1900`), dois roteadores QEMU e verificação da saída para o host.

**Aceite.** Duas redes simultâneas recebem concessões independentes. Cortar a saída de uma preserva a outra e a conexão do host. Após uma falha simulada, a próxima inicialização recupera a rede sem duplicar serviços. Dois clientes KMP na mesma LAN se encontram pelo LPD com a internet cortada, e um anúncio LPD de uma rede não aparece na outra.

## E04 — Ciclo de vida das VMs e acesso administrativo

**P0.** Depende de E03.

[Boot integrado e validação do E04](roteador-virtual.md#boot-e-administração-e04). Duas cópias temporárias usaram o cadastro pelo caminho normal. O fechamento da janela foi exercitado em GTK isolado com um processo de teste.

- [X] T04.1 Integrar a montagem dos argumentos do QEMU ao caminho de inicialização em `portbench`. Preservar o comportamento atual sem vínculo. Se uma rede vinculada falhar, informar o erro e impedir saída acidental pelo NAT individual.
- [X] T04.2 Integrar o canal administrativo validado em E01. Substituir a dependência do texto literal de `hostfwd` por uma consulta ao estado da VM. Respeitar `--no-ssh`.
- [X] T04.3 Conferir SSH, logs, abertura e fechamento de ports e desligamento pelo CFW com a saída bloqueada. Validar o comportamento do reinício em ambiente de teste autorizado.
- [X] T04.4 Tratar falhas de boot, saída do QEMU e fechamento da GUI. Garantir que desligar uma VM preserve a rede das demais. Verificar que a volta ao NAT individual restaura o fluxo antigo.

**Aceite.** Um port sem internet permanece observável pelo agente. A GUI pode fechar sem derrubar a rede de VMs ativas. A porta administrativa permanece restrita ao loopback.

## E05 — CLI e agente

**P0.** Depende de E02 e E04 para integração.

[Comandos de redes e contrato JSON](redes.md) implementados em `lib/rede_cli.py`. Testes de contrato em `tests/test_rede_cli.py` e ensaio com dois convidados em `tests/ensaio_cli.py`.

- [X] T05.1 Implementar `portbench rede` com `cenarios`, `listar`, `criar`, `estado`, `conectar`, `desconectar`, `internet` e `remover`. Recusar remoção com vínculos ou VMs ativas. Separar remoção de rede de qualquer operação sobre discos.
- [X] T05.2 Expor em `lib/agente.py` as consultas e operações reversíveis, sem prompts ou remoção destrutiva. Manter um objeto JSON por chamada, `ok`, `erro` em falhas e códigos 0, 1 e 2.
- [X] T05.3 Incluir no estado o ID da rede, cenário, gateway, VMs vinculadas, clientes ativos, IPs observados, estado da saída e acesso administrativo. Preservar os campos atuais de `agente estado`.
- [X] T05.4 Criar testes de contrato para chamadas repetidas, nomes ambíguos, rede inexistente, VM ligada, ausência de dependência e prazos de espera. Atualizar `help` e o guia do agente.

**Aceite.** CLI e agente apresentam os mesmos vínculos e estados. Um script consegue criar uma rede, associar duas VMs desligadas, ligá-las, cortar e restaurar a saída, sem interpretar texto humano.

## E06 — Gerenciador de redes GTK4

**P0.** Depende de E05 para integração.

- [X] T06.1 Adicionar a seção Redes em `gui/portbench_gui.py` com lista, criação, escolha de cenário e detalhes. Reutilizar os contratos da CLI sem duplicar a lógica de rede.
- [X] T06.2 Adicionar a seleção de rede na criação e nos detalhes da VM. Mostrar NAT individual como padrão e explicar quando uma mudança exige desligamento.
- [X] T06.3 Exibir a topologia host → VR → consoles e uma lista acessível com nome, perfil, IP e estado. Mostrar separadamente clientes ativos e vínculos offline.
- [X] T06.4 Permitir cortar e restaurar a internet indicando quais VMs serão afetadas. Atualizar o estado após ações externas sem bloquear a janela. Testar com outro `application_id`.

**Aceite.** Uma rede criada no terminal aparece na GUI. Uma alteração da GUI aparece no agente. O usuário consegue distinguir uma queda simulada de uma falha do backend.

## E07 — Validação e distribuição do MVP

**P0.** Depende de E03 a E06. Preparar os testes durante cada épico.

Andamento em 22/12 ([matriz](matriz-redes.md)): muOS + dArkOS passaram em tudo. ROCKNIX + KNULLI também passaram em 23/12, depois que o VR passou a responder o DNS da LAN no corte (o Dropbear do KNULLI travava na consulta reversa). Arch R + AmberELEC passaram em 24/12, depois que o ensaio passou a enviar o binário da demonstração sem base64 (ausente na AmberELEC). O DEB foi gerado num container Debian trixie e o diagnóstico de rede respondeu com o QEMU 10.0 de lá.

- [X] T07.1 Criar testes locais com backend simulado e um teste de integração opcional com duas VMs descartáveis. Registrar versão, cenário, resultados e logs sem dados da rede doméstica real.
- [X] T07.2 Criar uma demonstração de descoberta UDP e troca TCP entre dois consoles, com confirmação visível. Repetir com internet desligada e após reconexão.
- [x] T07.3 Executar a matriz abaixo nos seis perfis. Registrar falhas por CFW e passos para reprodução. Conferir que o modo legado funciona sem instalar componentes opcionais.
- [X] T07.4 Integrar diagnóstico de dependências ao setup por terminal e a `gui/setup_gui.py`. Revisar instalação por usuário, RPM e DEB. Se houver operação privilegiada, limitar seu escopo e documentar autorização e limpeza.
- [X] T07.5 Documentar em README, guia do agente e `docs/fidelidade.md` os cenários, limites, recuperação de falhas e retorno ao NAT individual.
- [X] T07.6 Medir quantas VMs rodam juntas com carga real do KMP: duas a quatro VMs com o `kmp-torrentd` e downloads de centenas de MB. Registrar RAM do host, espaço nos discos qcow2 (crescem com o download), E/S e tempo, separando biblioteca no PC e no pendrive. Ver [resultados e limites recomendados para E10 e E13](carga-kmp.md).

| Teste de M1                   | Cobertura                                           | Resultado esperado                                                                                                            |
| ----------------------------- | --------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| Boot, DHCP, DNS, saída e SSH | Cada um dos seis CFWs                               | NAT individual e LAN compartilhada funcionam                                                                                  |
| Descoberta e sessão          | muOS + dArkOS, ROCKNIX + KNULLI, Arch R + AmberELEC | Cada console atua como cliente e servidor                                                                                     |
| Queda e retorno               | Cada dupla                                          | LAN e agente disponíveis, saída externa acompanha o estado                                                                  |
| LPD do KMP                    | Uma dupla com o `kmp-torrentd`                    | Confirmado com muOS e dArkOS. Os clientes se encontraram sem internet e a transferência local terminou após a restauração |
| Carga com várias VMs         | Duas a quatro VMs com o KMP (T07.6)                 | Medições concluídas no PC e no pendrive com dArkOS. Quatro VMs no pendrive exigiram repetição isolada                    |
| Isolamento                    | Duas redes e host                                   | Sem descoberta cruzada nem acesso involuntário à rede física                                                               |
| Falhas e limpeza              | Backend de teste e QEMU                             | Sem processos órfãos, vínculos perdidos ou alteração da rede física                                                     |

**Aceite.** Publicar o resultado da matriz no repositório e resolver regressões do modo legado antes de liberar o MVP. Identificar explicitamente combinações ainda sem validação.

## E08 — Cenários personalizados e condições adversas

**P1.** Depende de M1.

- [X] T08.1 Permitir clonar um cenário e editar faixa DHCP, reservas, DNS, isolamento entre clientes e política de saída. Incluir o perfil de visitantes com internet e sem comunicação entre consoles.
- [X] T08.5 Bloqueios seletivos na política de saída, aplicados pelo comutador (que já vê cada pacote e aplica o corte geral): só o DNS (UDP e TCP 53, inclusive o DNS virtual); só o HTTPS para um domínio, como o do GitHub (pelo SNI do TLS no início da conexão, conferido contra os IPs resolvidos); só o UDP (trackers UDP, DHT e uTP caem, o TCP segue); só as conexões de entrada (sem mapeamentos de E12 e sem portas abertas, com o SSH administrativo preservado). Para o KMP, cada um mostra uma mensagem diferente e força outro caminho de descoberta: registrar, por bloqueio, o que o cliente mostra e por onde ele se recupera.
- [X] T08.2 Aplicar latência, variação de atraso, perda e limite de banda por direção. Definir unidades e separar o efeito no cliente do efeito na saída do VR.
- [X] T08.3 Programar interrupções com duração definida e restauração automática. Expor eventos, métricas e opção de voltar aos valores do cenário.
- [X] T08.4 Expor os controles na CLI, no agente e na GUI. Medir resultados contra uma linha de base e documentar tolerâncias da emulação.

**Aceite.** Uma VM sofre perda e atraso enquanto outra permanece na linha de base. A restauração remove os efeitos e preserva o acesso administrativo. Cada bloqueio seletivo de T08.5 derruba só o que promete (ex.: com "só UDP", o HTTPS ao catálogo continua) e é desfeito sem reiniciar a rede.

## E09 — EasyMesh lógico

Validado com [dArkOS e ROCKNIX](matriz-redes.md#easymesh-lógico-e09) em uma sessão UDP instrumentada.

**P1.** Depois de E08. Usar T08.3 para degradar o enlace durante a troca e medir a interrupção.

- [X] T09.1 Modelar controlador e pontos de acesso lógicos em uma LAN com um único DHCP. Representar a associação de cada VM na topologia.
- [X] T09.2 Permitir mover uma VM entre pontos durante uma sessão, com interrupção configurável, preservando MAC e concessão. Simular indisponibilidade de um ponto.
- [X] T09.3 Registrar o instante da troca, pacotes perdidos e tempo de recuperação da aplicação. Expor a operação nas três interfaces e documentar os limites de fidelidade.

**Aceite.** O console mantém o IP ao trocar de ponto. O relatório distingue a duração da interrupção da recuperação do jogo. A simulação cobre efeitos de conectividade sobre virtio-net. Rádio, sinal e protocolos reais de roaming ficam fora do escopo.

## E10 — Múltiplas casas e CGNAT

[Resultados em duas VMs](matriz-redes.md#casas-e-cgnat-e10). T10.5 já tem a medição do SLIRP e as
tentativas UDP e TCP nos dois cenários com o agente coordenando a troca de endereços. O E13 comprovou transferência direta com UPnP.
A medição específica de abertura simultânea por BEP 55 com o nó KMP continua pendente.

**P2.** Depois de E08 e E09. Reutilizar os controles de E08 para degradar os enlaces entre as casas. Os serviços da rede de trânsito ficam em E13.

Pela [medição T07.6](carga-kmp.md), começar com um console em cada casa. No PC, testar um terceiro cliente quando houver memória disponível. No pendrive, manter dois clientes para a rotina.

- [X] T10.1 Criar uma rede de trânsito isolada entre roteadores e um servidor de teste acessível pelas duas casas. Separar a internet simulada da saída opcional pelo host.
- [X] T10.2 Implementar uma camada de NAT da operadora com endereço de saída compartilhado por duas casas e mapeamentos independentes. Usar faixas de laboratório sem copiar endereços reais.
- [X] T10.3 Permitir regras de encaminhamento e firewall dentro da topologia simulada. Mostrar as traduções observadas sem publicar portas nas interfaces físicas.
- [X] T10.4 Disponibilizar nas três interfaces os cenários de casas distintas e CGNAT. Automatizar os testes de sessão e descoberta entre redes.
- [X] T10.5 Medir o hole punching (UDP e TCP) entre clientes de casas diferentes, com e sem o CGNAT, e com o nó público de E13 ajudando na troca de endereços. Medir antes qual comportamento de NAT o SLIRP oferece (mapeamento e filtragem); para simular um NAT simétrico, como o de muitas operadoras, o comutador provavelmente precisará de uma tradução própria. Registrar, por tipo de NAT, se a conexão direta se forma e em quanto tempo.

**Aceite.** As casas acessam o servidor com o mesmo IPv4 simulado sob CGNAT. Broadcast permanece local. Uma regra somente no VR doméstico não atravessa o NAT da operadora. O teste funciona com o host offline. O relatório de T10.5 diz, para cada tipo de NAT simulado, se o hole punching entre duas casas funcionou.

## E11 — Dual stack e IPv6 exclusivo

[Guia](redes.md#dual-stack-e-ipv6) e [resultados da matriz](matriz-redes.md#dual-stack-e-ipv6-e11). Validado em 23/12
nos seis CFWs (dArkOS + muOS, ROCKNIX + KNULLI, Arch R + ROCKNIX e AmberELEC + ROCKNIX) em `tests/ensaio_ipv6.py`,
com IPv6 externo pelo PC. As limitações por CFW estão na matriz: muOS sem link-local e com o DNS trocado por 1.1.1.1;
Arch R, que ignorava os anúncios, ganhou `accept_ra=2` no perfil; a AmberELEC desliga o IPv6 no ConnMan e precisa de
`connmanctl config <serviço> --ipv6 auto`.

**P2.** Depende de M1. Integrar com E10 para testes entre casas.

- [X] T11.1 Implementar prefixos IPv6 de laboratório por LAN, anúncios de roteador, DNS e regras de isolamento equivalentes às de IPv4. Identificar limitações de cada CFW.
- [X] T11.2 Criar cenários dual stack e IPv6 exclusivo com servidor local de teste. Tratar saída IPv6 externa como capacidade detectada no host e no backend.
- [X] T11.3 Exibir endereços e conectividade por família nas três interfaces. Simular perda de uma família e medir a reação da aplicação.
- [X] T11.4 Repetir isolamento, corte total, reconexão e descoberta com IPv6. Verificar que o gerenciamento continua independente da família usada pelo jogo.

**Aceite.** Em IPv6 exclusivo, o jogo acessa o servidor IPv6 e não dispõe de saída IPv4. Em dual stack, o corte total impede tráfego externo pelas duas famílias. O laboratório local funciona mesmo sem IPv6 no provedor.

## E12 — Mapeamento de portas: UPnP, NAT-PMP e SSDP

[Validado com o port_mapper.py no dArkOS](matriz-redes.md#mapeamento-de-portas-e12) para uma casa.
A publicação na rede de trânsito foi integrada em T10.3. O PCP foi exercitado sem VM.

**P1.** Depende de M1 (e de T03.6, para a busca SSDP chegar aos clientes). É a única forma de testar de ponta a ponta o `port_mapper.py` do KMP, inclusive a correção de segurança recente.

O VR não é um roteador Linux: é um QEMU com SLIRP (NAT em espaço de usuário) e um comutador em Python, sem netfilter, TAP nem sudo. O **miniupnpd não serve aqui**: ele cria os mapeamentos em regras iptables/nftables de um roteador com interfaces reais. O caminho que combina com a arquitetura é um serviço em Python no próprio VR, que traduz cada mapeamento num `hostfwd_add` no monitor privado do SLIRP, como o VR já faz para o SSH de cada VM (E04). Se um dia o backend mudar para bridge em namespace (ver [rede-qemu.md](rede-qemu.md)), o miniupnpd volta a ser uma opção.

- [X] T12.1 Responder como gateway IGD na LAN: anúncio e resposta a `M-SEARCH` por SSDP (`239.255.255.250:1900`), descrição do dispositivo e o serviço `WANIPConnection` por SOAP (`AddPortMapping`, `DeletePortMapping`, `GetExternalIPAddress`, listagem). Implementar também NAT-PMP e PCP (UDP 5351 no gateway). Mapeamentos com prazo, renovação e remoção quando a VM desconecta.
- [X] T12.2 Ligar e desligar o UPnP e o NAT-PMP por cenário e em tempo de execução, nas três interfaces. Com eles desligados, o gateway não responde à busca nem aos pedidos, como um roteador com a opção desativada. Expor no estado os mapeamentos ativos (cliente, protocolo, portas e prazo).
- [X] T12.3 Publicar o lado externo dos mapeamentos só onde o laboratório permite: 127.0.0.1 no cenário de uma casa e a rede de trânsito em E10. Nunca nas interfaces físicas do host (T10.3). Recusar portas reservadas, as portas administrativas e mapeamentos para IPs de outro cliente.
- [X] T12.4 Cenário com um **aparelho falso** na LAN: um processo do VR responde à busca SSDP como outro dispositivo, com respostas configuráveis (um segundo IGD, um `LOCATION` fora da LAN, uma descrição malformada ou grande demais, um serviço inesperado). Serve para conferir que o `port_mapper.py` ignora o que não deve seguir.
- [X] T12.5 Testes sem VM para o protocolo (SSDP, SOAP, NAT-PMP e PCP contra o serviço) e uma integração com uma VM rodando o KMP: o mapeamento é criado, uma conexão de fora chega ao cliente, a remoção fecha a porta e o aparelho falso é ignorado.

**Aceite.** Com o UPnP ligado, o KMP obtém um mapeamento e recebe uma conexão de entrada pelo lado externo do laboratório. Com ele desligado, o KMP cai no caminho sem mapeamento e informa isso. O aparelho falso não induz o cliente a seguir endereços fora da LAN nem a aceitar uma descrição inválida. Nenhuma porta é aberta nas interfaces físicas do host.

## E13 — Serviços do laboratório offline: catálogo, tracker e nó público

[Guia de operação](laboratorio-kmp.md) e [resultados da matriz](matriz-redes.md#laboratório-kmp-e13).
O modo explícito é um launcher separado na cópia temporária. Os ensaios nas VMs usaram o sincronizador
do Client e o daemon ARM64. A faixa da loja foi testada em Lua com as funções gráficas simuladas.

**P2.** Depende de E10 (rede de trânsito e host offline). Pede uma mudança do lado do KMP.

Reservar capacidade para o catálogo, o tracker e o nó público. Partir de dois consoles e medir novamente com esses serviços ativos antes de ampliar. A [medição T07.6](carga-kmp.md) inclui apenas clientes KMP em uma LAN.

Sem internet, o Client não alcança o catálogo no GitHub. Para testar descoberta e download inteiros dentro do laboratório, a rede de trânsito precisa oferecer os serviços que hoje vêm de fora.

- [X] T13.1 Servidor na rede de trânsito com um espelho do catálogo, um tracker BitTorrent e o `kmp_seed_node.py`, alcançável pelas casas de E10 e iniciado e encerrado com a topologia.
- [X] T13.2 Catálogo assinado com uma **chave de teste**, gerada para o laboratório e nunca publicada como oficial. Do lado do KMP, isso pede um modo de teste que aceite outra chave raiz, ligado só de propósito (opção explícita e visível na interface do Client), para não enfraquecer a verificação do catálogo oficial.
- [X] T13.3 Repetir, com o host offline, o download de um port pequeno pelo nó público e por pares de casas diferentes, com e sem CGNAT (E10) e com o UPnP de E12 ligado e desligado.
- [X] T13.4 Documentar como montar e limpar o servidor, onde ficam a chave de teste e o catálogo de teste, e o que não reflete o mundo real (um tracker só, poucos pares, latência da emulação).

**Aceite.** Com o host offline, um Client no modo de teste sincroniza o catálogo do laboratório e baixa um port pelo nó público e por pares. Sem o modo de teste, o mesmo Client recusa o catálogo de teste.

## Ordem de execução

1. **E08 — Cenários personalizados e condições adversas.** Começar por T08.1. Clonar uma rede doméstica e configurar uma rede de visitantes. Verificar que os consoles continuam com saída e SSH, mas ficam isolados entre si. Depois validar atraso, perda, limites de banda, interrupções e bloqueios seletivos.
2. **E09 — EasyMesh lógico.** Com dois pontos na mesma LAN, mover uma VM durante uma sessão. Conferir a preservação do IP e medir separadamente a interrupção do enlace e a recuperação da aplicação.
3. **E12 — Mapeamento de portas.** Testar UPnP, NAT-PMP e as respostas SSDP simuladas com o KMP.
4. **E10, E13 e E11 — Redes distintas e IPv6.** Testar múltiplas casas, CGNAT e os serviços do laboratório offline. Dimensionar a bancada com os [resultados de T07.6](carga-kmp.md).

## Roteiro de aceite do MVP

Exemplo planejado para duas VMs de teste desligadas, previamente preparadas com a demonstração de T07.2.

```bash
./portbench rede criar casa --cenario domestica
./portbench rede conectar casa muos
./portbench rede conectar casa darkos
./portbench agente ligar muos
./portbench agente ligar darkos
./portbench agente rede estado casa
```

Aguardar os dois clientes ativos, iniciar a demonstração e confirmar que a partida foi descoberta. Executar então os passos abaixo, verificando a troca de dados local e o acesso externo em cada estado.

```bash
./portbench agente rede internet casa off
./portbench agente rede estado casa
./portbench agente rede internet casa on
./portbench agente rede estado casa
```

Encerrar a demonstração, desligar as VMs pelo agente e verificar a liberação dos recursos. Reabrir a GUI e confirmar que a rede e os vínculos continuam cadastrados.
