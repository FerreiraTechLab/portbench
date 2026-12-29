# Release dos componentes prontos

Como publicar o kernel, o overlay comum e os extras para download (Épico 2 do
[plano de distribuição](plano-distribuicao.md)). O formato dos arquivos está em [formato-pacotes.md](formato-pacotes.md).

## Publicar

No GitHub: **Actions → release → Run workflow** (`.github/workflows/release.yml`), com:

| campo | o que é |
|---|---|
| `tag` | a versão, ex.: `v0.1.0`. Não pode existir: a release marca exatamente a revisão escolhida no formulário |
| `prerelease` | marcada por padrão; desmarque só depois de validar a release de ponta a ponta (Épico 6) |
| `overlay_runner` | `ubuntu-24.04-arm` (ARM64 nativo) ou `ubuntu-24.04` (x86 com emulação, bem mais lento) |
| `fontes` | junta o código-fonte correspondente (`dist/fontes.sh`); obrigatório numa release de verdade |

Pela linha de comando: `gh workflow run release -f tag=v0.1.0`.

## O que o workflow faz

1. **checar**: a tag tem formato `vX.Y.Z` e ainda não existe.
2. **kernel** (x86, compilador cruzado), **overlay**, **extras** (um job por perfil: rocknix, archr, amberelec,
   knulli) e **libmks** (x86, container Debian 13, uns 2 min), em paralelo: cada um roda o mesmo comando de um PC (`./portbench kernel`, `./portbench overlay [perfil]`, `./portbench libmks`,
   com `PORTBENCH_DATA` numa pasta do runner) e confere o resultado com `dist/conferir-build.sh` (kernel ARM64,
   identidade igual à do checkout, `licencas/` presente, todo binário ELF aarch64).
3. **empacotar**: junta tudo num `comum/`, confere de novo, roda `dist/empacotar.sh` e `dist/fontes.sh`, confere o
   `SHA256SUMS` e recusa um manifesto com pacote de teste.
4. **publicar**: atestado de procedência (só em repositório público), release criada como **rascunho**, todos os
   arquivos enviados e só então publicada. Se qualquer job anterior falhar, este nem começa: não existe release
   pela metade.

Os builds levam o tempo de sempre: o kernel uns 20 min, o overlay comum e cada extra de 20 min a 1 h no runner ARM64
(várias horas emulado). O limite de cada job é 5 h.

## Refazer e corrigir

* **Falhou no meio:** rode de novo com a **mesma tag** (como nada foi publicado, a tag continua livre). Pelo GitHub,
  "Re-run failed jobs" reaproveita os jobs que passaram.
* **Correção depois de publicada:** nunca troque arquivos de uma release publicada (quem já baixou confere o hash).
  Corrija no repositório e publique uma tag nova (`v0.1.1`). Os componentes que não mudaram saem com a mesma
  identidade, e o portbench não os baixa de novo.
* **Release com problema:** marque-a como pré-release ou apague-a pelo GitHub; a tag nova é que vale.
* **Medir e testar o fluxo:** publique primeiro uma pré-release (`v0.1.0-teste1`) e confira tamanho e duração dos
  jobs na aba Actions.

## Validar antes da versão estável

1. **Testes de falha** (sem rede, root ou VM): `python3 tests/test_componentes.py`. Cobre download interrompido,
   cancelado e morto em cada passo da troca, hash errado, versão e formato incompatíveis, pacote malicioso, falta de
   espaço, atualização independente e uso sem rede.
2. **Cada perfil numa VM de verdade**, com os pacotes da pré-release:
   ```bash
   ./portbench baixar tudo                  # da release
   ./portbench provision <vm>               # pede o sudo
   dist/validar-vm.py <vm>... --foto /tmp/fotos
   ```
   O `validar-vm.py` liga, espera o SSH, abre o `love-teste`, confere a GPU (virgl) e o controle, fecha e desliga. Ele
   mostra com quais versões a VM rodou. A VM precisa ter o PortMaster: `./portbench portmaster <vm>` no AmberELEC e no
   KNULLI; no dArkOS, o instalador dele (`docs/darkos.md`); no ROCKNIX, abrir o PortMaster uma vez (`docs/rocknix.md`).
   O muOS e o Arch R já o trazem pronto.
3. **Fedora limpo**: `./portbench setup` num Fedora sem compiladores, e uma VM criada do zero.

## Repositório público só de releases

Enquanto o código for privado, as releases saem num repositório público separado,
[`FerreiraTechLab/portbench-releases`](https://github.com/FerreiraTechLab/portbench-releases), e o workflow roda **nele**: lá o runner ARM64 é gratuito, o atestado de
procedência funciona e os usuários baixam sem precisar de acesso ao código. O código que vai nas releases já é público
de qualquer forma (as fontes levam `kernel/` e `overlay/`).

Para montar, uma vez:

1. Criar o repositório público (feito).
2. Criar um token *fine-grained*, com a organização `FerreiraTechLab` como dona do recurso (*Resource owner*; ela pode
   precisar aprovar o token), com acesso **só de leitura** (Contents: read) **só ao repositório do código**
   (`FerreiraTechLab/portbench`), e guardá-lo no repositório de releases como segredo `PORTBENCH_SRC_TOKEN`
   (Settings → Secrets and variables → Actions).
3. Copiar `.github/workflows/release.yml` deste repositório para o mesmo caminho no de releases. Ao mudar o workflow
   aqui, copiar de novo.

Ao rodar no repositório de releases, o campo `ref` diz qual revisão do código compilar (padrão: `main`); o
manifesto e as notas da release registram o commit exato. A tag e a release ficam no repositório de releases.

Os segredos de um repositório público não ficam expostos: o workflow só roda por disparo manual de quem tem escrita
no repositório, nunca por pull request de fora.

O portbench (Épico 3) vai procurar as releases nesse repositório.
