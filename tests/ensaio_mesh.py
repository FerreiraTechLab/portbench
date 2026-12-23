"""E09 em duas cópias. O primeiro CFW precisa de Python 3."""
import base64
import shlex
import subprocess
import sys
import time

from ensaio_m1 import ROOT, VMS, iniciar, main, rede, ssh

SONDA = """
import socket, sys, time
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.connect((sys.argv[1], 32309))
s.settimeout(.05)
for i in range(1200):
    seq = i.to_bytes(4, 'big')
    msg = b'PB09?' + seq
    try:
        s.send(msg)
        if s.recv(128) == msg:
            s.send(b'PB09!' + seq)
            print(s.getsockname(), i, flush=True)
    except OSError:
        pass
    time.sleep(.05)
"""


def clientes():
    return {v["vm"]: v for v in rede("estado", "casa")["clientes"]}


def verificar(pasta, modos):
    movel, par = VMS
    exe = pasta / "dupla"
    subprocess.run(["aarch64-linux-gnu-gcc", "-Os", "-static", "-nostdlib", "-s",
                    "-Wl,-z,max-page-size=4096", ROOT / "examples/rede/dupla.c", "-o", exe], check=True)
    dados = base64.b64encode(exe.read_bytes()).decode()
    rede("criar", "casa", "--cenario", "easymesh")
    for vm in VMS:
        rede("conectar", "casa", vm)
    for vm in VMS:
        iniciar(vm)
    antes = clientes()
    ssh(par, f"echo {dados} | base64 -d >/tmp/dupla && chmod 700 /tmp/dupla && "
             "(timeout 100 /tmp/dupla eco </dev/null >/tmp/eco.log 2>&1 &)")
    ssh(movel, f"(python3 -c {shlex.quote(SONDA)} {antes[par]['ipv4']} </dev/null >/tmp/sonda 2>&1 &)")
    time.sleep(2)
    primeira = ssh(movel, "head -1 /tmp/sonda")
    print("Sessão", primeira)
    assert antes[movel]["ipv4"] in primeira and antes[movel]["ponto"] == "ap1"
    rede("mover", "casa", movel, "ap2", "--duracao", "1")
    for _ in range(25):
        time.sleep(.3)
        depois = clientes()[movel]
        t = depois["troca"]
        if t["recuperacao_aplicacao_ms"] is not None:
            break
    print("Troca", t)
    assert t["perdidos"] and t["interrupcao_ms"] >= 990 and t["recuperacao_aplicacao_ms"] is not None
    assert depois["ponto"] == "ap2"
    for k in ("mac", "ipv4", "ipv4_reservado"):
        assert depois[k] == antes[movel][k]
    ultima = ssh(movel, "tail -1 /tmp/sonda")
    print("Mesma sessão", ultima, depois["mac"])
    assert primeira.rsplit(" ", 1)[0] == ultima.rsplit(" ", 1)[0] and ultima != primeira
    rede("ponto", "casa", "ap2", "off")
    atual = clientes()
    assert atual[movel]["suspensa"] and not atual[par]["suspensa"]
    ssh(movel, "true")
    rede("ponto", "casa", "ap2", "on")
    assert not clientes()[movel]["suspensa"]
    print("Indisponibilidade seletiva e SSH OK")


if __name__ == "__main__":
    main(sys.argv[1:], (), verificar)
