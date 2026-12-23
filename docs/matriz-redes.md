# Matriz de redes virtuais do M1

Ensaios de 22 e 23/12/2026 em Fedora 45, QEMU 11.1.3. Resultados parciais. A aprovação do MVP depende das combinações pendentes.

## Reprodução

Em um clone, use duas VMs desligadas com portas SSH diferentes, sem outro ensaio rodando. Reserve espaço temporário para os dois discos. Os nomes abaixo são exemplos. Confira os identificadores em `./portbench agente estado`.

```bash
python3 tests/ensaio_m1.py muos darkos
python3 tests/ensaio_m1.py rocknix knulli
python3 tests/ensaio_m1.py archr amberelec
```

As VMs podem estar em bibliotecas diferentes. Se uma biblioteca não aparecer no inventário, use o caminho absoluto, como `muos@/caminho/da/biblioteca`. Mantenha as duas bibliotecas montadas durante o ensaio.

Acrescente `nat` ou `lan` para executar só uma etapa. O teste inicia cópias temporárias pelo agente e usa curl no convidado para HTTPS por IP e por nome. O teste LAN também exige base64 e timeout no convidado e aarch64-linux-gnu-gcc no host. O compilador só é necessário para a [demonstração](../examples/rede/dupla.c). O roteador virtual e o NAT individual funcionam sem ele.

Na LAN `domestica`, o servidor escuta na porta 32309. O cliente envia um broadcast UDP e usa o endereço da resposta para abrir a sessão TCP. Ambos conferem a mensagem de retorno. O terminal mostra a confirmação por sentido. O ensaio troca os papéis e repete o ciclo com a saída cortada e restaurada. As sondas usam 1.1.1.1 e example.org. Um erro de certificado ou a ausência de curl exige investigação separada. O corte deve manter o SSH e as partidas locais.

O ensaio encerra as cópias pelo agente e remove apenas a biblioteca temporária após verificar o desligamento. Se uma VM continuar ligada, use o caminho informado em `PORTBENCH_DATA` e o subdiretório `cfg` em `XDG_CONFIG_HOME`. Confira `./portbench agente estado` antes de pedir `./portbench agente desligar boot1` ou `boot2`. Não force o encerramento. Não publique logs brutos de boot.

## Cobertura de firmware

Ensaios de 22 e 23/12/2026 com `tests/ensaio_m1.py`. "LAN" = boot, DHCP com o IP reservado, SSH, descoberta UDP e troca TCP
nos dois sentidos (cada console como servidor e como cliente), com a saída ligada, cortada e religada.

| Perfil | NAT individual | LAN compartilhada | Dupla |
|---|---|---|---|
| muOS 2606 | ✅ boot, SSH, HTTPS por IP e por nome | ✅ completa; no corte, LAN ✅ e saída bloqueada (curl 28) | dArkOS ✅ |
| dArkOS trixie 11182026 | ✅ | ✅ completa | muOS ✅ |
| ROCKNIX 20261101 | ✅ | ✅ completa | KNULLI ✅ |
| KNULLI Scarab 20260511 | ✅ | ✅ completa (no corte, nomes externos falham na hora: curl 6) | ROCKNIX ✅ |
| Arch R | Pendente | Pendente | AmberELEC: VMs ausentes neste PC |
| AmberELEC | Pendente | Pendente | Arch R: VMs ausentes neste PC |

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

## Distribuição e recuperação

`./portbench setup --estado` informa em `redes` se há `ip` e os recursos QEMU `user`, `hubport` e `stream`. A consulta não inicia VMs. O instalador por usuário, RPM e DEB usam a seleção de arquivos de `lib/instalar.sh`. O RPM foi gerado sem instalação e conferido com `rpm -qlp` e `rpm -qpR`. Inclui o diagnóstico, a tela GTK e o exemplo, com dependências iproute e qemu-system-aarch64. O DEB declara iproute2 e qemu-system-arm. Conforme o [registro do E07](plano-redes.md#e07--validação-e-distribuição-do-mvp), o DEB foi gerado em um contêiner Debian trixie e o diagnóstico de rede respondeu com o QEMU 10.0.

A LAN usa sockets Unix e SLIRP sem privilégios adicionais. A instalação de pacotes pelo setup mantém a autorização existente. Se faltar um recurso opcional, consulte o [guia de redes](redes.md) e desligue os consoles antes de desconectar a VM. O retorno ao NAT exige retirar o vínculo explicitamente.
