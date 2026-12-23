# Redes virtuais na interface, CLI e agente

Uma VM sem vínculo usa NAT individual. Para testar descoberta de partidas, coloque dois consoles na mesma LAN. O roteador usa a conexão do PC para sair para a internet. Os comandos não mudam o roteador físico, as rotas do PC ou o firewall do host.

## Usar a interface

1. Abra **Redes → Nova rede** na barra lateral. Escolha `domestica` para iniciar com saída pelo host, `lan-offline` para iniciar sem internet ou `visitantes` para isolar os consoles com saída pelo host. A CLI escolhe a sub-rede automaticamente.
2. Selecione a rede em **Nova VM** ou nos detalhes da VM desligada. Para trocar de rede ou voltar a **NAT individual**, desligue os consoles das redes envolvidas. Se o vínculo falhar depois da criação da VM, repita só a seleção nos detalhes.
3. Em **Redes**, abra a rede para ver o roteador virtual, clientes ativos e vínculos offline. Uma reserva de IPv4 pode aparecer antes de o console obter o endereço por DHCP.
4. Com o roteador ativo, use **Cortar internet** ou **Restaurar internet**. Confira os consoles na confirmação. A mudança vale para toda a LAN até o último console sair. Saída permitida indica a política configurada, sem garantir acesso externo.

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
