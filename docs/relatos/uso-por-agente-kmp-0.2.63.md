# O portbench usado por um agente: testes da 0.2.63 do KMP

Relato de 2026-12-08. O Claude Code (agente) usou o portbench para testar a 0.2.63 do KMP Client nas VMs
`muos@cartucho`, `amberelec@cartucho`, `darkos@cartucho` e `rocknix-2`. A maior parte do trabalho passou pelo
`./portbench agente`; bateria e carregador passaram pelos comandos normais.

## O que funcionou bem

- **Achou bugs que não apareciam em outro lugar.** No AmberELEC, o daemon do KMP nunca subia, porque o BusyBox de lá
  não tem `setsid`. O bug existia desde 2026-10-18 e nenhum teste em contêiner o pegou. O layout de ports do muOS
  (launchers em `ROMS/Ports`, dados em `ports`, nos dois cartões) só pôde ser confirmado com o userland original.
- **Respostas em JSON.** O agente lê `ok`, `erro` e a saída sem interpretar texto livre. Com `abrir`, `rodando` e
  `fechar`, deu para confirmar que um port instalado pelo KMP abre e grava o save, sem captura de tela.
- **Bateria e carregador simulados.** `./portbench battery muos@cartucho 21` e `charger on|off` testaram a regra de
  semeadura (pausa abaixo de 30%, a não ser no carregador) nos dois sentidos em minutos.
- **Regras claras no AGENTS.md.** A lista do que o agente não pode rodar deixou claro onde parar, sem precisar
  perguntar a cada passo.

## Atritos encontrados

| # | Atrito | Como contornei | Sugestão |
|---|---|---|---|
| 1 | `agente abrir` falha no `muos@cartucho`: falta `/opt/studio/port.sh` na VM | copiei `profiles/muos/port.sh` para `/tmp` e rodei `sh /tmp/port.sh abrir\|rodando\|fechar <.sh>` | ver abaixo |
| 2 | Enviar arquivo por heredoc com `./portbench ssh` derruba a conexão no dropbear do muOS | `tar` pela entrada padrão do `ssh` | `portbench agente envia <vm> <arquivo> <destino>` |
| 3 | `rocknix@cartucho` e `rocknix-2` usam a mesma porta SSH (2224) | liguei uma de cada vez | sortear outra porta ao criar uma VM do mesmo perfil, ou avisar no `ligar` |
| 4 | Não há como saber o que um teste deixou na VM | apaguei pastas criadas no teste sem conferir uma por uma, um erro meu | `portbench agente diff <vm>`: arquivos criados ou mudados desde o boot |
| 5 | Bateria e carregador ficam fora do `agente` | usei `./portbench battery`, que responde em texto | `agente bateria <vm> [<pct>] [--carregador on\|off]`, em JSON |

### 1. `port.sh` ausente no muOS

O `docs/muos.md` diz que o `profiles/muos/port.sh` fica em `/opt/studio`, e o `PORT_OPEN` do perfil chama
`/opt/studio/port.sh abrir %s`. Na VM `muos@cartucho` o arquivo não existia. Suspeito que a VM foi provisionada antes
de o `port.sh` entrar no perfil; não conferi. Duas saídas possíveis: reprovisionar a VM (comando de humano) ou fazer o
`ligar` sincronizar os arquivos do `studio` quando estiverem desatualizados. Hoje, a resposta de `agente abrir` diz só
que o comando falhou. Um erro como "falta /opt/studio/port.sh: reprovisione" economizaria a investigação.

### 2. Heredoc no dropbear

Um `./portbench ssh muos@cartucho 'cat > /tmp/x' <<EOF ... EOF` fechou a conexão antes do fim. Com
`tar -cf - arquivo | ./portbench ssh muos@cartucho 'tar -xf - -C /tmp'` funcionou. Os outros CFWs (OpenSSH) aceitaram
os dois jeitos.

### 4. Estado da VM depois do teste

O AGENTS.md pede para desfazer as instalações de teste. Sem um registro do que mudou, o agente depende da própria
memória do que criou, e foi aí que eu errei: apaguei `/mnt/sdcard/ROMS` e pastas `.kmp` sem confirmar que vinham do
teste. Um `diff` desde o boot (ou desde um marco, `agente marca <vm>`) deixaria a limpeza segura.

## Resultado

Com o portbench, a 0.2.63 saiu testada em quatro firmwares, e um bug antigo do AmberELEC foi corrigido. Todas as
VMs ficaram desligadas ao fim dos testes.
