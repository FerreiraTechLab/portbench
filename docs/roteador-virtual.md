# Roteador virtual — E03

O [gerente](../lib/roteador.py) recebe uma rede validada pelo [cadastro](cadastro-redes.md). O QEMU auxiliar roda com `-M none`, sem discos. SLIRP fornece NAT IPv4, DNS e os encaminhamentos SSH em 127.0.0.1. O [comutador e o serviço DHCP](../lib/rede_ipv4.py) usam Python e sockets Unix. Não precisam de TAP, sudo ou alterações no roteador da casa.

O boot normal consulta o cadastro. VMs sem vínculo mantêm o NAT individual. Consulte [os comandos da CLI e do agente](redes.md).

## Ciclo de vida

`Gerente(rede).comando(acao, vm=None, valor=None)` recebe o UUID de vínculo no argumento vm. O resultado é um dicionário serializável. Erros do cadastro e do controle usam ErroRede.

| Ação interna | Efeito |
|---|---|
| iniciar | Cria ou reutiliza o VR e reserva por 60 s o socket indicado no campo socket. Usar um netdev stream cliente com a MAC do vínculo |
| cancelar | Libera uma reserva de boot que não chegou a se conectar |
| estado | Consulta processos, clientes conectados, concessões, disponibilidade das rotas e política de saída |
| internet | Aplica um booleano à saída de toda a rede. A comunicação interna permanece disponível |
| pausa | Aplica um booleano à suspensão da LAN e da saída de uma VM. ARP, DHCP e a administração continuam disponíveis |
| encerrar | Recusa se houver clientes conectados. Aguarda a liberação dos recursos |

A última desconexão encerra o VR quando não há boots pendentes. A configuração permanece em redes.json. As alterações de conectividade são temporárias. O estado observado de internet continua nulo até uma sonda efetiva. O backend não consulta serviços externos para adivinhar se a internet funciona.

O diretório privado é `$XDG_RUNTIME_DIR/pbvr-<uid>/<id>`, com alternativa em /tmp. Uma trava serializa pedidos de inicialização. Outra garante um único proprietário da rede até o QEMU liberar os encaminhamentos. O proprietário remove sockets obsoletos ao iniciar e fecha os seus ao encerrar. As travas e o log do último processo ficam disponíveis para diagnóstico. Um VR que falha pode ser iniciado de novo. O processo não reconecta automaticamente convidados que perderam o socket.

## Endereçamento e isolamento

- O DHCP responde diretamente a cada porta. DISCOVER recebe a oferta cadastrada e REQUEST recebe ACK ou NAK para endereço antigo. A concessão de 24 h usa o gateway .2, o DNS configurado (.3 por padrão) e máscara /24. O VR não encaminha esses pedidos ao SLIRP. A reserva independe da ordem de boot.
- Cada vínculo tem um canal. O comutador confere MAC e IP de origem. Broadcast e multicast circulam apenas entre pares da mesma rede. Cada destino possui um limite de fila para impedir que um leitor lento paralise a LAN.
- Com isolamento, o VR suprime o repasse direto de quadros entre portas de clientes. O acesso ao gateway e os fluxos administrativos continuam passando pelo filtro da WAN.
- A saída admite TCP e UDP para IPv4 global, com exceção dos endereços locais e prefixos diretamente conectados do host. O gateway aceita as respostas dos fluxos administrativos iniciados pelo host. O DNS virtual do SLIRP só é alcançado com internet habilitada. No corte, o próprio comutador responde às consultas UDP ao `.3`: NXDOMAIN para o reverso de IPs privados e SERVFAIL para o resto, como um roteador doméstico sem WAN (`resposta_dns_offline`). O corte aplica o filtro nos dois sentidos, inclusive a sessões existentes. Uma conexão TCP pode retomar por retransmissão.
- A tabela IPv4 é consultada com `ip -j -4 route show table all` a cada dois segundos. Sem leitura válida, a saída fica bloqueada. Fragmentação, opções IPv4 e ICMP externo ficam fora desta etapa. O IPv6 dos cenários `dual-stack` e `ipv6` (E11)
fica em `lib/rede_ipv6.py`: anúncio de roteador com RDNSS, vizinhança para os endereços do VR, refletor e DNS
próprios, repasse entre consoles e entre casas, e saída pelo SLIRP (`ipv6-net` com o prefixo da casa) só com rota
IPv6 padrão no PC, lida com `ip -j -6 route show table all`. Se o QEMU recusar o IPv6, o VR sobe só com IPv4 e o
estado mostra `backend` falso.
- Trata-se de isolamento para testes com convidados de confiança. Há uma janela de atualização das rotas. A política não cobre todos os casos de VPN com prefixos públicos remotos nem substitui um firewall de segurança. O VR só reserva a porta de uma VM quando ela solicita SSH no boot. Mudanças no cadastro ativo exigem reiniciar a rede.

## Como validar

```bash
python3 tests/test_roteador.py
PORTBENCH_TESTE_REDE=1 PORTBENCH_TESTE_DNS=1 python3 -m unittest discover -s tests
```

A primeira chamada testa DHCP e troca simulada de rotas sem QEMU. A segunda inclui QEMUs sem discos, falha de inicialização por porta ocupada, encerramento inesperado do auxiliar, reinício, cancelamento de boot e duas redes concorrentes. A opção DNS permite consultar example.org. O teste confirma que cortar o DNS de uma rede preserva a outra e que o retorno funciona.

Para repetir o ensaio com os dois firmwares, usar o [roteiro do E01](rede-qemu.md#como-repetir) com `python3 tests/ensaio_rede.py --vr darkos rocknix-2`. Iniciar ambos os clientes dentro dos 60 segundos de reserva. Nesse modo a ponte de teste traduz os arquivos online, pausa1 e pausa2 em comandos do gerente. A medição por arquivo medir pertence somente ao protótipo anterior.

No Fedora, dArkOS e ROCKNIX obtiveram .15 e .16 via DHCP e responderam por SSH. A sonda confirmou resolução DNS, HTTPS, pausa individual, descoberta UDP durante o corte geral e retomada do mesmo socket TLS. Com o VR offline, HTTPS pelo cabo e pelo Wi-Fi do host retornou 200 nas duas interfaces. A substituição das rotas foi simulada no teste da política, e a troca física entre cabo e Wi-Fi com o VR ligado foi exercitada em 24/12 com `tests/ensaio_troca_host.py` ([matriz](matriz-redes.md#troca-da-conexão-do-pc-t033)).

## Boot e administração (E04)

O comando run consulta [rede_vm.py](../lib/rede_vm.py) com a trava da VM adquirida. Com vínculo, o gerente reserva o socket e o QEMU inicia com a MAC cadastrada. Um cadastro inválido, marcador divergente, porta conflitante ou VR indisponível interrompe a inicialização. A saída do processo libera a reserva pendente. A desconexão de cada cliente remove seu encaminhamento e a última encerra o VR.

O QEMU auxiliar tem um monitor QMP privado. O gerente solicita hostfwd_add e hostfwd_remove apenas para o cliente em questão, sempre em 127.0.0.1. A opção `--no-ssh` permite iniciar sem reservar a porta. O campo `ssh_ativo` em `portbench json` indica encaminhamento configurado para uma VM ligada. O sshd do CFW ainda pode estar iniciando. O agente informa porta nula quando uma VM ligada está sem encaminhamento.

O reinício consulta o encaminhamento atual e confere se o identificador de boot mudou. Sem SSH, o desligamento tenta o botão virtual. Se o firmware não desligar, a CLI retorna erro e o encerramento forçado continua sendo uma decisão explícita do usuário.

A interface oferece manter as VMs ligadas ao sair. [console_vm.py](../lib/console_vm.py) conserva a sessão do processo e continua consumindo a saída serial quando o VTE fecha. Ao reabrir a interface, o D-Bus permite recuperar a tela e o SSH permite abrir outra sessão. O console serial anterior não é reconectado.

### Validação

- `python3 tests/test_rede_vm.py` cobre NAT, falha sem fallback, marcador ausente, trava da VM, estado de SSH e fechamento do terminal. O teste do agente usa uma VM fictícia e verifica que o QEMU não foi chamado com o cadastro inválido.
- O teste de integração em `tests/test_roteador.py` verifica duas portas de cliente, reserva sem SSH, liberação individual e preservação do segundo cliente. A janela GTK foi testada em Xvfb, com outro application_id e um processo de teste no VTE.
- `python3 tests/ensaio_boot.py darkos rocknix-2` prepara cópias dos dois discos qcow2 na mesma biblioteca temporária. Requer as duas VMs desligadas, imagem de base disponível, portas livres e espaço para as cópias. O teste usa os nomes boot1 e boot2 e imprime PORTBENCH_DATA e XDG_CONFIG_HOME. Exportar ambas em outro terminal antes de operar as cópias com o agente. Manter o preparador aberto e não usar os discos originais durante o teste. Após desligar as duas e conferir o estado, executar `touch "${PORTBENCH_DATA:?}/encerrar"` no ambiente temporário e fechar esse terminal.
- Na LAN offline, o dArkOS recebeu 192.168.50.15 e o ROCKNIX recebeu 192.168.50.16. O HTTPS externo expirou e a LAN respondeu ao ping. A cópia do dArkOS não tinha jogos instalados. Um script temporário em /roms/ports gravou um log e aguardou enquanto o agente exercitou abrir, rodando, log e fechar. O ensaio validou o ciclo do port sem testar renderização de jogo.
- Após o desligamento do ROCKNIX, o dArkOS preservou SSH e endereço. O reinício autorizado de boot1 retornou com novo identificador de boot e o mesmo IP. Ao desligar, retirar o vínculo e ligar novamente, a cópia recebeu 10.0.2.15 via 10.0.2.2. As cópias foram desligadas e o diretório de teste foi liberado.
