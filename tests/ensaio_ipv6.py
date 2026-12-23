"""E11. Duas cópias descartáveis. O agente permanece no canal administrativo."""
import json
import shlex
import sys
import time

from ensaio_m1 import VMS, iniciar, main, rede, ssh

PROVA = """
import socket, sys, time, json
resultado = {}
for versao, host in ((6, sys.argv[1]), (4, "203.0.113.1")):
    for tipo in (socket.SOCK_DGRAM, socket.SOCK_STREAM):
        with socket.socket(socket.AF_INET6 if versao == 6 else socket.AF_INET, tipo) as s:
            s.settimeout(.6)
            inicio = time.monotonic()
            try:
                s.connect((host, 7000))
                if tipo == socket.SOCK_DGRAM:
                    s.send(b'teste')
                ok = bool(s.recv(100))
            except OSError:
                ok = False
            resultado[str(versao)+('udp' if tipo == socket.SOCK_DGRAM else 'tcp')] = [ok, round((time.monotonic()-inicio)*1000, 2)]
print(json.dumps(resultado))
"""


def testar(pasta, modos):
    for vm, modo in zip(VMS, modos):
        rede("criar", vm, "--cenario", modo)
        rede("conectar", vm, vm)
    for vm in VMS:
        iniciar(vm)
    falhas = []
    for vm, modo in zip(VMS, modos):
        estado = rede("estado", vm)
        f = estado["familias"]
        print(vm, modo, f, estado["clientes"][0]["ipv6"])
        print(ssh(vm, "ip -6 addr; ip -6 route; cat /etc/resolv.conf; cat /proc/sys/net/ipv6/conf/*/disable_ipv6; true"))
        def provar(v4, v6):
            dados = json.loads(ssh(vm, "python3 -c " + shlex.quote(PROVA) + " " + f["servidor"]))
            print(vm, v4, v6, dados)
            if any(d[0] != (v6 if k.startswith("6") else v4) for k, d in dados.items()):
                falhas.append((vm, v4, v6))
        dual = modo == "dual-stack"
        provar(dual, True)
        if dual:
            rede("familia", vm, "ipv4", "off")
            provar(False, True)
            rede("familia", vm, "ipv4", "on")
        rede("familia", vm, "ipv6", "off")
        provar(dual, False)
        rede("familia", vm, "ipv6", "on")
        provar(dual, True)
        print(vm, "DNS", ssh(vm, "python3 -c 'import socket; print(socket.getaddrinfo(\"teste.portbench.test\", 7000))' || true"))
    assert not falhas, falhas


if __name__ == "__main__":
    main(sys.argv[1:3], ("dual-stack", "ipv6"), testar)
