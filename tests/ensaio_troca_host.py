"""T03.3: troca real da conexão do PC (cabo ↔ Wi-Fi) com o roteador virtual ligado.

Duas cópias descartáveis numa LAN `domestica`. Cada console roda uma sonda que abre uma conexão TCP nova com
1.1.1.1:443 a cada segundo. O PC é observado pelas rotas padrão IPv4: a pessoa troca a conexão no próprio ritmo e
o ensaio detecta cada estado, avisa pela área de trabalho qual é o próximo passo e, em cada estado, confere:
  - o SSH administrativo dos dois consoles;
  - o isolamento: nenhum console abre conexão com o PC (IPs do cabo e do Wi-Fi, loopback via gateway), com o
    roteador físico nem com o Tailscale;
  - o estado do VR (rotas lidas, política de saída).
No fim, mede para cada troca quanto tempo a internet dos consoles levou para voltar.

Sequência: cabo+wifi → só wifi (tire o cabo) → cabo+wifi (recoloque) → só cabo (desligue o Wi-Fi) → cabo+wifi.
Para encerrar antes, crie o arquivo indicado na saída.

uso: ensaio_troca_host.py <vm1> <vm2>
"""
import json
import shlex
import subprocess
import sys
import time
from pathlib import Path

from ensaio_m1 import VMS, iniciar, main, rede, ssh

SEQUENCIA = ["cabo+wifi", "wifi", "cabo+wifi", "cabo", "cabo+wifi"]
PROXIMO = {
    0: "Tire o cabo de rede do PC (deixe o Wi-Fi ligado).",
    1: "Recoloque o cabo de rede.",
    2: "Desligue o Wi-Fi do PC (deixe o cabo).",
    3: "Religue o Wi-Fi.",
    4: "Pronto: o ensaio vai medir por mais 30 s e encerrar.",
}
CABO, WIFI = "enp63s0", "wlp62s0"
PRAZO = 25 * 60
ESTAVEL = 3

# Sonda no convidado: uma conexão TCP nova por segundo (como um jogo que reconecta), registrada com o relógio.
SONDA = r"""
import socket, time
with open("/tmp/sonda-troca.log", "a", buffering=1) as f:
    while True:
        inicio = time.time()
        try:
            socket.create_connection(("1.1.1.1", 443), 2).close()
            ok = 1
        except OSError:
            ok = 0
        f.write(f"{inicio:.2f} {ok}\n")
        time.sleep(max(0, 1 - (time.time() - inicio)))
"""

# Isolamento: cada alvo tem um serviço escutando de verdade; "aberto" quer dizer que a política falhou.
ISOLAMENTO = r"""
import json, socket, sys
r = {}
for alvo in sys.argv[1:]:
    host, porta = alvo.rsplit(":", 1)
    try:
        socket.create_connection((host, int(porta)), 2).close()
        r[alvo] = "aberto"
    except socket.timeout:
        r[alvo] = "expirou"
    except OSError as e:
        r[alvo] = "recusado" if e.errno == 111 else f"erro {e.errno}"
print(json.dumps(r))
"""

falhas = []


def avisar(texto):
    print(time.strftime("%H:%M:%S"), texto, flush=True)
    subprocess.run(["notify-send", "-a", "portbench", "T03.3: troca de conexão", texto],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def estado_host():
    rotas = json.loads(subprocess.check_output(["ip", "-j", "-4", "route", "show", "default"]))
    devs = {r.get("dev") for r in rotas}
    nome = "+".join(n for n, d in (("cabo", CABO), ("wifi", WIFI)) if d in devs)
    return nome or "nenhuma"


def alvos(gateway):
    fixos = ["192.168.100.10:22", "192.168.100.2:22", "192.168.100.1:80", "100.93.233.77:37241"]
    # O gateway do SLIRP é o loopback do PC: o CUPS (631) e o sshd (22) do PC não podem aparecer.
    return fixos + [f"{gateway}:631", f"{gateway}:22"]


def conferir_estado(fase, gateway):
    e = rede("estado", "troca")
    info = dict(rotas_disponiveis=e.get("rotas_disponiveis"), internet_permitida=e.get("internet_permitida"))
    for vm in VMS:
        try:
            vivo = ssh(vm, "echo vivo") == "vivo"
        except RuntimeError:
            vivo = False
        iso = json.loads(ssh(vm, "python3 -c " + shlex.quote(ISOLAMENTO) + " " + " ".join(alvos(gateway))))
        abertos = [a for a, v in iso.items() if v == "aberto"]
        info[vm] = dict(ssh=vivo, isolamento=iso)
        if not vivo:
            falhas.append(f"{fase}: SSH de {vm} caiu")
        if abertos:
            falhas.append(f"{fase}: {vm} alcançou {abertos}")
    print("   ", json.dumps(info, ensure_ascii=False), flush=True)
    return info


def ler_sonda(vm):
    linhas = ssh(vm, "cat /tmp/sonda-troca.log").splitlines()
    return [(float(t), int(ok)) for t, ok in (l.split() for l in linhas if l.count(" ") == 1)]


def medir(trocas):
    """Para cada troca, a falha mais longa da sonda entre ela e a troca seguinte."""
    print("\nVolta da internet nos consoles, por troca:", flush=True)
    resultado = []
    for vm in VMS:
        amostras = ler_sonda(vm)
        for i, (t, fase) in enumerate(trocas):
            fim = trocas[i + 1][0] if i + 1 < len(trocas) else float("inf")
            janela = [(s, ok) for s, ok in amostras if t - 15 <= s < fim]
            perdidas = [s for s, ok in janela if not ok]
            if not perdidas:
                lacuna = 0.0
            else:
                depois = [s for s, ok in janela if ok and s > perdidas[0]]
                lacuna = round((depois[0] if depois else janela[-1][0]) - perdidas[0], 1)
            ultima_ok = any(ok for s, ok in janela[-5:])
            item = dict(vm=vm, fase=fase, falhas=len(perdidas), lacuna_s=lacuna, terminou_com_internet=ultima_ok)
            resultado.append(item)
            print("   ", item, flush=True)
            if fase != "nenhuma" and not ultima_ok:
                falhas.append(f"{vm} sem internet ao fim de '{fase}'")
    return resultado


def testar(pasta, modos):
    parar = pasta / "parar"
    inicial = estado_host()
    if inicial != SEQUENCIA[0]:
        raise RuntimeError(f"comece com cabo e Wi-Fi ligados (agora: {inicial})")
    rede("criar", "troca")
    for vm in VMS:
        rede("conectar", "troca", vm)
    for vm in VMS:
        iniciar(vm)
    gateway = rede("estado", "troca")["gateway"]
    for vm in VMS:
        ssh(vm, "rm -f /tmp/sonda-troca.log; setsid nohup python3 -c " + shlex.quote(SONDA)
            + " >/dev/null 2>&1 </dev/null &")
    time.sleep(5)
    print(f"Para encerrar antes: touch {parar}", flush=True)
    trocas = [(time.time(), inicial)]
    print("Estado", inicial, flush=True)
    relatorio = dict(estados=[dict(fase=inicial, **conferir_estado(inicial, gateway))])
    passo = 0
    avisar(f"Consoles prontos. {PROXIMO[passo]}")
    atual, desde = inicial, time.time()
    limite = time.time() + PRAZO
    fim = None
    while time.time() < limite and not parar.exists():
        agora_estado = estado_host()
        if agora_estado != atual:
            atual, desde = agora_estado, time.time()
        elif atual != trocas[-1][1] and time.time() - desde >= ESTAVEL:
            trocas.append((desde, atual))
            print(f"\nEstado {atual} (troca detectada às {time.strftime('%H:%M:%S', time.localtime(desde))})",
                  flush=True)
            if passo + 1 < len(SEQUENCIA) and atual == SEQUENCIA[passo + 1]:
                passo += 1
                avisar(f"Detectado: {atual}. Aguarde ~20 s e então: {PROXIMO[passo]}")
            else:
                avisar(f"Detectado: {atual}, fora da sequência. Próximo passo esperado: {PROXIMO[passo]}")
            time.sleep(15)  # deixa a rota assentar e a sonda acumular amostras antes de conferir
            relatorio["estados"].append(dict(fase=atual, **conferir_estado(atual, gateway)))
            if passo == len(SEQUENCIA) - 1 and fim is None:
                fim = time.time() + 30
        if fim and time.time() >= fim:
            break
        time.sleep(1)
    for vm in VMS:
        ssh(vm, "pkill -f '[s]onda-troca.log' || true")
    relatorio["trocas"] = [dict(t=round(t - trocas[0][0], 1), fase=f) for t, f in trocas]
    relatorio["volta"] = medir(trocas)
    print("\nRelatório", json.dumps(relatorio, ensure_ascii=False, indent=1), flush=True)
    if passo < len(SEQUENCIA) - 1:
        falhas.append(f"sequência incompleta: parou em {SEQUENCIA[passo]}")
    avisar("Ensaio encerrado: " + ("tudo certo" if not falhas else f"{len(falhas)} falha(s)"))
    assert not falhas, falhas
    print("Todas as verificações passaram", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1:3], (), testar)
