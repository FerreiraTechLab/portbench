# Plano de distribuição do kernel e dos overlays

O portbench deve permitir que um usuário do Fedora instale as dependências da bancada, baixe os componentes prontos e crie uma VM sem instalar ferramentas de compilação. Builds locais continuam disponíveis para desenvolvimento. As imagens oficiais dos CFWs seguem o fluxo de seleção já usado na criação de VMs.

## Épico 1  Empacotamento e compatibilidade

- [ ] Definir pacotes separados para o `Image-virt` com `Image-virt.id`, o overlay comum com `opt/portbench-mesa` e os extras de ROCKNIX, Arch R, AmberELEC e KNULLI. Ler os parâmetros dos extras de `OVERLAY_EXTRA`.
- [ ] Criar um script de empacotamento que use uma área de build isolada e inclua somente os arquivos de cada componente. Preservar permissões e links simbólicos com tar. Manter a chave SSH e os dados de VMs fora da distribuição.
- [ ] Definir um manifesto versionado com tag, arquitetura ARM64 do convidado, identificador de cada componente, requisitos de compatibilidade, nome do pacote, tamanho e SHA-256. Reutilizar a identidade existente do kernel e definir identidades para o overlay comum e os extras a partir dos insumos de build de cada um.
- [ ] Fixar as versões das fontes e imagens de build usadas na publicação e registrar sua procedência. Conferir avisos de licença e disponibilizar o código-fonte correspondente, incluindo configuração e patches, conforme aplicável a cada pacote.

**Aceite.** Cada pacote pode ser extraído isoladamente, o manifesto permite selecionar a versão compatível com o checkout e a lista de arquivos corresponde ao componente anunciado.

## Épico 2 Build e publicação no GitHub

- [ ] Criar um workflow manual que reutilize os scripts de `kernel/` e `overlay/`. Executar o kernel, o overlay comum e os extras em jobs separados. Avaliar um runner Linux ARM64 para os builds de overlay em contêiner.
- [ ] Conferir os arquivos esperados, a arquitetura dos binários e os hashes antes de reunir os pacotes, o manifesto e os materiais de licença.
- [ ] Publicar uma pré-release de teste e medir tamanho e duração dos builds. Configurar a publicação estável por tag depois da validação de ponta a ponta. Publicar a release somente quando todos os pacotes e o manifesto estiverem disponíveis.
- [ ] Registrar como executar novamente um build e como publicar uma correção com uma nova versão.

**Aceite.** Uma tag identifica a revisão usada para produzir todos os arquivos publicados, e a falha de um job impede a publicação de uma release incompleta.

## Épico 3 Instalação e atualização pela CLI

- [ ] Implementar comandos de consulta, instalação e atualização de componentes. Permitir operar sobre o kernel, o overlay comum e os extras selecionados em uma biblioteca de VMs. Expor versões, tamanhos e disponibilidade em JSON para a GUI.
- [ ] Resolver a versão compatível antes do download. Reutilizar os componentes compatíveis de outras bibliotecas quando disponíveis e baixar somente os que faltam ou foram selecionados para atualização.
- [ ] Baixar sem `sudo` para uma área temporária, conferir tamanho e SHA-256 e validar a estrutura do pacote antes de instalar. Preservar links válidos e impedir que a extração escreva fora da área de preparação.
- [ ] Serializar alterações na mesma biblioteca e ativar cada componente após validação completa. Preservar a instalação anterior em caso de download interrompido, pacote inválido ou falha ao gravar. Atualizar um extra sem substituir o overlay comum ou os outros extras.
- [ ] Integrar a instalação à organização atual de `comum/`, à cópia entre bibliotecas e ao cache com `comum.tar` de discos exFAT e NTFS. Reconhecer componentes de instalações existentes e builds locais.
- [ ] Fazer `./portbench setup` instalar as dependências do Fedora e baixar o kernel e o overlay comum. Usar `sudo` na etapa de pacotes do Fedora. Atualizar `help` e manter `setup --build`, `kernel` e `overlay` para builds locais.

**Aceite.** Em um Fedora limpo, o setup deixa o kernel e o overlay comum prontos sem compiladores. Atualizar apenas o kernel ou apenas um overlay funciona com a mesma CLI, inclusive ao repetir uma operação que falhou.

## Épico 4 Aplicação de overlays às VMs existentes

- [ ] Registrar quais versões do overlay comum e do extra do perfil foram aplicadas no último provisionamento bem-sucedido.
- [ ] Incluir a comparação no estado JSON da bancada. Para VMs antigas sem esse registro, indicar versão desconhecida e permitir o provisionamento pelo fluxo existente.
- [ ] Usar `provision` para aplicar a atualização com a VM desligada. Validar a sincronização do overlay selecionado para a biblioteca da VM antes do provisionamento e gravar as versões aplicadas depois do sucesso.
- [ ] Indicar que um kernel instalado será usado no próximo boot. Para overlays, indicar quando ainda é preciso aplicar a atualização à VM.

**Aceite.** A interface distingue os componentes já baixados daqueles ainda pendentes em cada disco. Aplicar um overlay preserva os jogos e as configurações do usuário.

## Épico 5 — Primeiro uso e configurações na interface GTK

- [ ] Trocar as ações de compilação no primeiro uso e em **Nova VM** por **Baixar componentes**. Quando o perfil exigir um extra, incluí-lo no download antes da criação.
- [ ] Adicionar **Configurações → Componentes da VM** com seleção da biblioteca, versões instaladas e disponíveis, tamanhos e ações independentes **Atualizar kernel** e **Atualizar overlays**. Permitir escolher os extras por perfil.
- [ ] Reutilizar os trabalhos em segundo plano e o diálogo de progresso da GUI. Mostrar falhas de rede ou validação e permitir nova tentativa. Quando faltarem dependências para abrir a própria GUI, documentar a entrada pelo `./portbench setup`.
- [ ] Exibir **Aplicar atualização à VM** quando o provisionamento estiver pendente, usando a ação existente e indicando que a VM precisa estar desligada.

**Aceite.** Depois de instalar as dependências do Fedora, o usuário consegue preparar os componentes, criar uma VM e atualizar kernel ou overlays pela GUI, com indicação da biblioteca afetada.

## Épico 6 Validação e documentação da primeira release

- [ ] Começar com muOS para validar o overlay comum e KNULLI para validar um extra. Conferir boot e abertura e fechamento do `love-teste` pelo agente. Validar os demais perfis antes da publicação estável.
- [ ] Exercitar instalação limpa sem compiladores, biblioteca já existente, cartucho exFAT ou NTFS, uso sem rede com componentes locais compatíveis e atualização independente de kernel e overlays.
- [ ] Simular interrupção do download, hash incorreto, versão incompatível e falha no provisionamento. Conferir a versão efetivamente instalada ou aplicada depois de cada falha e nova tentativa.
- [ ] Atualizar o README com primeiro uso, escolha de perfil, atualização pela CLI e pela GUI, aplicação de overlays e opção de build local.

**Aceite.** A release estável tem pacotes para os seis perfis e o fluxo foi validado desde o download em um Fedora limpo até a execução de um port.

## Ordem de entrega

1. Definir o formato dos pacotes e do manifesto e gerar uma pré-release manual.
2. Validar o download e a instalação pela CLI com muOS e KNULLI.
3. Registrar os overlays aplicados e integrar o primeiro uso e o modal de configuração.
4. Validar os demais perfis, atualizar a documentação e habilitar a publicação estável por tag.
