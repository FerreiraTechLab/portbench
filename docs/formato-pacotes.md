# Formato dos pacotes da distribuição

Como o kernel e os overlays prontos são empacotados para download (Épico 1 do
[plano de distribuição](plano-distribuicao.md)). Um pacote é instalado na pasta `comum/` de uma pasta das VMs, no
mesmo lugar onde `portbench kernel` e `portbench overlay` gravam hoje: quem baixa e quem compila chega ao mesmo
resultado.

## Componentes

| Componente | Conteúdo (relativo a `comum/`) | Identidade | Comprimido | Quem usa |
|---|---|---|---|---|
| `kernel` | `Image-virt`, `Image-virt.id` | `kernel/id.sh` | ~12 MB | todos os perfis |
| `overlay` | `overlay/opt/`, `overlay/usr/`, `overlay/.id` | `overlay/id.sh` | ~44 MB | todos os perfis |
| `extra-<destino>` | `overlay/<destino>/` (com `.id`) | `overlay/id.sh <perfil>` | 4–6 MB cada | o perfil cujo `OVERLAY_EXTRA` começa por `<destino>` |
| `libmks` | `libmks/` (`lib/`, `girepository-1.0/`, `licencas/`, `.id`) | `libmks/id.sh` | ~120 KB | a interface, nas distros que não empacotam a `libmks` |

Os extras de hoje, lidos do `OVERLAY_EXTRA` de cada perfil: `rocknix-mesa`, `archr-mesa`, `amber-mesa` e
`knulli-mesa`. O dArkOS e o muOS só usam o overlay comum. O `opt/portbench-mesa` (Mesa com GLES 1 do dArkOS) faz
parte do comum, porque o `overlay/build.sh` o compila junto.

**A `libmks` é do PC, não da VM.** É a tela embutida da interface (binário x86-64), compilada no Debian 13 para as
distros que não a empacotam ([plano-distros.md](plano-distros.md), Épico 3). Fica sempre em `comum/` da pasta do PC
(`~/.local/share/portbench/comum/libmks`), nunca numa pasta das VMs do pendrive. Por isso fica fora do `tudo` e do
`portbench componentes`: quem a baixa é o setup (`portbench libmks baixar`), e quem a compila é `portbench libmks`.
A interface só a usa quando o sistema não tem a sua (`gui/libmks_local.py`).

**Ficam fora de qualquer pacote:** `comum/ssh/` (a chave da bancada, gerada em cada PC), `comum.tar` (o cache das
pastas exFAT/NTFS) e tudo o que é de uma VM (`disco.qcow2`, `imagem.img`, `vm.conf`, initramfs extraído).

## Identidade

A identidade é um hash curto dos **insumos** do build, não do resultado. Dois builds dos mesmos insumos têm a mesma
identidade, e "este pacote serve para o meu checkout" vira comparar dois textos.

* **kernel**: `kernel/id.sh` (versão, opções do `virt.config` e patches). O build grava em `comum/Image-virt.id`.
* **overlay comum**: `overlay/id.sh`, que cobre `build.sh`, `inner.sh`, `mesa.sh`, `inner-mesa.sh` e `src/`. O
  build grava em `comum/overlay/.id`.
* **libmks**: `libmks/id.sh`, que cobre `libmks/versao.conf` (versão, URL e SHA-256 do tarball, imagem amd64 do
  Debian 13 fixada por digest, data do snapshot do apt), `build.sh`, `inner.sh` e `overlay/apt-snapshot.sh`. O build
  grava em `comum/libmks/.id`.
* **extra**: `overlay/id.sh <perfil>`, que cobre o valor de `OVERLAY_EXTRA` (destino, versão do Mesa, prefixo,
  plataformas, base, glvnd, SDL, commit) e os scripts `mesa.sh` e `inner-mesa.sh`. O resto do `profile.conf` não
  entra: mudar um caminho de ports não pede um Mesa novo. O build grava em `comum/overlay/<destino>/.id`.

Um componente sem o arquivo de identidade foi compilado antes deste registro. Ele continua valendo, mas o portbench
o trata como **build local de versão desconhecida**: usa, não o substitui sem pedir e avisa que pode estar
desatualizado.

As imagens base do container estão fixadas por digest em `overlay/imagens.conf` (variante arm64 de
`debian:trixie` e `debian:bookworm`), e o digest entra na identidade: o comum usa o do trixie; um extra, o da base
do seu `OVERLAY_EXTRA`.

O `apt-get install` dentro do container também está fixado: `overlay/apt-snapshot.sh` aponta o apt para o
`snapshot.debian.org` na data de `DEBIAN_SNAPSHOT` (`overlay/imagens.conf`), a mesma de onde as imagens foram geradas.
A data e o script entram na identidade. Os outros downloads do build têm versão fixa: os tarballs do Mesa e do SDL
pela versão, e os patches do SDL do KNULLI pelo commit.

Os tarballs do Mesa e do SDL são conferidos pelo SHA-256 logo depois do download (`overlay/conferir.sh`, com os
valores de `overlay/fontes.sha256`, que também entram na identidade). Os do Mesa são os oficiais, das notas de versão.
O SDL não publica hash, então os dele foram calculados dos tarballs da release. Uma versão nova precisa da sua linha
em `fontes.sha256`, ou o build para.

Os patches do SDL do KNULLI também estão em `fontes.sha256`, como `knulli-sdl2-<commit>/<patch>`: a lista vem dali, e
cada patch é conferido pelo SHA-256. O build não consulta a API do GitHub, que limita as consultas sem login por IP; no
CI, os runners dividem IPs e a listagem falhava com 429. Trocar o commit no `OVERLAY_EXTRA` do perfil pede as linhas do
commit novo.

## Arquivo do pacote

* Nome: `portbench-<componente>-<identidade>.tar.zst`, ex.: `portbench-kernel-3f9a1c0b2e4d.tar.zst`,
  `portbench-extra-knulli-mesa-1c094cf54338.tar.zst`.
* Formato: tar (POSIX/pax) comprimido com zstd (`zstd` já é dependência do `portbench setup`).
* Caminhos **relativos a `comum/`** (`Image-virt`, `overlay/usr/lib/...`), sem `/` no começo e sem `..`. Assim um
  pacote é extraído direto numa área de preparação ao lado de `comum/` e movido para o lugar.
* Dono `0:0`, permissões preservadas (os binários e scripts de `opt/studio` são executáveis) e links simbólicos
  guardados como links (as `.so` do overlay dependem deles). Links que apontem para fora do próprio pacote são
  recusados ao empacotar e ao instalar.
* Cada pacote tem só os arquivos do seu componente: o do overlay comum não traz nenhum extra, e vice-versa. Atualizar
  um extra nunca toca no comum nem nos outros extras.

## Manifesto

As releases ficam num repositório público só para elas (o código é privado): ver [release.md](release.md).

Cada release traz um `manifest.json` com todos os pacotes:

```json
{
  "format": 1,
  "tag": "v0.1.0",
  "commit": "c5ce4810fb0ba6f1b58e4548ae59cba8129c3667",
  "guest_arch": "aarch64",
  "components": [
    {
      "type": "kernel",
      "name": "kernel",
      "id": "3f9a1c0b2e4d",
      "file": "portbench-kernel-3f9a1c0b2e4d.tar.zst",
      "size": 13002752,
      "unpacked_size": 41587213,
      "sha256": "…",
      "kernel_version": "6.12.x"
    },
    {
      "type": "overlay",
      "name": "overlay",
      "id": "f923fb7ad0bc",
      "file": "portbench-overlay-f923fb7ad0bc.tar.zst",
      "size": 46557184,
      "unpacked_size": 213909504,
      "sha256": "…",
      "requires": { "glibc_min": "2.41" }
    },
    {
      "type": "extra",
      "name": "knulli-mesa",
      "id": "1c094cf54338",
      "profiles": ["knulli"],
      "file": "portbench-extra-knulli-mesa-1c094cf54338.tar.zst",
      "size": 6291456,
      "unpacked_size": 26214400,
      "sha256": "…",
      "requires": { "glibc_min": "2.36" }
    }
  ]
}
```

* `format` muda só quando o formato quebra a leitura de quem já existe: o portbench recusa um `format` que não
  conhece, em vez de adivinhar.
* `size` e `sha256` são do arquivo comprimido (conferidos antes de extrair); `unpacked_size` serve para conferir o
  espaço livre na pasta das VMs (um pendrive pode não caber).
* `requires.glibc_min` vem da base do container (trixie 2.41, bookworm 2.36). O `studio-pad` é estático e não
  conta. Hoje todo CFW suportado atende ao que o seu perfil pede; o campo serve para recusar cedo um caso que não
  atenda.
* `arch` (só na `libmks`) é a arquitetura do PC (`x86_64`); `requires.gtk_min` é o GTK 4 da base do build (4.18).
* `profiles` diz quais perfis usam o extra; o portbench também confere pelo `OVERLAY_EXTRA` do checkout.

## Compatibilidade com o checkout

O portbench calcula as identidades do checkout (`kernel/id.sh`, `overlay/id.sh`, `overlay/id.sh <perfil>`) e procura
nos manifestos:

1. **identidade igual**: o pacote serve, é o mesmo que um build local daria;
2. **nenhuma igual** (ex.: `main` entre duas releases): oferece o da release mais nova, com o aviso de que é de antes
   de mudanças no repositório (como o aviso de kernel desatualizado de hoje), ou o build local
   (`portbench kernel`/`overlay`). Nunca troca sozinho um componente que já funciona por um de identidade diferente.

## Empacotar: `dist/empacotar.sh`

```bash
dist/empacotar.sh ~/.local/share/portbench/comum /tmp/release --tag v0.1.0
dist/empacotar.sh <comum> <saída> --so kernel,extra-knulli-mesa     # só alguns componentes
dist/empacotar.sh <comum> <saída> --teste                           # aceita build sem identidade (experimento)
```

* Lê um `comum/` já compilado e grava em `<saída>` os `.tar.zst`, o `manifest.json` e o `SHA256SUMS`.
* Recusa um componente sem identidade gravada, ou com identidade diferente da do checkout (build de antes de mudanças
  no repositório). Com `--teste`, aceita, anuncia a identidade do checkout e marca `"test_build": true` no
  manifesto: serve para experimentar o fluxo, não para uma release.
* Monta tudo numa área temporária: se algo falhar no meio, nada vai para `<saída>`. No fim, confere que cada pacote
  tem só os caminhos do seu componente.
* Reprodutível: tar ordenado, dono 0:0 e a data do último commit nos arquivos. O mesmo conteúdo gera o mesmo
  pacote (o mesmo SHA-256).
* Medido no `comum/` deste PC: kernel 13 MB, overlay comum 45 MB, extras de 4 a 6 MB; ~35 s com zstd -19.

## Licenças e código-fonte

**De onde veio cada arquivo.** No fim de cada build do overlay, `overlay/licencas.sh` (dentro do container) grava em
`overlay/licencas/` (comum), `overlay/opt/portbench-mesa/licencas/` (Mesa do dArkOS) e `overlay/<destino>/licencas/`
(extras):

* `arquivos.tsv`: cada arquivo do overlay, com o pacote do Debian de onde saiu (versão, pacote-fonte e versão da
  fonte) ou o componente compilado aqui (SDL, Mesa, `studio-pad`...);
* `fontes-debian.tsv`: os pacotes-fonte do Debian, uma vez cada, e `snapshot-debian.txt`, a data do snapshot;
* `debian/<pacote>`: o `copyright` de cada pacote do Debian usado; `locais/`: as licenças do Mesa e do SDL.

O `studio-pad` é estático (precisa rodar em CFWs de glibc mais antiga) e leva a glibc (LGPL-2.1) dentro dele. Por isso
tem linhas a mais em `arquivos.tsv`, marcadas "ligado estaticamente", e a glibc entra em `fontes-debian.tsv`. Quem diz
o que entrou é o linker; uma biblioteca nova para o build até ser tratada. O `dist/conferir-build.sh` recusa um
executável estático sem essa declaração.

Um arquivo sem origem conhecida (nem no dpkg, nem na lista do que é compilado aqui) para o build. Os pacotes levam
essa pasta, e o do kernel leva `Image-virt.licenca.txt`. O `dist/empacotar.sh` recusa um overlay sem `licencas/`
(build de antes deste registro), menos com `--teste`.

**Código-fonte correspondente:** `dist/fontes.sh <comum> <saída>`, depois do `empacotar.sh`, grava
`portbench-fontes-<nome>-<id>.tar` para cada componente e os acrescenta ao manifesto (`"sources"`) e ao `SHA256SUMS`:

* **kernel**: o `linux-<versão>.tar.xz` do kernel.org (conferido pelo `sha256sums.asc` dele) e o `kernel/` do
  portbench (`virt.config`, patches, scripts);
* **libmks**: o tarball oficial (LGPL-2.1-or-later, conferido pelo SHA-256 de `libmks/versao.conf`), as licenças
  e a receita (`libmks/`), o bastante para refazer a biblioteca;
* **overlay e extras**: os pacotes-fonte do Debian da lista (`.dsc`, tarball original e diff do Debian), baixados do
  `snapshot.debian.org` na data do build, as licenças e a receita (os scripts de `overlay/`). O Mesa (MIT) e o SDL
  (zlib) ficam referenciados pela versão e pelo SHA-256 de `fontes.sha256`.

São fontes grandes (as do LLVM sozinhas passam de 100 MB): o `fontes.sh` roda só ao preparar uma release.

O portbench é `GPL-2.0-only` (`LICENSE` na raiz). O que é dele e vai nos pacotes (o `studio-pad`, o stub da libz3, o
`50_mesa.json`) aparece assim em `arquivos.tsv`, e o texto da licença vai junto: em `common-licenses/` no overlay, no fim
de `Image-virt.licenca.txt` no kernel e em `LICENSE` nos pacotes de fontes.
