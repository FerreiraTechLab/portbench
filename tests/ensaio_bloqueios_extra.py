"""T08.5, o que ficou de fora de ensaio_bloqueios.py, numa cópia descartável com Python 3 e curl.

1. HTTPS sem SNI: com `https github.com` bloqueado, um acesso por IP literal (o curl não manda SNI) ao IP que o
   DNS da LAN deu para github.com cai pelo IP resolvido; um acesso sem SNI a outro IP (1.1.1.1) passa.
2. `entrada` com mapeamento do E12: o console pede um mapeamento por NAT-PMP e o PC conecta no lado externo
   (127.0.0.1). Sem o bloqueio, TCP e UDP chegam; com ele, a conexão TCP nova cai e o UDP continua (o bloqueio
   vale para conexões TCP); ao desligar, o TCP volta.

uso: ensaio_bloqueios_extra.py <vm1> <vm2>   (só a primeira é ligada; a segunda completa a dupla de cópias)
"""
import shlex
import socket
import sys
import time

from ensaio_m1 import VMS, iniciar, main, rede, ssh

CURL = "curl -4 -k -s -o /dev/null --max-time 8 {}; echo $?"
CORTADO = {"7", "28", "35", "56"}

# Escuta TCP e UDP na porta pedida e devolve o que chegar com "-ok".
ESCUTA = r"""
import select, socket, sys, time
porta = int(sys.argv[1])
t = socket.socket(); t.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); t.bind(("", porta)); t.listen()
u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); u.bind(("", porta))
fim = time.time() + 240
while time.time() < fim:
    for s in select.select([t, u], [], [], 1)[0]:
        if s is t:
            c, _ = t.accept()
            c.settimeout(3)
            try:
                c.sendall(c.recv(64) + b"-ok")
            except OSError:
                pass
            c.close()
        else:
            d, a = u.recvfrom(64)
            u.sendto(d + b"-ok", a)
"""

# Pedido NAT-PMP (RFC 6886): mapear a porta TCP e a UDP, interna = externa, por 600 s.
NATPMP = r"""
import socket, struct, sys
gw, porta = sys.argv[1], int(sys.argv[2])
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(3)
for op in (1, 2):  # 1 = UDP, 2 = TCP
    s.sendto(struct.pack("!BBHHHI", 0, op, 0, porta, porta, 600), (gw, 5351))
    v, o, res, epoca, interna, externa, vida = struct.unpack("!BBHIHHI", s.recv(64)[:16])
    print(op, res, externa)
"""

falhas = []


def conferir(nome, obtido, esperado):
    ok = obtido == esperado
    print(("OK   " if ok else "FALHA"), nome, obtido, "" if ok else f"(esperado {esperado})", flush=True)
    if not ok:
        falhas.append(nome)


def curl(vm, url):
    inicio = time.monotonic()
    rc = ssh(vm, CURL.format(url))
    return rc, round(time.monotonic() - inicio, 1)


def sem_sni(vm):
    print("\n== HTTPS sem SNI ==", flush=True)
    rede("bloqueio", "extra", "https", "github.com", "on")
    # Resolver pelo DNS da LAN: é a resposta que ensina ao VR os IPs do nome bloqueado.
    ip = ssh(vm, "python3 -c 'import socket; print(socket.gethostbyname(\"github.com\"))'")
    print("github.com →", ip, flush=True)
    rc, s = curl(vm, f"https://{ip}/")
    print("sem SNI ao IP do GitHub: curl", rc, f"em {s} s", flush=True)
    conferir("sem SNI ao IP resolvido do domínio bloqueado cai", rc in CORTADO, True)
    conferir("cai na hora (RST), não por tempo", s < 5, True)
    rc, s = curl(vm, "https://1.1.1.1/")
    conferir("sem SNI a outro IP passa", rc, "0")
    rc, s = curl(vm, "https://example.org/")
    conferir("com SNI a outro domínio passa", rc, "0")
    rede("bloqueio", "extra", "https", "github.com", "off")
    rc, s = curl(vm, f"https://{ip}/")
    conferir("sem o bloqueio, o IP do GitHub volta", rc, "0")


def de_fora(porta):
    """(TCP, UDP) que o PC consegue pelo lado externo em 127.0.0.1."""
    tcp = udp = False
    try:
        with socket.create_connection(("127.0.0.1", porta), 3) as c:
            c.settimeout(3)
            c.sendall(b"tcp")
            tcp = c.recv(64) == b"tcp-ok"
    except OSError:
        pass
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
        u.settimeout(3)
        u.sendto(b"udp", ("127.0.0.1", porta))
        try:
            udp = u.recv(64) == b"udp-ok"
        except OSError:
            pass
    return tcp, udp


def entrada(vm):
    print("\n== entrada com mapeamento NAT-PMP ==", flush=True)
    rede("servico", "extra", "natpmp", "on")
    with socket.socket() as livre:
        livre.bind(("127.0.0.1", 0))
        porta = livre.getsockname()[1]
    ssh(vm, "setsid nohup python3 -c " + shlex.quote(ESCUTA) + f" {porta} >/dev/null 2>&1 </dev/null &")
    time.sleep(1)
    gateway = rede("estado", "extra")["gateway"]
    resposta = ssh(vm, "python3 -c " + shlex.quote(NATPMP) + f" {gateway} {porta}")
    print("NAT-PMP:", resposta.replace("\n", " | "), flush=True)
    conferir("mapeamentos TCP e UDP criados",
             sorted(m["protocolo"] for m in rede("estado", "extra")["mapeamentos"]), ["TCP", "UDP"])
    conferir("sem bloqueio: TCP e UDP de fora chegam", de_fora(porta), (True, True))
    rede("bloqueio", "extra", "entrada", "on")
    conferir("entrada on: TCP novo cai, UDP continua", de_fora(porta), (False, True))
    rc, _ = curl(vm, "https://1.1.1.1/")
    conferir("entrada on: o console ainda sai", rc, "0")
    conferir("entrada on: SSH administrativo", ssh(vm, "echo vivo"), "vivo")
    descartes = rede("eventos", "extra")["metricas"]["descartes"]
    print("descartes", descartes, flush=True)
    rede("bloqueio", "extra", "entrada", "off")
    conferir("entrada off: TCP volta", de_fora(porta), (True, True))
    ssh(vm, "pkill -f '[s]ocket.SOCK_DGRAM); u.bind' || true")


def testar(pasta, modos):
    vm = VMS[0]
    rede("criar", "extra")
    rede("conectar", "extra", vm)
    iniciar(vm)
    sem_sni(vm)
    entrada(vm)
    assert not falhas, falhas
    print("\nTodas as verificações passaram", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1:3], (), testar)
