# Cadastro de redes virtuais

O E02 entrega a biblioteca interna [lib/redes.py](../lib/redes.py). O [boot integrado](roteador-virtual.md#boot-e-administração-e04) consulta o cadastro. A [CLI e o agente](redes.md) compartilham os contratos do E05. A tela Redes do E06 usa esses contratos em `portbench json --redes`.

## Arquivos e identidade

O arquivo por usuário fica em `$XDG_CONFIG_HOME/portbench/redes.json`, com padrão em `~/.config/portbench/redes.json`. A ausência do arquivo equivale a um cadastro vazio. Ler o plano de uma VM antiga não cria arquivos. O primeiro vínculo explícito grava um UUID em `rede.id` na pasta da VM. O arquivo acompanha o disco no comando mover, sem alterar vm.conf.

O inventário vem de `portbench json`. A seleção aceita nome, nome@pc, nome@cartucho e nome@pasta. O nome sozinho precisa ser único. Uma vez selecionada a VM, a busca de vínculos usa o UUID. A pasta registrada é a última conhecida no momento da gravação. A consulta situacao informa separadamente a pasta atual.

- Uma biblioteca ausente deixa o vínculo indisponível. A reserva permanece até a reconexão ou exclusão confirmada.
- Uma VM nova com o mesmo caminho não herda a identidade anterior. Duas cópias visíveis com o mesmo UUID geram erro para evitar uso da reserva errada.
- Ao desconectar, a identidade permanece na pasta. O vínculo, o IP e a MAC reservados são liberados. Uma troca direta entre redes preserva a MAC e aloca outro IP.
- O fluxo de apagar guarda a identidade antes da exclusão e chama confirmar_exclusao somente após o sucesso. Se uma pasta cadastrada perder o marcador, o boot avisa da divergência para evitar uma saída acidental pelo NAT.

## Exemplo da versão 1

```json
{
  "versao": 1,
  "redes": [
    {
      "id": "02a8dcf1798a43248ea36a469e961eef",
      "nome": "casa",
      "cenario": "domestica",
      "subrede": "192.168.50.0/24",
      "dhcp": {"inicio": "192.168.50.15", "fim": "192.168.50.30"},
      "vinculos": [
        {
          "id": "ef46ca4ff34d4587a1ad33757e2e0d44",
          "nome": "muos",
          "biblioteca": "/exemplo/biblioteca",
          "mac": "52:54:00:01:02:03",
          "ipv4": "192.168.50.15",
          "ssh_porta": 2222
        }
      ]
    }
  ]
}
```

A versão inicial usa sub-redes privadas IPv4 /24. A escolha automática começa em 192.168.50.0/24 e avança até 192.168.255.0/24. Também é possível informar uma /24 privada explicitamente. O gateway usa o endereço .2, o DNS virtual usa .3 e as reservas começam na faixa .15 a .30. A faixa é editável e admite até 16 IPs consecutivos entre .4 e .254. O serviço DHCP aplica as reservas por vínculo.

Os nomes têm de 1 a 32 letras minúsculas ASCII, números ou hífens e começam por letra ou número. A porta SSH pode ser nula. O cadastro recusa sobreposição entre redes cadastradas, portas ou MACs repetidas, IP duplicado na mesma rede e mais de um vínculo por VM. Homônimas que dividem uma porta SSH não podem ser vinculadas simultaneamente. Verificar portas ocupadas por outros processos e colisões com rotas do host na inicialização do backend, quando o estado efetivo é conhecido.

O campo opcional `opcoes` da rede guarda, por exemplo, `{"dns":"auto","isolamento":true,"saida":true}`.
Na ausência desse campo valem os padrões do cenário, mantendo a leitura de cadastros v1 antigos.
A edição verifica a rede parada e valida a faixa e todas as reservas antes da gravação atômica.

## Contrato para os próximos épicos

| Operação interna | Resultado |
|---|---|
| Cadastro.criar e remover | Cadastro de rede e recusa de remoção com vínculos |
| Cadastro.vincular(nome, referencia, inventario) | Lê o inventário com a trava adquirida. O terceiro argumento é uma função sem argumentos. Exige VM desligada. Nome nulo devolve ao NAT individual |
| Cadastro.plano(inventario, referencia) | Retorna o modo nat-individual ou os dados da rede compartilhada. Uma porta alterada exige atualizar o vínculo |
| Cadastro.situacao(inventario) | Lista vínculos com disponibilidade, referência atual e localização |
| ErroRede.resposta() | Objeto com ok falso, codigo_erro estável e erro em português |

A classe Execucao mantém em memória os estados parada → iniciando → ativa → encerrando → parada. Falhas durante início, execução ou encerramento levam a falha, com motivo obrigatório. A partir dela é possível tentar iniciar ou encerrar. A rede aceita medições apenas quando ativa.

Os cenários domestica e visitantes começam com saída permitida e lan-offline com saída bloqueada. A opção saida pode substituir esses padrões. Internet observada aceita verdadeiro, falso e nulo (ainda sem medição válida). Uma mudança de política invalida a medição. Ao parar a rede, volta a valer a política do cenário. Processos, falhas, medições e concessões efetivas não são persistidos no cadastro.

## Concorrência e recuperação

A trava exclusiva em redes.lock cobre leitura, validação e gravação. A substituição de redes.json é atômica, com temporário na mesma pasta. Configuração ilegível, versão desconhecida ou erro de validação impedem a escrita. Cada arquivo é substituído separadamente. Uma interrupção entre a criação de rede.id e a gravação do cadastro pode deixar uma identidade sem vínculo, que continua em NAT individual.

A troca de vínculo usa a mesma trava de pasta de VM que o boot. A tentativa de alteração falha se o portbench já está usando a pasta. O backend encerra ao perder o último cliente e a última reserva de boot.

## Validação

Executar `python3 tests/test_redes.py`. Os testes usam diretórios temporários, inventário simulado e processos concorrentes. Não precisam de root, acesso à rede ou VM.
