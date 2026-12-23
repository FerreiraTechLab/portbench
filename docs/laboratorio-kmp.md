# Laboratório offline do KMP

Use este laboratório para verificar sincronização de catálogo, descoberta pelo tracker e transferência
de um port pequeno entre duas casas. Ele usa o `kmp_seed_node.py` e os daemons Linux e ARM64 do KMP.
O catálogo contém o exemplo local `love-teste` e 512 KiB de dados sintéticos para observar várias peças.

## Pré-requisitos

- Host Linux x86-64 com namespaces de usuário, rede e PID liberados, `/dev/net/tun`, `unshare`, `ip`,
  Python 3 e OpenSSL com Ed25519. A interface TUN existe exclusivamente no namespace privado.
- Uma árvore **confiável** do KMP, incluindo os scripts de release, o Client e os binários
  `build/torrentd/kmp-torrentd-linux-amd64` e `KMP/libs.aarch64/kmp-torrentd`. O exemplo usa `../KMP`.
  O portbench executa ferramentas dessa árvore para montar o catálogo e gera uma cópia temporária do Client.
- Duas VMs desligadas com Python 3, curl, SSH e portas distintas para o ensaio. Comece com duas.
  Para a loja gráfica também é preciso PortMaster com LÖVE 11.5.

## Ensaio automatizado

Execute uma rodada de cada vez. Cada comando cria duas cópias descartáveis, inicia um VR por casa, liga o
laboratório, testa UPnP desligado e ligado, confere o SHA-256 dos arquivos e encerra os processos e as cópias.

```bash
python3 tests/ensaio_laboratorio.py darkos muos ../KMP casas
python3 tests/ensaio_laboratorio.py darkos muos ../KMP cgnat
```

Se a biblioteca removível não aparecer, informe `muos@/caminho/da/biblioteca`. O ensaio roda o sincronizador
Python e o daemon do Client por SSH. Ele lê o torrent do catálogo já ativado, sem instalar o pacote no cartão.
A primeira descoberta usa a chave oficial e deve acusar assinatura inválida. A seguinte usa a chave de teste.

## Uso interativo

1. Crie duas redes conforme [Casas e CGNAT](redes.md#casas-e-cgnat). Use VMs descartáveis e mantenha a
   saída pelo PC desligada. Verifique `internet_permitida` nas duas redes.
2. Em um terminal, rode `./portbench rede laboratorio ../KMP`. Deixe o comando em primeiro plano.
   Ele mostra o caminho temporário terminado em `/port` quando o nó está pronto. Use o mesmo usuário,
   cadastro e diretório de execução para iniciar as VMs. Há um laboratório por trânsito.
3. Na cópia de teste do console, coloque a pasta `KMP-Lab` desse caminho na pasta de dados dos ports e
   `KMP Laboratorio.sh` na pasta dos scripts do CFW. No dArkOS ambas ficam em `/roms/ports`. No muOS,
   são `/mnt/mmc/ports` e `/mnt/mmc/ROMS/Ports`, respectivamente. Use uma cópia limpa em cada sessão.
4. Abra **KMP Laboratorio** para optar pelo catálogo de teste. A faixa **LABORATÓRIO PORTBENCH · CATÁLOGO
   DE TESTE** deve aparecer sobre a loja. O launcher usa configuração, cache, identidade do LÖVE e RPC
   próprios. O launcher oficial continua com sua raiz original. A instalação de um port pela loja ainda
   escreve nas pastas de ports da VM.
5. Consulte `./portbench agente rede estado azul` ou abra a rede na GUI. Confira `transito.laboratorio`
   e os mapeamentos. Para a matriz, use `rede servico azul upnp on` ou `off` e repita para a outra casa
   antes de abrir o Client. Mantenha NAT-PMP desligado para isolar o efeito de UPnP.

O namespace do servidor contém apenas loopback e a interface de trânsito. O catálogo HTTPS atende em
`203.0.113.2:8443`, o tracker HTTP em `203.0.113.2:6969/announce` e o seed em TCP/UDP 6881. Nenhum desses
serviços precisa de uma porta nas interfaces físicas do PC. Mensagens de DHT sem nós iniciais são esperadas.

## Chaves e encerramento

O diretório temporário privado contém `espelho/` com o head, a assinatura, o snapshot e o pacote,
`seed/` com os dados do nó, e `cliente/` com a raiz pública de teste, o certificado TLS e as fontes.
A chave privada Ed25519 é descartada logo após assinar o catálogo. O servidor usa outra chave para TLS.
Somente os arquivos públicos seguem para `KMP-Lab/lab`. O head vale um dia. Cada nova execução gera outra raiz.

Encerre as cópias de teste pelo agente. Depois que a última casa sai, o servidor encerra. Ctrl+C também
encerra o servidor. O supervisor limpa os arquivos temporários. Se você copiou o launcher manualmente,
a cópia permanece no cartão até descartar a VM. Não reutilize o estado de uma execução com outra chave.

## Limites

O tracker é único, em memória, restrito aos dois torrents e ao formato compacto IPv4. Os pares expiram
em 90 s. O tráfego do laboratório não mede alcance pela internet nem o comportamento de uma operadora real.
A seleção de pares, o agendamento das VMs e o tamanho do pacote influenciam a divisão dos bytes. Uma
transferência direta com UPnP não comprova abertura simultânea por BEP 55. Veja a
[matriz medida](matriz-redes.md#laboratório-kmp-e13).
