# Roteador virtual — E03

O [gerente](../lib/roteador.py) recebe uma rede validada pelo [cadastro](cadastro-redes.md). O QEMU auxiliar roda com `-M none`, sem discos. SLIRP fornece NAT IPv4, DNS e os encaminhamentos SSH em 127.0.0.1. O [comutador e o serviço DHCP](../lib/rede_ipv4.py) usam Python e sockets Unix. Não precisam de TAP, sudo ou alterações no roteador da casa.

O boot normal ainda segue o caminho legado. A chamada automática a partir de `portbench run` entra no E04. A CLI pública e o agente de redes entram no E05.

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

- O DHCP responde diretamente a cada porta. DISCOVER recebe a oferta cadastrada e REQUEST recebe ACK ou NAK para endereço antigo. A concessão de 24 h usa o gateway .2, o DNS .3 e máscara /24. O VR não encaminha esses pedidos ao SLIRP. A reserva independe da ordem de boot.
- Cada vínculo tem um canal. O comutador confere MAC e IP de origem. Broadcast e multicast circulam apenas entre pares da mesma rede. Cada destino possui um limite de fila para impedir que um leitor lento paralise a LAN.
- A saída admite TCP e UDP para IPv4 global, com exceção dos endereços locais e prefixos diretamente conectados do host. O gateway aceita as respostas dos fluxos administrativos iniciados pelo host. O DNS virtual é liberado apenas com internet habilitada. O corte aplica o filtro nos dois sentidos, inclusive a sessões existentes. Uma conexão TCP pode retomar por retransmissão.
- A tabela IPv4 é consultada com `ip -j -4 route show table all` a cada dois segundos. Sem leitura válida, a saída fica bloqueada. IPv6 externo, fragmentação, opções IPv4 e ICMP externo ficam fora desta etapa.
- Trata-se de isolamento para testes com convidados de confiança. Há uma janela de atualização das rotas. A política não cobre todos os casos de VPN com prefixos públicos remotos nem substitui um firewall de segurança. As portas de SSH de todos os vínculos são reservadas enquanto a rede está ativa. Mudanças no cadastro ativo exigem reiniciar a rede.

## Como validar

```bash
python3 tests/test_roteador.py
PORTBENCH_TESTE_REDE=1 PORTBENCH_TESTE_DNS=1 python3 -m unittest discover -s tests
```

A primeira chamada testa DHCP e troca simulada de rotas sem QEMU. A segunda inclui QEMUs sem discos, falha de inicialização por porta ocupada, encerramento inesperado do auxiliar, reinício, cancelamento de boot e duas redes concorrentes. A opção DNS permite consultar example.org. O teste confirma que cortar o DNS de uma rede preserva a outra e que o retorno funciona.

Para repetir o ensaio com os dois firmwares, usar o [roteiro do E01](rede-qemu.md#como-repetir) com `python3 tests/ensaio_rede.py --vr darkos rocknix-2`. Iniciar ambos os clientes dentro dos 60 segundos de reserva. Nesse modo a ponte de teste traduz os arquivos online, pausa1 e pausa2 em comandos do gerente. A medição por arquivo medir pertence somente ao protótipo anterior.

No Fedora, dArkOS e ROCKNIX obtiveram .15 e .16 via DHCP e responderam por SSH. A sonda confirmou resolução DNS, HTTPS, pausa individual, descoberta UDP durante o corte geral e retomada do mesmo socket TLS. Com o VR offline, HTTPS pelo cabo e pelo Wi-Fi do host retornou 200 nas duas interfaces. A substituição das rotas foi simulada no teste da política. A troca física da rota padrão durante uma sessão ainda não foi exercitada.
