"""E11 em duas cópias descartáveis. O agente fica no canal administrativo (IPv4 para o gateway).

Fase A: uma casa por console (boot1 em dual-stack, boot2 em ipv6), ligadas pelo trânsito.
  Limitações de cada CFW, corte por família, reação de um cliente que tenta as duas famílias,
  IPv6 entre casas, saída IPv6 externa e corte total.
Fase B: as duas na mesma LAN dual-stack. Descoberta por multicast IPv6, TCP entre consoles,
  cabo desligado (SSH continua) e reconexão.
Fase C: a mesma LAN com isolamento. Sem descoberta entre consoles; refletor e SSH continuam.

uso: ensaio_ipv6.py <vm1> <vm2>
"""
import json
import shlex
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from ensaio_cli import agente
from ensaio_m1 import VMS, iniciar, main, rede, ssh

# Refletor do laboratório nas duas famílias (TCP e UDP, porta 7000).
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

# Cliente que tenta cada endereço em ordem, como socket.create_connection (prazo de 2 s por tentativa).
# Mede quanto tempo a aplicação leva para chegar ao refletor e por qual família.
REACAO = """
import socket, sys, time, json
inicio = time.monotonic()
familia = None
for af, endereco in ((socket.AF_INET6, (sys.argv[1], 7000)), (socket.AF_INET, ("203.0.113.1", 7000))):
    try:
        with socket.create_connection(endereco, 2) as s:
            if s.recv(100):
                familia = 6 if af == socket.AF_INET6 else 4
                break
    except OSError:
        pass
print(json.dumps([familia, round(time.monotonic() - inicio, 2)]))
"""

# Saída externa: Cloudflare por IPv6 e por IPv4, TCP 443.
EXTERNO = """
import socket, json
r = {}
for nome, endereco in (("6", ("2606:4700:4700::1111", 443)), ("4", ("1.1.1.1", 443))):
    try:
        socket.create_connection(endereco, 4).close()
        r[nome] = True
    except OSError:
        r[nome] = False
print(json.dumps(r))
"""

# Servidor: responde a uma busca multicast IPv6 (ff02::7d, porta 7100) e a uma conexão TCP.
SERVIDOR = """
import json, select, socket, struct, sys, time
idx = socket.if_nametoindex("eth0")
u = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
u.bind(("::", 7100))
u.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_JOIN_GROUP, socket.inet_pton(socket.AF_INET6, "ff02::7d") + struct.pack("@I", idx))
t = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
t.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
t.bind(("::", 7100))
t.listen()
fim = time.time() + float(sys.argv[1])
vistos = {}
while time.time() < fim and len(vistos) < int(sys.argv[2]):
    for s in select.select([u, t], [], [], max(0, fim - time.time()))[0]:
        if s is u:
            dados, addr = u.recvfrom(100)
            u.sendto(b"aqui", addr)
            vistos["multicast"] = addr[0]
        else:
            c, addr = t.accept()
            c.sendall(b"ok")
            c.close()
            vistos["tcp"] = addr[0]
print(json.dumps(vistos))
"""

# Cliente: busca por multicast (só na LAN) e conecta por TCP ao endereço global do servidor.
# A busca sai do endereço global do cliente: o muOS não tem link-local e não responderia a um fe80::.
CLIENTE = """
import json, socket, sys
idx = socket.if_nametoindex("eth0")
r = {"multicast": None, "tcp": False}
if sys.argv[2] == "1":
    s = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
    s.bind((sys.argv[3], 0))
    s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_MULTICAST_IF, idx)
    s.settimeout(1.5)
    for _ in range(3):
        s.sendto(b"procura", ("ff02::7d", 7100, 0, idx))
        try:
            r["multicast"] = s.recvfrom(100)[1][0]
            break
        except OSError:
            pass
try:
    with socket.create_connection((sys.argv[1], 7100), 3) as c:
        r["tcp"] = c.recv(10) == b"ok"
except OSError:
    pass
print(json.dumps(r))
"""

LIMITES = ("cat /etc/resolv.conf; ip -6 addr show dev eth0 scope global; ip -6 route show default; "
           "echo link-local: $(ip -6 addr show dev eth0 scope link | grep -c inet6); "
           "echo addr_gen_mode: $(cat /proc/sys/net/ipv6/conf/eth0/addr_gen_mode); "
           "echo bateria: $(cat /tmp/battery.percent 2>/dev/null || cat /sys/class/power_supply/*battery*/capacity 2>/dev/null); "
           "cat /proc/sys/net/ipv6/conf/eth0/use_tempaddr; true")

falhas = []
relatorio = {}


def py(vm, script, *args):
    comando = "python3 -c " + shlex.quote(script) + "".join(" " + shlex.quote(str(a)) for a in args)
    saida = ssh(vm, comando)
    return json.loads(saida.splitlines()[-1])


def conferir(nome, obtido, esperado):
    ok = obtido == esperado
    print(("OK   " if ok else "FALHA"), nome, obtido, "" if ok else f"(esperado {esperado})", flush=True)
    if not ok:
        falhas.append(nome)


def habilitar_ipv6(vm):
    """A AmberELEC grava IPv6.method=off no serviço do ConnMan: o CFW desliga o IPv6 da eth0. O ensaio religa
    (como o usuário faria com connmanctl) e registra no relatório, para testar o resto do E11."""
    if ssh(vm, "cat /proc/sys/net/ipv6/conf/eth0/disable_ipv6") != "1":
        return
    servico = ssh(vm, "connmanctl services 2>/dev/null | awk '/Wired/{print $NF; exit}'")
    print(vm, "IPv6 desligado pelo CFW; religando com connmanctl", servico, flush=True)
    relatorio.setdefault(vm, {})["ipv6_desligado_pelo_cfw"] = True
    if servico:
        ssh(vm, f"connmanctl config {servico} --ipv6 auto")


def esperar_ipv6(net, vm, prefixo):
    habilitar_ipv6(vm)
    limite = time.monotonic() + 60
    while time.monotonic() < limite:
        for c in rede("estado", net)["clientes"]:
            if c["vm"] == vm:
                a = next((a for a in c["ipv6"] if a.startswith(prefixo)), None)
                if a:
                    return a
        time.sleep(2)
    raise TimeoutError(f"{vm} sem IPv6 global em {net}")


def troca(servidor, cliente, alvo, origem, multicast, esperar=2):
    """Servidor escuta; cliente busca por multicast (opcional) a partir de origem e conecta por TCP em alvo."""
    with ThreadPoolExecutor(1) as pool:
        espera = pool.submit(py, servidor, SERVIDOR, 14, 2 if multicast else 1)
        time.sleep(esperar)
        r = py(cliente, CLIENTE, alvo, int(multicast), origem)
        return r, espera.result()



def limites(vm, net):
    texto = ssh(vm, LIMITES)
    f = rede("estado", net)["familias"]
    dns6 = f["dns"] in texto
    try:
        nome = ssh(vm, "python3 -c 'import socket; print(sorted({a[4][0] for a in "
                       "socket.getaddrinfo(\"teste.portbench.test\", 7000)}))'")
    except RuntimeError:
        nome = "falhou"
    cfw = agente("ssh", vm, "cat /etc/os-release 2>/dev/null | grep -m1 PRETTY_NAME || true")["saida"].strip()
    linhas = texto.strip().splitlines()
    valor = lambda rotulo: next((l.split(":", 1)[1].strip() for l in linhas if l.startswith(rotulo)), None)
    item = dict(cfw=cfw, eui64="ff:fe" in texto.split("inet6")[1] if "inet6" in texto else None,
                link_local=valor("link-local:") != "0", addr_gen_mode=valor("addr_gen_mode:"),
                bateria=valor("bateria:"),
                use_tempaddr=linhas[-1], dns_ipv6_no_resolv=dns6,
                resolv=[l for l in texto.splitlines() if l.startswith("nameserver")], nome_laboratorio=nome)
    relatorio.setdefault(vm, {})["limites"] = item
    print(vm, "limites", json.dumps(item, ensure_ascii=False), flush=True)


def fase_a():
    print("\n== Fase A: uma casa por console ==", flush=True)
    modos = dict(boot1="dual-stack", boot2="ipv6")
    for vm in VMS:
        rede("criar", vm, "--cenario", modos[vm])
        rede("conectar", vm, vm)
    for vm in VMS:
        iniciar(vm)
    f = {vm: rede("estado", vm)["familias"] for vm in VMS}
    end = {vm: esperar_ipv6(vm, vm, f[vm]["prefixo"].split("::")[0]) for vm in VMS}
    print("prefixos", {vm: f[vm]["prefixo"] for vm in VMS}, "endereços", end, flush=True)
    for vm in VMS:
        limites(vm, vm)

    for vm in VMS:
        dual = modos[vm] == "dual-stack"
        servidor = f[vm]["servidor"]

        def provar(nome, v4, v6):
            dados = py(vm, PROVA, servidor)
            conferir(f"{vm} {nome}", {k: d[0] for k, d in dados.items()},
                     {"6udp": v6, "6tcp": v6, "4udp": v4, "4tcp": v4})

        provar("linha de base", dual, True)
        if dual:
            reacao = {"base": py(vm, REACAO, servidor)}
            rede("familia", vm, "ipv4", "off")
            provar("IPv4 cortado", False, True)
            reacao["sem IPv4"] = py(vm, REACAO, servidor)
            rede("familia", vm, "ipv4", "on")
        rede("familia", vm, "ipv6", "off")
        provar("IPv6 cortado", dual, False)
        if dual:
            reacao["sem IPv6"] = py(vm, REACAO, servidor)
        rede("familia", vm, "ipv6", "on")
        provar("IPv6 restaurado", dual, True)
        if dual:
            relatorio.setdefault(vm, {})["reacao"] = reacao
            print(vm, "reação (família usada, segundos)", reacao, flush=True)
            conferir(f"{vm} reação usa a família disponível", [reacao[k][0] for k in reacao], [6, 6, 4])
        descartes = rede("eventos", vm)["metricas"]["descartes"]
        conferir(f"{vm} descartes por família contados", descartes.get("familia", 0) > 0, True)

    for vm in VMS:  # o muOS reescreve o resolv.conf com o DNS dele depois de mudanças na rede
        relatorio[vm]["resolv_depois_dos_cortes"] = ssh(vm, "grep nameserver /etc/resolv.conf").splitlines()
        print(vm, "resolv depois dos cortes", relatorio[vm]["resolv_depois_dos_cortes"], flush=True)

    # IPv6 entre casas: sem NAT, a conexão vai direto ao endereço da outra casa; multicast fica local.
    r, s = troca("boot2", "boot1", end["boot2"], end["boot1"], multicast=True)
    print("entre casas", r, s, flush=True)
    conferir("TCP IPv6 entre casas", r["tcp"], True)
    conferir("multicast IPv6 não atravessa casas", r["multicast"], None)

    # Saída IPv6 externa (capacidade detectada no PC e no QEMU) e corte total.
    for vm in VMS:
        rede("internet", vm, "on")
    f = {vm: rede("estado", vm)["familias"] for vm in VMS}
    relatorio["saida_ipv6"] = {vm: {k: f[vm][k] for k in ("rota_host", "backend", "saida_ipv6")} for vm in VMS}
    print("capacidade", relatorio["saida_ipv6"], flush=True)
    if not all(f[vm]["saida_ipv6"] for vm in VMS):
        print("Sem IPv6 externo neste PC: etapa externa pulada", flush=True)
        return end
    for vm in VMS:
        dual = modos[vm] == "dual-stack"
        conferir(f"{vm} internet ligada", py(vm, EXTERNO), {"6": True, "4": dual})
    for vm in VMS:
        rede("internet", vm, "off")
    for vm in VMS:
        conferir(f"{vm} corte total", py(vm, EXTERNO), {"6": False, "4": False})
        dados = py(vm, PROVA, f[vm]["servidor"])
        conferir(f"{vm} refletor local no corte", dados["6tcp"][0], True)
        conferir(f"{vm} SSH no corte", ssh(vm, "echo vivo"), "vivo")
        descartes = rede("eventos", vm)["metricas"]["descartes"]
        conferir(f"{vm} corte contado", descartes.get("corte", 0) > 0, True)
    for vm in VMS:
        rede("internet", vm, "on")
    for vm in VMS:
        dual = modos[vm] == "dual-stack"
        conferir(f"{vm} reconexão", py(vm, EXTERNO), {"6": True, "4": dual})
    return end


def fase_b():
    print("\n== Fase B: mesma LAN dual-stack ==", flush=True)
    for vm in VMS:
        agente("desligar", vm)
    rede("conectar", "boot1", "boot2")
    for vm in VMS:
        iniciar(vm)
    prefixo = rede("estado", "boot1")["familias"]["prefixo"].split("::")[0]
    end = {vm: esperar_ipv6("boot1", vm, prefixo) for vm in VMS}
    limites("boot2", "boot1")
    for servidor, cliente in (("boot2", "boot1"), ("boot1", "boot2")):
        r, s = troca(servidor, cliente, end[servidor], end[cliente], multicast=True)
        print(cliente, "→", servidor, r, s, flush=True)
        conferir(f"{cliente} descobre {servidor} por multicast IPv6", r["multicast"] is not None, True)
        conferir(f"{cliente} → {servidor} TCP IPv6", r["tcp"], True)
    # Cabo do servidor desligado por 12 s: o cliente não chega, o SSH administrativo continua.
    rede("interromper", "boot1", "boot2", "12")
    time.sleep(1)
    r = py("boot1", CLIENTE, end["boot2"], 1, end["boot1"])
    conferir("cabo desligado: sem descoberta nem TCP", r, {"multicast": None, "tcp": False})
    conferir("cabo desligado: SSH do console continua", ssh("boot2", "echo vivo"), "vivo")
    while any(i["alvo"] == "boot2" for i in rede("estado", "boot1")["interrupcoes"]):
        time.sleep(1)
    r, s = troca("boot2", "boot1", end["boot2"], end["boot1"], multicast=True)
    conferir("reconexão do cabo", (r["multicast"] is not None, r["tcp"]), (True, True))


def fase_c():
    print("\n== Fase C: isolamento ==", flush=True)
    for vm in VMS:
        agente("desligar", vm)
    rede("editar", "boot1", "--isolamento", "on")
    for vm in VMS:
        iniciar(vm)
    f = rede("estado", "boot1")["familias"]
    prefixo = f["prefixo"].split("::")[0]
    end = {vm: esperar_ipv6("boot1", vm, prefixo) for vm in VMS}
    r, s = troca("boot2", "boot1", end["boot2"], end["boot1"], multicast=True)
    conferir("isolamento: sem descoberta nem TCP IPv6", r, {"multicast": None, "tcp": False})
    for vm in VMS:
        conferir(f"{vm} isolado ainda alcança o refletor IPv6", py(vm, PROVA, f["servidor"])["6tcp"][0], True)
        conferir(f"{vm} isolado mantém o SSH", ssh(vm, "echo vivo"), "vivo")


def testar(pasta, modos):
    fase_a()
    fase_b()
    fase_c()
    print("\nRelatório", json.dumps(relatorio, ensure_ascii=False, indent=1), flush=True)
    assert not falhas, falhas
    print("Todas as verificações passaram", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1:3], (), testar)
