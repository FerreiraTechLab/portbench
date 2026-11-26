# KMP Client 0.2.62 no muOS: falhas e alterações sugeridas

Teste de 2026-11-25 no portbench: userland original do muOS 2606.0 ANDROMEDA (RG40XX-H), kernel 6.12 e GPU
virtuais. Pacote `KMP-v0.2.62.zip`, SHA-256 `85776c61…fd631450`, igual ao publicado. Nada foi testado no aparelho.

Cada item diz se foi **observado** na VM ou **lido** no código. Linhas de `main.lua` são as do `game.love`.

## Resumo

| # | Problema | Gravidade | Base |
|---|---|---|---|
| 1 | Ports são instalados em `/roms/ports`, fora do lugar do muOS | alta: o port não deve abrir nem aparecer no menu | observado |
| 2 | Desinstalação, atualização e recuperação usam os mesmos caminhos fixos | alta | lido |
| 3 | `kmp-torrentd` encerra se o sistema não tem IPv6 | média | observado |
| 4 | Rede que parece bloquear BitTorrent: "Só P2P" não baixa e a mensagem não aponta o espelho | baixa | observado / lido |
| 5 | Arquivos do daemon ficam `0755` no exFAT, inclusive o segredo do RPC | baixa | observado |

Funcionou: abrir a interface, sair com Start + Select, daemon 0.2.9 (com IPv6), catálogo assinado (sequência 27,
10 itens) e download com P2P + espelho HTTP (SHA-256 do Celeste 64 conferido).

## 1. Destino da instalação

**Observado.** Com o KMP nos caminhos documentados para o muOS, o Celeste 64 1.1.1 foi instalado em:

    /roms/ports/Celeste64.sh
    /roms/ports/celeste64/
    /roms/ports/.kmp/

| | Esperado no muOS | Onde ficou |
|---|---|---|
| launcher | `/mnt/mmc/ROMS/Ports/` | `/roms/ports/` |
| dados | `/mnt/mmc/ports/` | `/roms/ports/` |
| partição | cartão (23,4 GB livres) | raiz do sistema (3,1 GB livres) |

`/roms/ports` existe no rootfs do muOS (contém `PortMaster/`), por isso nenhuma verificação falha.

**Causa.** `main.lua:35`: `local sdPaths = { "/roms/ports", "/roms2/ports" }`. `startTorrentDownload`
(`main.lua:829`) passa `sdPaths[currentSd]` ao `install.py`, que grava tudo em uma base única.

**Consequência (lida, não executada).** O `control.txt` do muOS deriva `$directory` do caminho do script. Para
`/roms/ports/Celeste64.sh` o resultado é `roms/ports`, e o launcher usa `GAMEDIR=/roms/ports/ports/celeste64/`.
O `mkdir -p` cria essa pasta vazia e `./Celeste64` não é encontrado.

**Alteração sugerida.**

1. Escolher os destinos por firmware (o `KMP.sh` já exporta `KMP_FIRMWARE`). No muOS, cartão 1 em `/mnt/mmc` e
   cartão 2 em `/mnt/sdcard`, se montado.
2. Separar **launcher** e **dados**: raízes `.sh` para `<cartão>/ROMS/Ports/`, as demais para `<cartão>/ports/`.
3. No `install.py`, `install`, `update`, `uninstall` e `recover` recebem um único `base_path`. O diário da
   transação precisa guardar o destino de cada raiz. As duas pastas do muOS estão no mesmo sistema de arquivos,
   então o `os.replace` entre elas continua possível.
4. Decidir o que fazer com o que já foi instalado em `/roms/ports` (avisar ou migrar).

## 2. Demais caminhos fixos

| Local | Trecho |
|---|---|
| `main.lua:173` | registro de port instalado e atualizações (`sdPaths[currentSd]`) |
| `main.lua:382-383` | lista do desinstalador (`scanDir`) |
| `main.lua:589` | escolha inicial do cartão |
| `main.lua:36` | rótulos `SD1 (/roms)` e `SD2 (/roms2)` |
| `KMP.sh:105` | recuperação de instalações interrompidas |

Todos precisam usar a mesma lista de destinos do item 1. Trocar só o instalador deixaria o port fora da lista de
desinstalação e sem recuperação após queda de energia.

## 3. `kmp-torrentd` sem IPv6

**Observado.** Com um kernel sem IPv6, o daemon não subiu e a interface abriu sem backend:

    subsequent listen: listen tcp6 :41891: socket: address family not supported by protocol

Trocado só o kernel por um com IPv6, o mesmo pacote funcionou. O kernel 4.9.170 da imagem do RG40XX-H lista IPv6
como embutido, então o aparelho de fábrica não deve ser afetado; firmwares com IPv6 desligado podem ser.

**Alteração sugerida.** Se o socket IPv6 falhar, seguir em IPv4. Mostrar na interface a última linha do `aria2.log`
quando o daemon não iniciar.

## 4. "Só P2P" em rede que parece bloquear BitTorrent

**Observado.** O modo "Só P2P" não baixou; P2P + espelho HTTP baixou. O teste de rede deu o mesmo resultado na VM e no
PC hospedeiro:

| Teste | Resultado |
|---|---|
| HTTPS (TCP 443), DNS e NTP por UDP | ok |
| TCP no nó `163.176.18.211:6881` | conecta |
| handshake BitTorrent nesse nó (sem criptografia) | sem resposta |
| uTP e DHT nesse nó | sem resposta |
| DHT pública (3 servidores) e trackers UDP (2) | sem resposta |

O mais provável é filtro de BitTorrent na rede (institucional), **não defeito do KMP**. Não foi provado. Falta
repetir em outra rede. O nó também pode exigir criptografia, o que explicaria só o handshake.

**Lido.** Já há limite de 180 s sem atividade, com "Nenhum peer alcancavel; verifique NAT, firewall ou seeds ativos."
(no "Só P2P" sem metadados, "Metadados indisponiveis: nenhum peer encontrado por DHT ou tracker.").
Até lá a tela mostra "Procurando fontes...".

**Alteração sugerida.** Nessas mensagens do "Só P2P", oferecer o download com espelho HTTP.

## 5. Permissões no exFAT

**Observado.** Em `/mnt/mmc` (exFAT, `fmask=0022`) `conf/daemon/rpc.secret` fica `0755`; o `umask 077` e o `chmod 600`
do `daemon.sh` não têm efeito. Risco baixo: tudo roda como root e o RPC escuta em `127.0.0.1`. Se importar, guardar o
segredo em um sistema de arquivos com permissões (`/run`, por exemplo).

## Como verificar a correção

1. Instalar um port: `.sh` em `/mnt/mmc/ROMS/Ports/`, dados em `/mnt/mmc/ports/` e nada novo em `/roms/ports`.
2. Abrir o port pelo menu do muOS ou com `bash /mnt/mmc/ROMS/Ports/<port>.sh`.
3. Conferir que aparece em "Instalados", atualiza e desinstala sem deixar sobras.
4. Interromper uma instalação e reabrir o KMP: a recuperação deve agir em `/mnt/mmc`.
5. Repetir em dArkOS/ArkOS e ROCKNIX, para garantir que os destinos deles não mudaram.

## Limites deste teste

* O NAT do QEMU não recebe conexões de entrada: hole punching e semeadura não foram avaliados.
* O nó comunitário foi desligado (`community_node=0`) antes da primeira abertura.
* A abertura do Celeste 64 e a desinstalação não foram executadas.
