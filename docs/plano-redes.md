# Plano de execução das redes virtuais do portbench

O usuário poderá colocar consoles em uma mesma LAN virtual, testar descoberta de partidas e cortar a internet sem perder o controle das VMs. Cada rede terá um roteador virtual (VR), um cenário e uma lista persistente de VMs. A saída para a internet usará a conexão do host. O laboratório deve funcionar sem configurar o roteador físico.

Este documento descreve trabalho planejado. Os comandos são propostas. Cada caixa representa uma tarefa que pode virar uma issue. Os identificadores permanecem estáveis entre entregas.

## Entregas e dependências

| Entrega | Épicos | Demonstração para encerrar a entrega |
|---|---|---|
| M0 • Viabilidade | E01 | Dois convidados trocam dados e continuam gerenciáveis durante uma queda simulada |
| M1 • MVP | E02 a E07 | Criar a rede pela CLI, conectar duas VMs pela GUI e testar a partida pelo agente |
| M2 • Condições de rede | E08 e E09 | Repetir a partida com isolamento, atraso, perda e troca de ponto de acesso |
| M3 • Redes distintas | E10 e E11 | Comparar duas casas com NAT, CGNAT e diferentes modos de IP |

E02 pode começar com dados simulados durante E01. E03 depende da decisão técnica de E01. E05 e E06 podem preparar seus testes assim que E02 definir os contratos. E08 e E09 podem avançar em paralelo após M1. E11 pode começar pelo dual stack de uma casa antes de E10 terminar.

## E01 — Provar a arquitetura e preservar o gerenciamento

**Prioridade P0.** Ponto de partida para a implementação.

**M0 validado.** [Resultados e decisão técnica](rede-qemu.md). Um QEMU com SLIRP por rede e um comutador em Python por sockets Unix. dArkOS e ROCKNIX mantiveram o gerenciamento durante a queda geral e a pausa individual. A comparação das alternativas foi arquitetural.

- [x] T01.1 Mapear em `portbench` a criação de `NET`, `-netdev`, `virtio-net-pci`, `--no-ssh`, `SSH_HOST_PORT` e a detecção literal de `hostfwd` no reinício. Levantar como cada perfil configura interfaces, DNS e rotas no boot.
- [x] T01.2 Comparar uma LAN em espaço de usuário com bridge em namespace Linux. Medir dependências, permissões, isolamento, descoberta UDP, saída pelo host e suporte futuro a IPv6 e controle de tráfego. Avaliar passt/pasta como opção de saída.
- [x] T01.3 Prototipar o acesso administrativo por encaminhamento local independente da saída do VR. Comparar com uma segunda interface restrita ao SSH se necessário. Preservar a porta de cada VM em 127.0.0.1 e impedir uma rota alternativa para jogos.
- [x] T01.4 Executar a prova com duas VMs de teste de perfis diferentes. Registrar endereços, rotas, descoberta, acesso externo, comportamento sem internet, uso de recursos e limpeza. Documentar a escolha e as alternativas descartadas.

**Aceite.** Com a internet cortada, as VMs trocam UDP na LAN, o agente consulta logs por SSH e uma conexão externa nova falha. Com a conexão de dados de uma VM suspensa, o gerenciamento continua disponível. Se isso falhar, revisar a arquitetura antes de E03.

## E02 — Modelo de dados e contratos

**P0.** Depende do levantamento T01.1.

[Cadastro e contratos implementados](cadastro-redes.md) em `lib/redes.py`. Os testes de `tests/test_redes.py` usam inventários temporários. A integração com o ciclo de vida das VMs fica em E04.

- [x] T02.1 Definir configuração versionada por usuário, fora do repositório. Separar dados persistentes (ID, nome, cenário, sub-rede, DHCP, vínculos e MACs) do estado de execução (processos, concessões e falhas).
- [x] T02.2 Resolver VMs por biblioteca e nome, inclusive homônimas. Definir como reencontrar vínculos após mover uma VM ou retirar e reconectar um disco externo. Distinguir vínculo indisponível de VM apagada.
- [x] T02.3 Implementar validação de endereços, conflitos de portas e sub-redes, MACs duplicados e nomes inválidos. Proteger alterações concorrentes com trava e substituição atômica. Testar configuração inválida sem perder a última válida.
- [x] T02.4 Definir estados da rede, transições e erros comuns à CLI, ao agente e à GUI. Distinguir internet permitida pelo cenário, conectividade observada e resultado ainda desconhecido.
- [x] T02.5 Criar os cenários `domestica` e `lan-offline`. Manter o NAT individual como padrão para VMs sem vínculo. No MVP, permitir uma rede de testes por VM e trocar o vínculo com a VM desligada.

**Aceite.** Testes sem root e sem VM cobrem persistência, concorrência, duas VMs homônimas, biblioteca ausente e leitura de configurações antigas. Nenhuma migração é necessária para continuar usando o NAT individual.

## E03 — Roteador virtual e saída pelo host

**P0.** Depende de E01 e E02.

[Backend e testes do E03](roteador-virtual.md). Critérios de aceite observados em duas redes simultâneas e no ensaio com dArkOS e ROCKNIX. Em T03.3, a troca de rotas foi simulada e as duas interfaces físicas foram verificadas separadamente. Resta observar uma troca real da rota padrão com o VR ligado. A integração automática ao boot normal pertence ao E04.

- [x] T03.1 Implementar o backend escolhido com operações de iniciar, consultar, suspender a saída, restaurar e encerrar. Iniciar a rede com a primeira VM e liberar recursos após a última sair, mantendo sua configuração.
- [x] T03.2 Entregar LAN compartilhada com DHCPv4, gateway, DNS e NAT de saída. Atribuir MAC estável por vínculo e oferecer reservas de IP. Conter DHCP, broadcast e multicast dentro de cada LAN.
- [ ] T03.3 Isolar redes entre si, da LAN física, de redes privadas do host e de serviços locais por padrão. Permitir os serviços explícitos do VR. Testar a troca de conexão do host entre cabo e Wi-Fi.
- [x] T03.4 Implementar corte e retorno da internet em tempo de execução, incluindo sessões existentes, DNS externo e qualquer família IP disponível. Preservar descoberta e tráfego local.
- [x] T03.5 Tratar inicialização simultânea, falha parcial e processos encerrados inesperadamente. Identificar recursos por rede e usuário. Limpar apenas recursos próprios, sem alterar regras globais do host.

**Aceite.** Duas redes simultâneas recebem concessões independentes. Cortar a saída de uma preserva a outra e a conexão do host. Após uma falha simulada, a próxima inicialização recupera a rede sem duplicar serviços.

## E04 — Ciclo de vida das VMs e acesso administrativo

**P0.** Depende de E03.

[Boot integrado e validação do E04](roteador-virtual.md#boot-e-administração-e04). Duas cópias temporárias usaram o cadastro pelo caminho normal. O fechamento da janela foi exercitado em GTK isolado com um processo de teste.

- [x] T04.1 Integrar a montagem dos argumentos do QEMU ao caminho de inicialização em `portbench`. Preservar o comportamento atual sem vínculo. Se uma rede vinculada falhar, informar o erro e impedir saída acidental pelo NAT individual.
- [x] T04.2 Integrar o canal administrativo validado em E01. Substituir a dependência do texto literal de `hostfwd` por uma consulta ao estado da VM. Respeitar `--no-ssh`.
- [x] T04.3 Conferir SSH, logs, abertura e fechamento de ports e desligamento pelo CFW com a saída bloqueada. Validar o comportamento do reinício em ambiente de teste autorizado.
- [x] T04.4 Tratar falhas de boot, saída do QEMU e fechamento da GUI. Garantir que desligar uma VM preserve a rede das demais. Verificar que a volta ao NAT individual restaura o fluxo antigo.

**Aceite.** Um port sem internet permanece observável pelo agente. A GUI pode fechar sem derrubar a rede de VMs ativas. A porta administrativa permanece restrita ao loopback.

## E05 — CLI e agente

**P0.** Depende de E02 e E04 para integração.

[Comandos de redes e contrato JSON](redes.md) implementados em `lib/rede_cli.py`. Testes de contrato em `tests/test_rede_cli.py` e ensaio com dois convidados em `tests/ensaio_cli.py`.

- [x] T05.1 Implementar `portbench rede` com `cenarios`, `listar`, `criar`, `estado`, `conectar`, `desconectar`, `internet` e `remover`. Recusar remoção com vínculos ou VMs ativas. Separar remoção de rede de qualquer operação sobre discos.
- [x] T05.2 Expor em `lib/agente.py` as consultas e operações reversíveis, sem prompts ou remoção destrutiva. Manter um objeto JSON por chamada, `ok`, `erro` em falhas e códigos 0, 1 e 2.
- [x] T05.3 Incluir no estado o ID da rede, cenário, gateway, VMs vinculadas, clientes ativos, IPs observados, estado da saída e acesso administrativo. Preservar os campos atuais de `agente estado`.
- [x] T05.4 Criar testes de contrato para chamadas repetidas, nomes ambíguos, rede inexistente, VM ligada, ausência de dependência e prazos de espera. Atualizar `help` e o guia do agente.

**Aceite.** CLI e agente apresentam os mesmos vínculos e estados. Um script consegue criar uma rede, associar duas VMs desligadas, ligá-las, cortar e restaurar a saída, sem interpretar texto humano.

## E06 — Gerenciador de redes GTK4

**P0.** Depende de E05 para integração.

- [x] T06.1 Adicionar a seção Redes em `gui/portbench_gui.py` com lista, criação, escolha de cenário e detalhes. Reutilizar os contratos da CLI sem duplicar a lógica de rede.
- [x] T06.2 Adicionar a seleção de rede na criação e nos detalhes da VM. Mostrar NAT individual como padrão e explicar quando uma mudança exige desligamento.
- [x] T06.3 Exibir a topologia host → VR → consoles e uma lista acessível com nome, perfil, IP e estado. Mostrar separadamente clientes ativos e vínculos offline.
- [x] T06.4 Permitir cortar e restaurar a internet indicando quais VMs serão afetadas. Atualizar o estado após ações externas sem bloquear a janela. Testar com outro `application_id`.

**Aceite.** Uma rede criada no terminal aparece na GUI. Uma alteração da GUI aparece no agente. O usuário consegue distinguir uma queda simulada de uma falha do backend.

## E07 — Validação e distribuição do MVP

**P0.** Depende de E03 a E06. Preparar os testes durante cada épico.

- [ ] T07.1 Criar testes locais com backend simulado e um teste de integração opcional com duas VMs descartáveis. Registrar versão, cenário, resultados e logs sem dados da rede doméstica real.
- [ ] T07.2 Criar uma demonstração de descoberta UDP e troca TCP entre dois consoles, com confirmação visível. Repetir com internet desligada e após reconexão.
- [ ] T07.3 Executar a matriz abaixo nos seis perfis. Registrar falhas por CFW e passos para reprodução. Conferir que o modo legado funciona sem instalar componentes opcionais.
- [ ] T07.4 Integrar diagnóstico de dependências ao setup por terminal e a `gui/setup_gui.py`. Revisar instalação por usuário, RPM e DEB. Se houver operação privilegiada, limitar seu escopo e documentar autorização e limpeza.
- [ ] T07.5 Documentar em README, guia do agente e `docs/fidelidade.md` os cenários, limites, recuperação de falhas e retorno ao NAT individual.

| Teste de M1 | Cobertura | Resultado esperado |
|---|---|---|
| Boot, DHCP, DNS, saída e SSH | Cada um dos seis CFWs | NAT individual e LAN compartilhada funcionam |
| Descoberta e sessão | muOS + dArkOS, ROCKNIX + KNULLI, Arch R + AmberELEC | Cada console atua como cliente e servidor |
| Queda e retorno | Cada dupla | LAN e agente disponíveis, saída externa acompanha o estado |
| Isolamento | Duas redes e host | Sem descoberta cruzada nem acesso involuntário à rede física |
| Falhas e limpeza | Backend de teste e QEMU | Sem processos órfãos, vínculos perdidos ou alteração da rede física |

**Aceite.** Publicar o resultado da matriz no repositório e resolver regressões do modo legado antes de liberar o MVP. Identificar explicitamente combinações ainda sem validação.

## E08 — Cenários personalizados e condições adversas

**P1.** Depende de M1.

- [ ] T08.1 Permitir clonar um cenário e editar faixa DHCP, reservas, DNS, isolamento entre clientes e política de saída. Incluir o perfil de visitantes com internet e sem comunicação entre consoles.
- [ ] T08.2 Aplicar latência, variação de atraso, perda e limite de banda por direção. Definir unidades e separar o efeito no cliente do efeito na saída do VR.
- [ ] T08.3 Programar interrupções com duração definida e restauração automática. Expor eventos, métricas e opção de voltar aos valores do cenário.
- [ ] T08.4 Expor os controles na CLI, no agente e na GUI. Medir resultados contra uma linha de base e documentar tolerâncias da emulação.

**Aceite.** Uma VM sofre perda e atraso enquanto outra permanece na linha de base. A restauração remove os efeitos e preserva o acesso administrativo.

## E09 — EasyMesh lógico

**P1.** Depende de M1. Usar E08 para degradar o enlace durante a troca.

- [ ] T09.1 Modelar controlador e pontos de acesso lógicos em uma LAN com um único DHCP. Representar a associação de cada VM na topologia.
- [ ] T09.2 Permitir mover uma VM entre pontos durante uma sessão, com interrupção configurável, preservando MAC e concessão. Simular indisponibilidade de um ponto.
- [ ] T09.3 Registrar o instante da troca, pacotes perdidos e tempo de recuperação da aplicação. Expor a operação nas três interfaces e documentar os limites de fidelidade.

**Aceite.** O console mantém o IP ao trocar de ponto. O relatório distingue a duração da interrupção da recuperação do jogo. A simulação cobre efeitos de conectividade sobre virtio-net. Rádio, sinal e protocolos reais de roaming ficam fora do escopo.

## E10 — Múltiplas casas e CGNAT

**P2.** Depende de E08.

- [ ] T10.1 Criar uma rede de trânsito isolada entre roteadores e um servidor de teste acessível pelas duas casas. Separar a internet simulada da saída opcional pelo host.
- [ ] T10.2 Implementar uma camada de NAT da operadora com endereço de saída compartilhado por duas casas e mapeamentos independentes. Usar faixas de laboratório sem copiar endereços reais.
- [ ] T10.3 Permitir regras de encaminhamento e firewall dentro da topologia simulada. Mostrar as traduções observadas sem publicar portas nas interfaces físicas.
- [ ] T10.4 Disponibilizar nas três interfaces os cenários de casas distintas e CGNAT. Automatizar os testes de sessão e descoberta entre redes.

**Aceite.** As casas acessam o servidor com o mesmo IPv4 simulado sob CGNAT. Broadcast permanece local. Uma regra somente no VR doméstico não atravessa o NAT da operadora. O teste funciona com o host offline.

## E11 — Dual stack e IPv6 exclusivo

**P2.** Depende de M1. Integrar com E10 para testes entre casas.

- [ ] T11.1 Implementar prefixos IPv6 de laboratório por LAN, anúncios de roteador, DNS e regras de isolamento equivalentes às de IPv4. Identificar limitações de cada CFW.
- [ ] T11.2 Criar cenários dual stack e IPv6 exclusivo com servidor local de teste. Tratar saída IPv6 externa como capacidade detectada no host e no backend.
- [ ] T11.3 Exibir endereços e conectividade por família nas três interfaces. Simular perda de uma família e medir a reação da aplicação.
- [ ] T11.4 Repetir isolamento, corte total, reconexão e descoberta com IPv6. Verificar que o gerenciamento continua independente da família usada pelo jogo.

**Aceite.** Em IPv6 exclusivo, o jogo acessa o servidor IPv6 e não dispõe de saída IPv4. Em dual stack, o corte total impede tráfego externo pelas duas famílias. O laboratório local funciona mesmo sem IPv6 no provedor.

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
