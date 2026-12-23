# Carga do KMP no portbench (T07.6)

Ensaio de 23/12/2026 em Fedora 45 com 15.679 MiB de RAM, 12 CPUs lógicas disponíveis e QEMU 11.1.3.
Cada VM usa dArkOS trixie 11182026, 1.024 MiB de RAM, quatro vCPUs e o mesmo `kmp-torrentd` ARM64 0.2.11.
O host também executava outros aplicativos. A memória disponível na partida é mais útil para repetir
o ensaio do que a capacidade nominal da máquina.

## Método

- Cada rodada cria uma biblioteca descartável no meio escolhido. Ela contém uma cópia do qcow2 de
  origem e um disco diferencial por VM. A imagem de firmware de base, o kernel e a chave de SSH
  permanecem no PC. O que muda entre as rodadas é onde ficam os arquivos qcow2.
- A LAN começa sem saída externa. Os clientes usam descoberta local, sem tracker, com upload sem
  limite configurado. O conteúdo é sintético. Cada etapa repete um bloco aleatório de 1 MiB em
  um arquivo novo de 200 MiB. O arquivo e os downloads residem em `/roms` nos discos virtuais.
- A primeira VM distribui o arquivo. Cada outra VM baixa uma cópia ao mesmo tempo. Concluída uma
  etapa, as VMs permanecem ligadas e entra uma nova. São 200, 400 e 600 MiB recebidos por etapa.
  Os arquivos anteriores permanecem disponíveis até o fim da rodada.
- O cronômetro começa ao solicitar os downloads e termina com a sincronização do último receptor.
  Inclui RPC, SSH e a espera entre consultas de progresso (8 s mais a duração da consulta).
  Exclui boot, instalação do daemon, produção do arquivo e conferência final de SHA-256.
  A vazão agregada é o total recebido dividido pelo maior tempo, sem descontar a espera de medição.
- A cada dois segundos, o ensaio soma o RSS dos processos QEMU dos consoles e lê `MemAvailable`
  e `SwapFree` do host. O RSS pode contar páginas compartilhadas mais de uma vez. O VR, a
  interface gráfica e outros aplicativos afetam os valores do host.
- A E/S soma a diferença de `read_bytes` e `write_bytes` em `/proc/<pid>/io` dos QEMUs. Leituras
  resolvidas pelo cache podem aparecer como zero. O crescimento usa blocos alocados no host
  (`st_blocks × 512`). A cópia inicial e a preparação do arquivo pelo distribuidor precedem
  a medição, mas ocupam espaço no meio.

## Resultados

Valores em MiB, exceto os tempos em segundos e a vazão agregada em MiB/s. Os tempos
seguem a ordem dos receptores. Na coluna de crescimento, a primeira posição é o distribuidor.
Cada linha representa uma execução, sem média de repetições.

### Disco do PC

Antes de criar as VMs, o host tinha 6.302 MiB disponíveis e 3.354 MiB livres na swap.

| VMs | Tempos | MiB/s | Pico RSS | RAM disponível mín. | Swap livre mín. | Leitura | Escrita | Crescimento qcow2 |
|---:|---|---:|---:|---:|---:|---:|---:|---|
| 2 | 24,6 | 8,13 | 2.401 | 3.804 | 3.315 | 1,9 | 239,2 | 0 / 203 |
| 3 | 38,1 / 38,3 | 10,44 | 3.905 | 2.683 | 2.304 | 10,3 | 705,0 | 1,2 / 203 / 221 |
| 4 | 86,1 / 84,4 / 83,4 | 6,97 | 5.219 | 1.638 | 602 | 121,2 | 1.053,5 | 2,4 / 204,1 / 203 / 223,4 |

O conjunto temporário chegou a cerca de 2,4 GiB. Os seis downloads passaram na verificação
de SHA-256. O maior rendimento agregado ocorreu com três VMs. Com quatro, a etapa transferiu
50% mais dados e levou 2,25 vezes o tempo da etapa anterior.

### Pendrive ext4

Antes de criar as VMs, o host tinha 7.583 MiB disponíveis e 1.978 MiB livres na swap.
O pendrive tinha 4,2 GiB livres. A cópia de base ocupou aproximadamente 420 MiB.

| VMs | Tempos | MiB/s | Pico RSS | RAM disponível mín. | Swap livre mín. | Leitura | Escrita | Crescimento qcow2 |
|---:|---|---:|---:|---:|---:|---:|---:|---|
| 2 | 99,6 | 2,01 | 2.403 | 3.208 | 2.602 | 2,1 | 295,3 | 2,9 / 203,2 |
| 3 | 244,9 / 251,1 | 1,59 | 3.777 | 2.020 | 1.484 | 15,9 | 618,7 | 5,9 / 204 / 204,2 |
| 4 (repetição isolada) | 256,7 / 333,7 / 283,4 | 1,80 | 4.828 | 1.892 | 1.486 | 8,1 | 863,6 | 6,8 / 206,8 / 205,6 / 204,9 |

Na primeira etapa com quatro VMs, uma consulta `aria2.tellStatus` excedeu o prazo de 200 s do agente de
teste. O arquivo de um receptor ficou sem verificação. Isso invalida a medição completa daquela
etapa. A falha de consulta por si só não permite afirmar que o daemon parou. O ensaio passou a
repetir leituras e sincronizações até três tentativas, sem reenviar a inclusão do torrent.

A repetição isolada começou em uma nova biblioteca, com 7.209 MiB disponíveis e 1.967 MiB livres
na swap antes de preparar as VMs. Sem as transferências anteriores, o estado dos caches, do
pendrive e da memória era diferente. Os três arquivos passaram na conferência de SHA-256.
Na rodada progressiva, os arquivos das etapas com duas e três VMs também passaram.
A memória livre e a swap variaram com os demais processos. Não é possível atribuir
o timeout a uma causa única com estas medidas.

## Recomendação para E10 e E13

- **PC** — usar até três consoles neste host com esta carga. Quatro funcionaram, mas a vazão
  agregada caiu cerca de 33% em relação a três e a margem de RAM diminuiu.
- **Pendrive testado** — usar dois consoles na rotina. A etapa com três funcionou, mas levou
  251,1 s para 400 MiB. Com quatro foi preciso repetir a medição. Para testar três ou quatro
  consoles com frequência, prefira gravar os discos diferenciais no PC.
- **Novos serviços** — começar com dois consoles, um por casa, e medir novamente com o nó
  público, o catálogo e o tracker em execução. Essa topologia e os outros CFWs ainda não
  foram medidos. Não há limite rígido de VMs imposto por estes resultados.

O crescimento observado nos receptores foi de aproximadamente 203 a 223 MiB por download
de 200 MiB. Os contadores incluem gravações do sistema convidado. O local de escrita, a
sincronização e o cache influenciam o tempo. Estes valores não medem a velocidade da rede
física nem a taxa sustentada do dispositivo de armazenamento isoladamente.

## Reprodução

No clone, selecione uma VM dArkOS desligada de uma biblioteca POSIX e um binário ARM64
confiável. O teste executa o binário como root somente nas cópias, usando o agente.
Confira se o pendrive está montado e mantenha-o conectado até a limpeza. Rode um comando
por vez, com as portas locais 24201 a 24204 livres.

```bash
mkdir -p build
python3 tests/ensaio_carga.py darkos ../KMP/KMP/libs.aarch64/kmp-torrentd build
python3 tests/ensaio_carga.py darkos ../KMP/KMP/libs.aarch64/kmp-torrentd "/run/media/$USER/PORTBENCH"
```

Para repetir só a etapa de quatro VMs, acrescente `--somente --maximo 4`.
Use `--maximo 2` ou `--maximo 3` para limitar a rodada. O ensaio exibe o diretório de trabalho
e uma linha JSON por etapa concluída. Se o desligamento pelo agente falhar, preserve a pasta.
Aponte `PORTBENCH_DATA` para ela e `XDG_CONFIG_HOME` para o subdiretório `cfg`. Confira
`./portbench agente estado` e desligue apenas as cópias pelo agente.
