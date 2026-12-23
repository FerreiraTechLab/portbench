"""E12 em uma VM com Python 3 e o port_mapper.py original do KMP."""
from pathlib import Path
import socket
import sys
import time

from ensaio_lpd import enviar
from ensaio_m1 import VMS, iniciar, main, rede, ssh

VM = VMS[0]
CLIENTE = b"""
import port_mapper as kmp
import socket, sys, time, os
porta = int(sys.argv[1])
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(('', porta))
s.listen(1)
s.settimeout(30)
u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
u.bind(('', porta))
u.settimeout(10)
m, erros = kmp.acquire_mapping(porta)
print(m.method if m else 'off', erros, flush=True)
if m:
    try:
        print(m.external_address(), flush=True)
        m.renew()
        c, _ = s.accept()
        with c:
            c.settimeout(5)
            c.sendall(c.recv(64) + b'-ok')
        d, a = u.recvfrom(64)
        u.sendto(d + b'-ok', a)
    finally:
        m.close()
print('fim', flush=True)
"""


def verificar(pasta, mapper):
    rede("criar", "casa")
    rede("editar", "casa", "--upnp", "on")
    rede("conectar", "casa", VM)
    iniciar(VM)
    enviar(VM, "/tmp/port_mapper.py", mapper)
    enviar(VM, "/tmp/prova.py", CLIENTE)
    for i, (metodo, falso) in enumerate((("upnp", "malformado"), ("nat-pmp", "off"), ("off", "off"),
                                         ("off", "externo"), ("off", "inesperado"), ("off", "grande"))):
        rede("servico", "casa", "upnp", "on" if metodo == "upnp" else "off")
        rede("servico", "casa", "natpmp", "on" if metodo == "nat-pmp" else "off")
        rede("servico", "casa", "ssdp", falso)
        with socket.socket() as livre:
            livre.bind(("127.0.0.1", 0))
            endereco = livre.getsockname()
        log = f"/tmp/teste{i}"
        ssh(VM, f"(python3 /tmp/prova.py {endereco[1]} </dev/null >{log} 2>&1 &)")
        for _ in range(18):
            time.sleep(1)
            resultado = ssh(VM, f"cat {log}")
            if resultado:
                break
        print(metodo, falso, resultado)
        assert resultado.startswith(metodo + " ")
        regras = rede("estado", "casa")["mapeamentos"]
        print(regras)
        if metodo != "off":
            assert {r["protocolo"] for r in regras} == {"TCP", "UDP"}
            with socket.create_connection(endereco, 5) as canal:
                canal.sendall(b"tcp")
                assert canal.recv(64) == b"tcp-ok"
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                udp.settimeout(5)
                udp.sendto(b"udp", endereco)
                assert udp.recv(64) == b"udp-ok"
            time.sleep(.5)
            assert "fim" in ssh(VM, f"cat {log}")
        assert not rede("estado", "casa")["mapeamentos"]
        with socket.socket() as teste:
            teste.settimeout(1)
            assert teste.connect_ex(endereco) != 0
        print("OK", metodo, falso)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("uso: ensaio_portas.py darkos rocknix-2 caminho/port_mapper.py")
    main(sys.argv[1:3], Path(sys.argv[3]).read_bytes(), verificar)
