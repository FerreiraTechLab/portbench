"""Teste de queda do E01. Executar com o ambiente impresso por ensaio_rede.py."""
import concurrent.futures
import json
import os
from pathlib import Path
import shlex
import subprocess
import time

ENDERECOS = {"teste1": "192.168.50.15", "teste2": "192.168.50.16"}
CLI = Path(__file__).resolve().parents[1] / "portbench"


def ssh(vm, cmd):
    proc = subprocess.run([CLI, "agente", "ssh", vm, cmd], capture_output=True,
                          text=True, timeout=35)
    dados = json.loads(proc.stdout)
    if not dados["ok"]:
        raise RuntimeError(f"{vm}: {dados}")
    return dados["saida"].strip()


def partida(servidor, cliente):
    # O cliente repete o anúncio para tolerar o tempo de inicialização do Python no ARM.
    ouvir = """
import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(('', 34001))
s.settimeout(15)
msg, origem = s.recvfrom(128)
if msg != b'portbench':
    raise ValueError(msg)
s.sendto(b'partida', origem)
print(origem[0])
"""
    procurar = """
import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
s.settimeout(1)
for tentativa in range(10):
    s.sendto(b'portbench', ('192.168.50.255', 34001))
    try:
        msg, origem = s.recvfrom(128)
    except socket.timeout:
        continue
    if msg == b'partida':
        print(origem[0])
        break
else:
    raise TimeoutError('partida não encontrada')
"""
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        futuro = pool.submit(ssh, servidor, "python3 -c " + shlex.quote(ouvir))
        time.sleep(1)
        remoto = ssh(cliente, "python3 -c " + shlex.quote(procurar))
        par = (remoto, futuro.result())
        print("UDP", par, flush=True)
        if par != (ENDERECOS[servidor], ENDERECOS[cliente]):
            raise RuntimeError("endereços inesperados")


def sessao(pasta):
    # Sincronizar pelo SSH para cortar a saída só depois do handshake TLS.
    codigo = """
import socket, ssl, time
from pathlib import Path
s = ssl.create_default_context().wrap_socket(
    socket.create_connection(('1.1.1.1', 443), timeout=8), server_hostname='1.1.1.1')
d = Path('/tmp/portbench-sonda')
d.mkdir(exist_ok=True)
(d / 'pronta').touch()
for i in range(100):
    if (d / 'enviar').exists():
        break
    time.sleep(.1)
else:
    raise TimeoutError('sem sincronização')
s.sendall(b'HEAD / HTTP/1.1\\r\\nHost: 1.1.1.1\\r\\nConnection: close\\r\\n\\r\\n')
s.settimeout(2)
try:
    s.recv(64)
except socket.timeout:
    (d / 'bloqueada').touch()
else:
    raise RuntimeError('dados durante o corte')
s.settimeout(14)
print(s.recv(128).splitlines()[0].decode())
"""
    chave = pasta / "online"
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        def esperar(nome):
            for _ in range(10):
                if futuro.done():
                    raise RuntimeError(futuro.result())
                if ssh("teste1", f"if test -e {diretorio}/{nome}; then echo ok; fi") == "ok":
                    return
                time.sleep(.3)
            raise TimeoutError(nome)

        diretorio = ssh("teste1", "mktemp -d /tmp/pbsonda.XXXXXX")
        if not diretorio.startswith("/tmp/pbsonda.") or not diretorio.rsplit(".", 1)[1].isalnum():
            raise ValueError(diretorio)
        codigo = codigo.replace("/tmp/portbench-sonda", diretorio)
        futuro = pool.submit(ssh, "teste1", "python3 -c " + shlex.quote(codigo))
        esperar("pronta")
        chave.unlink()
        try:
            ssh("teste1", f"touch {diretorio}/enviar")
            esperar("bloqueada")
        finally:
            chave.touch()
        resposta = futuro.result()
        print("TCP/TLS retomado", resposta, flush=True)
        if not resposta.startswith("HTTP/"):
            raise RuntimeError(resposta)


def individual(pasta):
    url = 'curl -4 -sS --max-time 8 -o /dev/null -w "%{http_code}" https://example.org/'
    for vm in ("teste1", "teste2"):
        print(vm, "DNS e HTTPS", ssh(vm, url), flush=True)
    for i in (1, 2):
        chave = pasta / f"pausa{i}"
        vm, outro = f"teste{i}", f"teste{3-i}"
        chave.touch(exist_ok=False)
        try:
            print("Pausa", vm, "SSH", ssh(vm, "hostname"), flush=True)
            for origem, destino in ((vm, outro), (outro, vm)):
                ping = f"ping -c 1 -W 2 {ENDERECOS[destino]}"
                if ssh(origem, f"if {ping} >/dev/null; then echo passou; fi"):
                    raise RuntimeError("LAN não foi suspensa")
            if ssh(vm, "curl -4 -s -o /dev/null --max-time 3 https://1.1.1.1/; echo $?") != "28":
                raise RuntimeError("falha no corte individual")
            print(outro, "continua online", ssh(outro, url), flush=True)
        finally:
            chave.unlink(missing_ok=True)
        ssh(vm, f"ping -c 1 -W 3 {ENDERECOS[outro]}")
        print(vm, "restaurado", ssh(vm, url), flush=True)


def testar():
    pasta = Path(os.environ["PORTBENCH_DATA"])
    if os.getenv("PORTBENCH_ENSAIO_REDE") != "1" or not (pasta / "wan").is_socket():
        raise RuntimeError("inicie ensaio_rede.py antes")
    chave = pasta / "online"
    inicial = chave.exists()
    vms = ["teste1", "teste2"]
    try:
        chave.touch()
        for vm in vms:
            ssh(vm, "hostname")  # aceitar a chave antes de comparar a saída dos testes
        individual(pasta)
        sessao(pasta)
        for online in (True, False, True):
            if online:
                chave.touch()
            else:
                chave.unlink(missing_ok=True)
            for vm in vms:
                saida = ssh(vm, 'curl -4 -s -o /dev/null -w "%{http_code}" '
                            '--max-time 7 https://1.1.1.1/; echo " $?"')
                print(vm, "online" if online else "offline", saida, flush=True)
                if (online and not saida.endswith(" 0")) or (not online and saida != "000 28"):
                    raise RuntimeError("resultado HTTPS inesperado")
            partida(*vms)
            vms.reverse()
    finally:
        if inicial:
            chave.touch()
        else:
            chave.unlink(missing_ok=True)


if __name__ == "__main__":
    testar()
