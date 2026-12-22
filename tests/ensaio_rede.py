"""VR temporário do E01 para duas VMs desligadas da mesma biblioteca."""
import argparse
import contextlib
import ipaddress
import time
import json
import os
from pathlib import Path
import select
import shutil
import socket
import subprocess
import tempfile

from test_rede_qemu import A, B, descobrir, enviar, iniciar, receber

ROOT = Path(__file__).resolve().parents[1]
GATEWAY = socket.inet_aton("192.168.50.2")
DNS = socket.inet_aton("192.168.50.3")
IPS = {A: socket.inet_aton("192.168.50.15"), B: socket.inet_aton("192.168.50.16")}


def transporte(q):
    # O ensaio só aceita IPv4 sem opções e sem fragmentação na saída.
    if (len(q) < 38 or q[12:15] != b'\x08\x00\x45'
            or int.from_bytes(q[20:22], 'big') & 0x3fff):
        return None
    return q[23]


def permitir(q, online, retorno=False):
    if q[12:14] == b'\x08\x06':
        return True
    proto = transporte(q)
    endereco = q[26:30] if retorno else q[30:34]
    porta = q[34:36] if retorno else q[36:38]
    local = q[36:38] if retorno else q[34:36]
    if proto == 17 and local == b'\x00D' and porta == b'\x00C':
        return endereco in (GATEWAY, b'\xff'*4)
    if endereco == GATEWAY:
        # Resposta ao hostfwd. Não aceitar abertura de conexão para o host.
        return (proto == 6 and local == b'\x00\x16' and len(q) >= 54
                and (retorno or bool(q[47] & 0x14)))
    if not online or proto not in (6, 17):
        return False
    if endereco == DNS:
        return porta == b'\x005'
    ip = ipaddress.IPv4Address(bytes(endereco))
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def amostra(pids):
    ticks = rss = 0
    for pid in pids:
        campos = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        ticks += int(campos[11]) + int(campos[12])
        rss += int(campos[21])
    return time.monotonic(), ticks / os.sysconf("SC_CLK_TCK"), rss * os.sysconf("SC_PAGE_SIZE")


def comutar(pasta, wan, portas, pids):
    # Um canal por VM permite suspender a LAN sem interromper o SSH.
    clientes = {}
    inicio = None
    while True:
        canais = [wan, *portas, *clientes.values()]
        for origem in select.select(canais, [], [], 0.2)[0]:
            if origem in portas:
                canal, _ = origem.accept()
                canal.settimeout(4)
                mac = portas[origem]
                if mac in clientes:
                    clientes[mac].close()
                clientes[mac] = canal
                continue
            try:
                q = receber(origem)
            except (EOFError, ConnectionResetError):
                if origem == wan:
                    raise
                clientes = {m: c for m, c in clientes.items() if c != origem}
                origem.close()
                continue
            if len(q) < 14:
                continue
            online = (pasta / "online").exists()
            suspensos = {m for m in IPS if (pasta / f"pausa{m[-1]}").exists()}
            if origem != wan:
                mac = q[6:12]
                if clientes.get(mac) != origem:
                    continue
                if q[12:14] == b'\x08\x00' and q[26:30] not in (IPS[mac], bytes(4)):
                    continue
                if permitir(q, online and mac not in suspensos):
                    enviar(wan, q)
                if mac in suspensos:
                    continue
            for mac, destino in clientes.items():
                if origem == destino or (q[:6] != mac and not q[0] & 1):
                    continue
                if origem == wan:
                    if not permitir(q, online and mac not in suspensos, retorno=True):
                        continue
                elif mac in suspensos:
                    continue
                enviar(destino, q)
        medir = pasta / "medir"
        if medir.exists() and inicio is None:
            inicio = amostra(pids)
        elif not medir.exists() and inicio:
            t, cpu, rss = amostra(pids)
            print(f"VR {t-inicio[0]:.1f}s CPU {100*(cpu-inicio[1])/(t-inicio[0]):.2f}% "
                  f"RSS {rss/2**20:.1f} MiB", flush=True)
            inicio = None
        if (pasta / "encerrar").exists() and not clientes:
            if not any(v["ligada"] for v in agente("estado")["vms"]):
                return


def agente(*args):
    return json.loads(subprocess.run([ROOT / "portbench", "agente", *args],
                                     stdout=subprocess.PIPE, check=True).stdout)


def conectar(pilha, path):
    canal = pilha.enter_context(socket.socket(socket.AF_UNIX))
    canal.settimeout(4)
    canal.connect(str(path))
    return canal


def backend(vms, pasta):
    import sys
    sys.path.insert(0, str(ROOT / "lib"))
    import roteador
    cadastro = roteador.redes.Cadastro(pasta / "config")
    cadastro.criar("ensaio", "lan-offline")
    with cadastro.alterar() as dados:
        rede = dados["redes"][0]
        for i, vm in enumerate(vms):
            rede["vinculos"].append(dict(id=f"{i+1:032x}", nome=f"teste{i+1}", biblioteca=str(pasta),
                                         mac=(A, B)[i].hex(":"), ipv4=f"192.168.50.{15+i}",
                                         ssh_porta=vm["ssh_porta"]))
    gerente = roteador.Gerente(cadastro.ler()["redes"][0], pasta)
    for v in rede["vinculos"]:
        estado = gerente.comando("iniciar", v["id"])
        (pasta / v["nome"] / "lan.sock").symlink_to(estado["socket"])
    (pasta / "wan").symlink_to(gerente.controle)
    print(f"PORTBENCH_DATA={pasta} PORTBENCH_ENSAIO_REDE=1", flush=True)
    anterior = None
    while True:
        flags = tuple((pasta / nome).exists() for nome in ("online", "pausa1", "pausa2"))
        if flags != anterior:
            if gerente.comando("estado")["estado"] == "ativa":
                gerente.comando("internet", valor=flags[0])
                for v, pausa in zip(rede["vinculos"], flags[1:]):
                    gerente.comando("pausa", v["id"], pausa)
            anterior = flags
        if (pasta / "encerrar").exists() and not any(v["ligada"] for v in agente("estado")["vms"]):
            gerente.comando("encerrar")
            while gerente.comando("estado")["estado"] != "parada":
                time.sleep(.1)
            return
        time.sleep(.05)


def executar(vms, pasta, pilha, usar_vr=False):
    redes = []
    portas = {}
    comum = Path(vms[0]["pasta"]).parent / "comum"
    (pasta / "comum").symlink_to(comum)
    for i, vm in enumerate(vms):
        origem = Path(vm["pasta"])
        destino = pasta / f"teste{i+1}"
        destino.mkdir()
        for item in origem.iterdir():
            if item.name in ("disco.qcow2", "imagem.img") or item.suffix == ".cpio":
                (destino / item.name).symlink_to(item)
        shutil.copyfile(origem / "vm.conf", destino / "vm.conf")
        with (destino / "vm.conf").open("a") as conf:
            conf.write(f"\nMAC_ENSAIO=52:54:00:00:00:0{i+1}\n")
        if usar_vr:
            continue
        porta = pilha.enter_context(socket.socket(socket.AF_UNIX))
        porta.bind(str(destino / "lan.sock"))
        porta.listen(1)
        portas[porta] = (A, B)[i]
        redes.append(f"hostfwd=tcp:127.0.0.1:{vm['ssh_porta']}-192.168.50.{15+i}:22")

    if usar_vr:
        return backend(vms, pasta)
    vr = pilha.enter_context(iniciar(pasta, [
        "user,ipv6=off,net=192.168.50.0/24," + ",".join(redes),
        "stream,addr.type=unix,addr.path=wan,server=on",
    ]))
    wan = conectar(pilha, pasta / "wan")
    # Antecipar as ofertas na ordem dos vínculos, antes do primeiro boot.
    for i, mac in enumerate((A, B)):
        enviar(wan, descobrir(mac))
        oferta = receber(wan)
        if oferta[70:76] != mac or oferta[58:62] != bytes((192, 168, 50, 15+i)):
            raise RuntimeError("SLIRP não atribuiu o endereço previsto")
    print(f"PORTBENCH_DATA={pasta} PORTBENCH_ENSAIO_REDE=1", flush=True)
    comutar(pasta, wan, portas, [os.getpid(), vr.pid])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vm", nargs=2)
    parser.add_argument("--vr", action="store_true", help="usar o backend do E03")
    args = parser.parse_args()
    nomes = args.vm
    cadastro = {v["vm"]: v for v in agente("estado")["vms"]}
    vms = [cadastro[nome] for nome in nomes]
    if (any(v["ligada"] or not v["ssh_porta"] for v in vms)
            or len({v["ssh_porta"] for v in vms}) != 2
            or len({Path(v["pasta"]).parent for v in vms}) != 1):
        parser.error("use duas VMs desligadas da mesma biblioteca com portas distintas")
    with contextlib.ExitStack() as pilha:
        pasta = Path(pilha.enter_context(tempfile.TemporaryDirectory(prefix="pbr-")))
        os.environ.update(PORTBENCH_DATA=str(pasta), PORTBENCH_ENSAIO_REDE="1")
        executar(vms, pasta, pilha, args.vr)
