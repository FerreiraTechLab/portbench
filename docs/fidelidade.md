# Fidelidade: o que a VM reproduz e o que não reproduz

O portbench roda o **userland original** do CFW sobre um **kernel e uma pilha gráfica genéricos**.
Isso define o que um teste nele prova e o que não prova.

## Original do CFW

* glibc, libstdc++ (quando for a mais nova), OpenSSL, Python, BusyBox, udev, PipeWire
* scripts de boot e de configuração, incluindo o reset de fábrica
* PortMaster instalado pelo próprio CFW: `control.txt`, `device_info.txt`, `funcs.txt`
* caminhos de diretório, variáveis de ambiente que os ports recebem
* identidade do aparelho (nome, resolução, número de analógicos). A resolução da tela da VM pode ser outra
  (`portbench resolucao`), mas o resto da identidade continua sendo a do aparelho do perfil: um port que escolhe o
  layout pelo nome do aparelho (`device_info.txt`) não vê a mudança
* mapeamento do controle (a linha do gamecontrollerdb do aparelho)

**Um port que funciona na VM acerta caminhos, bibliotecas, dependências e controles do CFW.**

## Substituído

| Camada | No aparelho | Na VM | Consequência |
|---|---|---|---|
| Kernel | BSP antigo (4.9 no H700, 4.4 no RK3326) | 6.12 genérico | syscalls novas (`io_uring`, `statx`…) passam na VM e falham no aparelho |
| GPU | Mali (blob ou Panfrost) | Mesa virgl na GPU do PC | bugs e limites de driver, precisão de shader e extensões diferem |
| SDL | build do CFW (no muOS, só Mali e com patches) | muOS: 2.28.5 oficial com KMSDRM. dArkOS: o SDL do próprio CFW | no muOS, patches do CFW (rotação, scaler) não estão presentes |
| Áudio | placa do aparelho | virtio-snd | dArkOS: o `dmix` não toca no virtio-snd; na VM a saída vai direto para a placa e dois programas não tocam ao mesmo tempo |
| CPU | ARM real | ARM emulado (TCG) num PC x86 | **desempenho não representa o aparelho** |
| Controle | gpio/adc do aparelho | teclado do PC via uinput | só os códigos de evento mudam; quem lê evdev cru (ex.: `muinput`) não reconhece |
| Rede | Wi-Fi | NAT individual ou LAN compartilhada com SLIRP | IPv4 virtual, sem rádio, roaming ou medição do CGNAT da operadora |
| Interface | muX e outros frontends | não roda | testa-se o port, não o menu do CFW |
| Bateria | PMIC do aparelho (axp2202 no H700, rk817 no RK3326) | `test_power` do kernel, guiado por `guest/battery.sh` | carga, tensão (pela curva do perfil) e carregador são simulados; consumo real não |
| Botão de energia | tecla do PMIC | `gpio-keys` do QEMU, ligado ao nó que o CFW lê | suspender na VM não economiza nada: só exercita o caminho de suspender e voltar do CFW |

## O que ainda exige o aparelho

* desempenho e uso de memória real
* código de rede sensível a socket e kernel
* qualquer coisa que dependa do driver Mali
* hotkeys e integrações com o frontend do CFW

## Rede virtual

A LAN compartilhada reproduz DHCP, descoberta local e sessões IPv4 entre consoles. Em `domestica` a saída usa
o host. Em `lan-offline` a saída começa bloqueada. O corte preserva a LAN e o SSH administrativo. A simulação
não mede sinal, latência de Wi-Fi, roaming EasyMesh ou o comportamento do firewall de um roteador físico.
Uma falha na leitura das rotas fecha a saída. Consulte `portbench setup --estado` e o estado da rede.
Para recuperar o NAT individual, desligue os consoles e retire o vínculo em Redes nos detalhes da VM.
Veja a [matriz de validação](matriz-redes.md).
