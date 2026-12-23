# Matriz de redes virtuais do M1

Ensaio de 22/12/2026 em Fedora 45, QEMU 11.1.3. Resultados parciais. A aprovação do MVP depende das combinações pendentes.

## Reprodução

Em um clone, use duas VMs desligadas da mesma biblioteca com portas SSH diferentes, sem outro ensaio rodando. Reserve espaço temporário para os dois discos. Os nomes abaixo são exemplos. Confira os identificadores em `./portbench agente estado`.

```bash
python3 tests/ensaio_m1.py muos darkos
python3 tests/ensaio_m1.py rocknix knulli
python3 tests/ensaio_m1.py archr amberelec
```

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

## Distribuição e recuperação

`./portbench setup --estado` informa em `redes` se há `ip` e os recursos QEMU `user`, `hubport` e `stream`. A consulta não inicia VMs. O instalador por usuário, RPM e DEB usam a seleção de arquivos de `lib/instalar.sh`. O RPM foi gerado sem instalação e conferido com `rpm -qlp` e `rpm -qpR`. Inclui o diagnóstico, a tela GTK e o exemplo, com dependências iproute e qemu-system-aarch64. O DEB declara iproute2 e qemu-system-arm. Revisão do manifesto apenas, pois dpkg-deb não estava disponível. Nenhum pacote foi instalado.

A LAN usa sockets Unix e SLIRP sem privilégios adicionais. A instalação de pacotes pelo setup mantém a autorização existente. Se faltar um recurso opcional, consulte o [guia de redes](redes.md) e desligue os consoles antes de desconectar a VM. O retorno ao NAT exige retirar o vínculo explicitamente.
