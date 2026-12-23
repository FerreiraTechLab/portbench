"""E10. Duas cópias com Python 3, sem saída pelo host. Agente coordena os pares."""
from concurrent.futures import ThreadPoolExecutor
import json
import shlex
import sys
import time

from ensaio_m1 import main, rede, VMS, iniciar, ssh

SONDA = """
import socket, sys, time, json
tcp = socket.SOCK_STREAM
udp = socket.SOCK_DGRAM
def canal(tipo):
    s = socket.socket(socket.AF_INET, tipo)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(('', 34120))
    s.settimeout(4)
    return s

if len(sys.argv) == 1:
    observado = []
    for tipo in (udp, tcp):
        with canal(tipo) as s:
            s.connect(('203.0.113.1', 7000))
            if tipo == udp:
                s.send(b'eco')
            host, porta = s.recv(128).decode().strip().split(':')
            observado.append((host, int(porta)))
    print(json.dumps(observado))
else:
    tempos = []
    for tipo, addr in zip((udp, tcp), json.loads(sys.argv[1])):
        with canal(tipo) as s:
            inicio = time.monotonic()
            tempo = None
            try:
                s.connect(tuple(addr))
                if tipo == udp:
                    s.settimeout(.1)
                    for _ in range(30):
                        s.send(b'par')
                        try:
                            if s.recv(64) == b'par':
                                tempo = round((time.monotonic()-inicio)*1000, 2)
                                for _ in range(3):
                                    s.send(b'par')
                                break
                        except socket.timeout:
                            pass
                else:
                    s.sendall(b'par')
                    if s.recv(3, socket.MSG_WAITALL) == b'par':
                        tempo = round((time.monotonic()-inicio)*1000, 2)
            except socket.timeout:
                pass
            tempos.append(tempo)
    print(json.dumps(tempos))
"""


def verificar(pasta, modo):
    for vm in VMS:
        rede("criar", vm, "--cenario", modo)
        rede("conectar", vm, vm)
    for vm in VMS:
        iniciar(vm)
        assert rede("estado", vm)["internet_permitida"] is False
    cmd = "python3 -c " + shlex.quote(SONDA)
    with ThreadPoolExecutor(2) as pool:
        ips = list(pool.map(lambda vm: json.loads(ssh(vm, cmd)), VMS))
        print(modo, "UDP/TCP no servidor", ips)
        assert (ips[0][0][0] == ips[1][0][0]) == (modo == "cgnat")
        assert ips[0][0] != ips[1][0]
        def tentar(vm, alvo):
            return json.loads(ssh(vm, cmd + " " + shlex.quote(json.dumps(alvo))))
        tempos = list(pool.map(tentar, VMS, reversed(ips)))
        print(modo, "UDP/TCP em ms", tempos)
        for vm in VMS:
            print(vm, rede("estado", vm)["transito"])
        assert all((t is None) == (modo == "cgnat") for par in tempos for t in par)
        ouvir = """import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(('', 35123))
s.settimeout(4)
try:
    print(s.recv(100))
except socket.timeout:
    print('isolado')
"""
        enviar = """import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
s.sendto(b'descoberta', ('255.255.255.255', 35123))
"""
        escuta = pool.submit(ssh, VMS[1], "python3 -c " + shlex.quote(ouvir))
        time.sleep(1.5)
        ssh(VMS[0], "python3 -c " + shlex.quote(enviar))
        assert escuta.result() == "isolado"
        print("Broadcast isolado")


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[3] not in ("casas", "cgnat"):
        sys.exit("uso: ensaio_transito.py vm1 vm2 casas|cgnat")
    main(sys.argv[1:3], sys.argv[3], verificar)
