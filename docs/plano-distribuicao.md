# Plano de distribuição do kernel e dos overlays

O portbench deve permitir que um usuário do Fedora instale as dependências da bancada, baixe os componentes prontos e crie uma VM sem instalar ferramentas de compilação. Builds locais continuam disponíveis para desenvolvimento. As imagens oficiais dos CFWs seguem o fluxo de seleção já usado na criação de VMs.

## Épico 1  Empacotamento e compatibilidade

- [x] Definir pacotes separados para o `Image-virt` com `Image-virt.id`, o overlay comum com `opt/portbench-mesa` e os extras de ROCKNIX, Arch R, AmberELEC e KNULLI. Ler os parâmetros dos extras de `OVERLAY_EXTRA`. (Feito: [formato-pacotes.md](formato-pacotes.md).)
- [x] Criar um script de empacotamento que use uma área de build isolada e inclua somente os arquivos de cada componente. Preservar permissões e links simbólicos com tar. Manter a chave SSH e os dados de VMs fora da distribuição. (Feito: `dist/empacotar.sh`.)
- [x] Definir um manifesto versionado com tag, arquitetura ARM64 do convidado, identificador de cada componente, requisitos de compatibilidade, nome do pacote, tamanho e SHA-256. Reutilizar a identidade existente do kernel (`kernel/id.sh`) e definir identidades para o overlay comum e os extras do mesmo jeito: um hash dos insumos de build de cada um (scripts de `overlay/` e versões fixadas), no modelo de `lib/provision-id.sh`. Assim, "compatível com o checkout" é comparar dois hashes. (Feito: `overlay/id.sh`, gravado pelo build em `overlay/.id` e `overlay/<destino>/.id`; manifesto em [formato-pacotes.md](formato-pacotes.md).)
- [x] Definir o comportamento quando o checkout não tem release correspondente (ex.: `main` entre duas releases, com um id que não foi publicado): oferecer a release mais nova com um aviso, como o aviso de kernel desatualizado de hoje, ou indicar o build local. (Decidido: as duas coisas. `portbench baixar` recusa e indica `--mais-nova` ou o build local (`portbench kernel`/`overlay`); com `--mais-nova`, instala a release mais nova com aviso e o componente aparece como desatualizado. A GUI oferece a mais nova no primeiro uso e em **Nova VM**, com a nota "feita de outra revisão do portbench", e tem o interruptor **Aceitar a release mais nova** em **Componentes da VM**. Implementado em `lib/componentes.py` e `gui/portbench_gui.py`.)
- [x] Fixar as versões das fontes e imagens de build usadas na publicação e registrar sua procedência. (Feito para as fontes: imagens base por digest e apt no `snapshot.debian.org` em `overlay/imagens.conf`; SHA-256 dos tarballs do Mesa e do SDL em `overlay/fontes.sha256`. Licenças: registro no build, fontes na release e `LICENSE` GPL-2.0-only.) Conferir avisos de licença e disponibilizar o código-fonte correspondente, incluindo configuração e patches, conforme aplicável a cada pacote.
- [x] Gerar no próprio build a lista dos pacotes Debian que entram em cada overlay (Mesa, SDL, libdrm, GStreamer...), com as versões, e anexar à release as fontes correspondentes (`.dsc` e arquivos de fonte), junto com o `virt.config` e os patches do kernel (GPL). Fazer isso de forma automática, não à mão. (Feito: `overlay/licencas.sh` no build e `dist/fontes.sh` na release. O portbench é GPL-2.0-only.)

**Aceite.** Cada pacote pode ser extraído isoladamente, o manifesto permite selecionar a versão compatível com o checkout e a lista de arquivos corresponde ao componente anunciado.

## Épico 2 Build e publicação no GitHub

- [x] Criar um workflow manual que reutilize os scripts de `kernel/` e `overlay/`. Executar o kernel, o overlay comum e os extras em jobs separados. Compilar os overlays nos runners ARM64 do GitHub (`ubuntu-24.04-arm`, gratuitos para repositório público), nativos e sem `qemu-user-static`; o kernel pode seguir no x86 com compilador cruzado.
- [x] Conferir os arquivos esperados, a arquitetura dos binários e os hashes antes de reunir os pacotes, o manifesto e os materiais de licença.
- [x] Gerar atestados de procedência dos pacotes (`actions/attest-build-provenance`). O SHA-256 do manifesto vem do mesmo lugar que o pacote: protege contra download corrompido, não contra uma release adulterada. Com o atestado, a origem pode ser conferida com `gh attestation verify`.
- [x] Publicar uma pré-release de teste e medir tamanho e duração dos builds. Configurar a publicação estável por tag depois da validação de ponta a ponta. Publicar a release somente quando todos os pacotes e o manifesto estiverem disponíveis.
- [x] Registrar como executar novamente um build e como publicar uma correção com uma nova versão.

(Feito: `.github/workflows/release.yml`, `dist/conferir-build.sh` e [release.md](release.md). O atestado só roda em repositório público. A pré-release `v0.1.0-teste1` saiu em 28 min: kernel 12–21 min, cada overlay até 4 min no runner ARM64, pacotes 76 MB e fontes ~490 MB; hashes e atestado conferidos. Falta a publicação estável.)

**Aceite.** Uma tag identifica a revisão usada para produzir todos os arquivos publicados, e a falha de um job impede a publicação de uma release incompleta.

## Épico 3 Instalação e atualização pela CLI

- [x] Implementar comandos de consulta, instalação e atualização de componentes. Permitir operar sobre o kernel, o overlay comum e os extras selecionados em uma biblioteca de VMs. Expor versões, tamanhos e disponibilidade em JSON para a GUI.
- [x] Resolver a versão compatível antes do download. Reutilizar os componentes compatíveis de outras bibliotecas quando disponíveis e baixar somente os que faltam ou foram selecionados para atualização.
- [x] Baixar sem `sudo` para uma área temporária, conferir tamanho e SHA-256 (e o atestado, quando o `gh` estiver disponível) e validar a estrutura do pacote antes de instalar. Preservar links válidos e impedir que a extração escreva fora da área de preparação.
- [x] Serializar alterações na mesma biblioteca e ativar cada componente após validação completa. Preservar a instalação anterior em caso de download interrompido, pacote inválido ou falha ao gravar. Atualizar um extra sem substituir o overlay comum ou os outros extras.
- [x] Integrar a instalação à organização atual de `comum/`, à cópia entre bibliotecas e ao cache com `comum.tar` de discos exFAT e NTFS. Reconhecer componentes de instalações existentes e builds locais.
- [x] Fazer `./portbench setup` instalar as dependências do Fedora e baixar o kernel e o overlay comum. Usar `sudo` na etapa de pacotes do Fedora. Atualizar `help` e manter `setup --build`, `kernel` e `overlay` para builds locais.

(Feito: `lib/componentes.py`, `portbench componentes` e `portbench baixar`, testados com uma release local. Atestado no download: ainda não. Falta validar com uma release publicada, num Fedora limpo.)

**Aceite.** Em um Fedora limpo, o setup deixa o kernel e o overlay comum prontos sem compiladores. Atualizar apenas o kernel ou apenas um overlay funciona com a mesma CLI, inclusive ao repetir uma operação que falhou.

## Épico 4 Aplicação de overlays às VMs existentes

Já existe a base: o `provision` grava em `<pasta da VM>/provision.id` a versão dos arquivos do repositório que instalou (`lib/provision-id.sh`), o `portbench json` compara (`provision_current`: em dia, desatualizada ou desconhecida) e a interface avisa "Atualizar a VM". O `provision` recusa rodar com a VM ligada.

- [x] Estender o mesmo registro com as identidades do overlay comum e do extra do perfil aplicadas no último provisionamento bem-sucedido, em vez de criar um segundo mecanismo.
- [x] Incluir a comparação no estado JSON da bancada. Para VMs antigas sem esse registro, indicar versão desconhecida e permitir o provisionamento pelo fluxo existente. (Feito: `provision_current` para os arquivos do repositório e `overlays`/`overlay_pending` para os overlays.)
- [x] Usar `provision` para aplicar a atualização com a VM desligada (a recusa com a VM ligada já existe). Validar a sincronização do overlay selecionado para a biblioteca da VM antes do provisionamento e gravar as versões aplicadas depois do sucesso.
- [x] Indicar que um kernel instalado será usado no próximo boot. Para overlays, indicar quando ainda é preciso aplicar a atualização à VM.

(Feito: a comparação é entre o disco da VM e o `comum/` da pasta dela; o aviso aparece na interface, no `portbench baixar` e no `agente estado` (`overlay_pendente`). Um overlay local sem identidade não gera pendência. Falta validar com um `provision` de verdade, que pede o sudo.)

**Aceite.** A interface distingue os componentes já baixados daqueles ainda pendentes em cada disco. Aplicar um overlay preserva os jogos e as configurações do usuário.

## Épico 5 — Primeiro uso e configurações na interface GTK

- [x] Trocar as ações de compilação no primeiro uso e em **Nova VM** por **Baixar componentes**. Quando o perfil exigir um extra, incluí-lo no download antes da criação.
- [x] Adicionar **Configurações → Componentes da VM** com seleção da biblioteca, versões instaladas e disponíveis, tamanhos e ações independentes **Atualizar kernel** e **Atualizar overlays**. Permitir escolher os extras por perfil.
- [x] Reutilizar os trabalhos em segundo plano e o diálogo de progresso da GUI. Mostrar falhas de rede ou validação e permitir nova tentativa. Quando faltarem dependências para abrir a própria GUI, documentar a entrada pelo `./portbench setup`.
- [x] Exibir **Aplicar atualização à VM** quando o provisionamento estiver pendente, usando a ação existente e indicando que a VM precisa estar desligada. (Feito: aviso "Atualizar a VM" no topo e a ação no menu ⋮, com texto próprio quando a causa é o overlay.)

(Feito: janela **Componentes da VM** no menu ☰, download na **Nova VM** e "Tentar de novo" no progresso. Compilar só é oferecido na Nova VM quando não há o que baixar. Testado na interface com a pré-release `v0.1.0-teste1`; falta criar uma VM de ponta a ponta, que pede o sudo.)

**Aceite.** Depois de instalar as dependências do Fedora, o usuário consegue preparar os componentes, criar uma VM e atualizar kernel ou overlays pela GUI, com indicação da biblioteca afetada.

## Épico 6 Validação e documentação da primeira release

- [x] Começar com muOS para validar o overlay comum e KNULLI para validar um extra. Conferir boot e abertura e fechamento do `love-teste` pelo agente. Validar os demais perfis antes da publicação estável.
- [x] Exercitar instalação limpa sem compiladores, biblioteca já existente, cartucho exFAT ou NTFS, uso sem rede com componentes locais compatíveis e atualização independente de kernel e overlays.
- [x] Simular interrupção do download, hash incorreto, versão incompatível e falha no provisionamento. Conferir a versão efetivamente instalada ou aplicada depois de cada falha e nova tentativa.
- [x] Atualizar o README com primeiro uso, escolha de perfil, atualização pela CLI e pela GUI, aplicação de overlays e opção de build local.

(Feito: `setup` num Fedora 45 limpo em container, 36 s e sem compiladores; discos exFAT e NTFS; `tests/test_componentes.py`; `provision` que falha na criação e na atualização. Para as VMs: `dist/validar-vm.py`. Os seis perfis passam no roteiro com os componentes das pré-releases aplicados ao disco: muOS, KNULLI e Arch R com a `v0.1.0-teste1`; dArkOS, ROCKNIX e AmberELEC com a `v0.1.0-teste2` (2026-12-11). Falta criar uma VM do zero com a release.)

**Aceite.** A release estável tem pacotes para os seis perfis e o fluxo foi validado desde o download em um Fedora limpo até a execução de um port.

## Ordem de entrega

1. Definir o formato dos pacotes, as identidades dos overlays e o manifesto e gerar uma pré-release manual.
2. Validar o download e a instalação pela CLI com muOS e KNULLI e, junto, estender o `provision.id` com os overlays aplicados (a base do Épico 4 já existe; fechá-la antes da interface evita retrabalho no Épico 5).
3. Integrar o primeiro uso e o modal de configuração.
4. Validar os demais perfis, atualizar a documentação e habilitar a publicação estável por tag.
