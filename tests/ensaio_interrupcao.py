"""T08.3 em duas cópias descartáveis: quedas programadas com restauração automática, eventos e métricas.

uso: python3 tests/ensaio_interrupcao.py <vm1> <vm2>
"""
from concurrent.futures import ThreadPoolExecutor
import re
import sys
import time

from ensaio_m1 import VMS, agente, iniciar, main, rede, ssh

CURL = "curl -4 -s -o /dev/null --max-time 4 https://1.1.1.1/; echo $?"


def internet(vm, esperado, etapa):
    rc = ssh(vm, CURL)
    print(etapa, vm, "curl", rc, flush=True)
    if (rc == "0") != esperado:
        raise RuntimeError(f"{etapa}: curl {rc}")


def janela(eventos, alvo, desligado):
    """Duração medida pelo VR entre o corte e a restauração de um alvo."""
    tipo = "internet" if alvo == "wan" else "pausa"
    corte = [e["t"] for e in eventos if e["tipo"] == tipo and e["alvo"] == alvo and e["valor"] is desligado]
    volta = [e["t"] for e in eventos if e["tipo"] == tipo and e["alvo"] == alvo and e["valor"] is not desligado
             and e["origem"] == "restauracao"]
    return round(volta[-1] - corte[-1], 3)


def verificar(pasta, modos):
    rede("criar", "quedas")
    for vm in VMS:
        rede("conectar", "quedas", vm)
    for vm in VMS:
        iniciar(vm)
    a, b = VMS
    clientes = {v["vm"]: v["ipv4"] for v in rede("estado", "quedas")["clientes"]}
    internet(a, True, "base")

    # 1. Queda da internet por 20 s, já começando. As duas VMs são testadas juntas, no meio da queda:
    # cada curl leva até 4 s mais ~2 s de SSH, e em série o segundo poderia cair depois do fim.
    inicio = time.monotonic()
    d = rede("interromper", "quedas", "internet", "20")
    print("interrupção", d["interrupcoes"], flush=True)
    time.sleep(2)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda vm: internet(vm, False, "durante a queda"), VMS))
    time.sleep(max(0, 22 - (time.monotonic() - inicio)))
    internet(a, True, "depois da queda")
    ev = rede("eventos", "quedas")
    duracao = janela(ev["eventos"], "wan", False)
    print("janela medida pelo VR", duracao, "s; descartes", ev["metricas"]["descartes"], flush=True)
    if not 19.9 <= duracao <= 20.3 or not ev["metricas"]["descartes"].get("corte"):
        raise RuntimeError("janela ou descartes fora do esperado")

    # 2. Cabo do console A por 8 s, com B pingando A a cada 0,2 s e o SSH de A em uso no meio.
    with ThreadPoolExecutor(1) as pool:
        ping = pool.submit(ssh, b, f"LC_ALL=C ping -n -i 0.2 -c 75 -W 1 {clientes[a]} | tail -2")
        time.sleep(2)
        rede("interromper", "quedas", a, "8")
        time.sleep(3)
        if ssh(a, "echo vivo") != "vivo":
            raise RuntimeError("SSH administrativo caiu com o cabo desligado")
        print("SSH de", a, "com o cabo desligado: ok", flush=True)
        saida = ping.result()
    perdidos = 75 - int(re.search(r"(\d+) (?:packets )?received", saida).group(1))
    duracao = janela(rede("eventos", "quedas")["eventos"], a, True)
    print("cabo de", a, ": janela", duracao, "s, ping perdeu", perdidos, "de 75", flush=True)
    if not 7.9 <= duracao <= 8.3 or not 35 <= perdidos <= 46:
        raise RuntimeError("cabo desligado fora do esperado")

    # 3. Agendada para daqui a 5 s; e restaurar no meio de uma queda longa.
    rede("interromper", "quedas", "internet", "60", "--em", "5")
    internet(a, True, "antes do início agendado")
    time.sleep(7)
    internet(a, False, "queda agendada")
    d = rede("restaurar", "quedas")
    if d["interrupcoes"] or not d["internet_permitida"]:
        raise RuntimeError("restaurar deveria cancelar a queda e voltar ao cenário")
    internet(a, True, "depois de restaurar")
    m = rede("eventos", "quedas")["metricas"]
    print("métricas", m["trafego"], m["descartes"], flush=True)
    for vm in VMS:
        agente("desligar", vm)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__.split("\n\n")[1])
    main(sys.argv[1:], None, verificar)
