# Pacotes Linux do portbench

Os pacotes levam o código da bancada, os perfis e o exemplo `love-teste`. O setup busca o kernel e os overlays
nas releases de componentes. As imagens dos CFWs e as VMs ficam nas bibliotecas do usuário.

| Formato | Para quem | Como abrir |
|---|---|---|
| RPM (`noarch`) | Fedora | Instale com `sudo dnf install ./portbench-<versão>.noarch.rpm` usando o nome completo do arquivo. Abra **portbench** no menu ou rode `portbench setup --gui` para baixar os componentes. |
| DEB (`all`, experimental) | Debian e Ubuntu | Instale com `sudo apt install ./portbench_<versão>_all.deb`. Rode `portbench setup --gui` para baixar os componentes ou `portbench help` para usar a CLI. A tela embutida da interface principal ainda exige `libmks` e uma compilação do QEMU com suporte a D-Bus e virgl no hospedeiro. |
| AppImage do setup (`x86_64`) | Primeiro uso no Fedora | Dê permissão de execução e abra `./portbench-setup-<versão>-x86_64.AppImage`. O sistema pode pedir autorização para instalar GTK4 e PyGObject antes de abrir o assistente. |

A AppImage guarda uma cópia versionada em `${XDG_DATA_HOME:-$HOME/.local/share}/portbench-app/`. O atalho da
bancada e o provisionamento usam essa cópia depois que a imagem é fechada. Para remover a AppImage instalada,
remova os atalhos gerados e as cópias dessa pasta. As VMs e os componentes ficam na biblioteca de VMs. Onde a
montagem FUSE estiver indisponível, abra com `APPIMAGE_EXTRACT_AND_RUN=1 ./portbench-setup-<versão>-x86_64.AppImage`.
[Como executar AppImages](https://docs.appimage.org/user-guide/run-appimages.html)

## Gerar os pacotes

```bash
dist/linux/empacotar.sh deb 0.1.0~teste1
dist/linux/empacotar.sh rpm 0.1.0~teste1
APPIMAGETOOL=/caminho/appimagetool dist/linux/empacotar.sh appimage 0.1.0~teste1
```

A saída padrão é `build/pacotes-linux/`. O DEB usa `dpkg-deb`, o RPM usa `rpmbuild` no Fedora e a AppImage usa
`appimagetool`. Para conferir o conteúdo antes de empacotar, use o formato `appdir`. O build da AppImage também
aceita `ARCH=aarch64` e o runtime correspondente. [Formato AppDir](https://docs.appimage.org/reference/appdir.html)

## Publicar uma versão

As versões do app saem no repositório público
[`FerreiraTechLab/portbench-user`](https://github.com/FerreiraTechLab/portbench-user/releases), pelo workflow
`app-release` (`.github/workflows/app-release.yml`, copiado para o mesmo caminho no `portbench-user`). Ele busca o
código deste repositório com o segredo `PORTBENCH_SRC_TOKEN` (token só de leitura, como o do `portbench-releases`),
gera o RPM, o DEB e a AppImage, confere os hashes e publica a release com o `SHA256SUMS`, primeiro como rascunho:

```bash
gh workflow run app-release -R FerreiraTechLab/portbench-user -f tag=v0.1.0 -f prerelease=true
```

A tag vira a versão dos pacotes (`v0.1.0` → `0.1.0`, `v0.1.0-beta1` → `0.1.0~beta1`). O pacote sai da revisão do
campo `ref` (padrão: `main`): envie as mudanças antes. O site (`portbench-web`) lê as releases desse repositório no
navegador, então uma versão publicada aparece na página de downloads sem deploy do site.

O workflow manual **Pacotes Linux** gera os três arquivos e `SHA256SUMS` como artefatos do GitHub Actions. Antes
de publicar uma versão estável, valide a instalação do RPM e a AppImage num Fedora limpo. Para o DEB, valide as
dependências e o ciclo de criação e boot numa instalação Debian ou Ubuntu, incluindo a tela da VM.
