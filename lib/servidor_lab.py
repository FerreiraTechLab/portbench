"""Nó E13. Executar exclusivamente pelo supervisor em um namespace privado."""
import asyncio
import fcntl
import json
import os
from pathlib import Path
import socket
import ssl
import struct
import subprocess
import sys
import time
from urllib.parse import unquote_to_bytes, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import transito

IP = transito.LAB


class Tracker:
    def __init__(self, hashes):
        self.pares = {h: {} for h in hashes}

    def anuncio(self, endereco, consulta, so_pares=False):
        campos = {k: unquote_to_bytes(v.replace("+", " ")) for k, _, v in
                  (parte.partition("=") for parte in consulta.split("&"))}
        pares = self.pares[campos["info_hash"]]
        porta = int(campos["port"])
        if not 1024 <= porta <= 65535:
            raise ValueError("porta inválida")
        agora = time.monotonic()
        for par, fim in list(pares.items()):
            if fim < agora:
                del pares[par]
        atual = endereco, porta
        if campos.get("event") == b"stopped":
            pares.pop(atual, None)
        elif len(pares) < 128 or atual in pares:
            pares[atual] = agora + 90
        lista = b"".join(socket.inet_aton(host) + struct.pack("!H", p)
                         for host, p in pares if (host, p) != atual and (not so_pares or host != IP))
        return b"d8:intervali10e5:peers" + str(len(lista)).encode() + b":" + lista + b"e"


async def atender(reader, writer, resposta):
    try:
        linha = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 6)
        metodo, url, _ = linha.split(b"\r\n", 1)[0].decode("ascii").split()
        if metodo != "GET":
            raise ValueError
        dados = resposta(writer.get_extra_info("peername")[0], urlsplit(url))
        writer.write(f"HTTP/1.1 200 OK\r\nContent-Length: {len(dados)}\r\nConnection: close\r\n\r\n".encode() + dados)
        await writer.drain()
    except (ValueError, KeyError, OSError, asyncio.LimitOverrunError, asyncio.IncompleteReadError):
        writer.write(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    finally:
        writer.close()


def interface():
    # Mesmo uma execução manual incorreta não deve tocar as interfaces do host.
    if os.getpid() != 1 or socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("namespace privado obrigatório")
    fd = os.open("/dev/net/tun", os.O_RDWR | os.O_NONBLOCK)
    fcntl.ioctl(fd, 0x400454ca, struct.pack("16sH", b"pb0", 0x1001))
    for args in ("link set lo up", "link set pb0 up", f"addr add {IP}/32 dev pb0",
                 "route add 192.0.2.0/24 dev pb0", "route add 198.51.100.1/32 dev pb0"):
        subprocess.run(["ip", *args.split()], check=True)
    return fd


async def servir(kmp, pasta, prefixo):
    fd = interface()
    loop = asyncio.get_running_loop()
    caminho = Path(prefixo + "-lab")
    canal = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    canal.setblocking(False)
    if caminho.is_socket():
        caminho.unlink()
    canal.bind(str(caminho))

    def entrada():
        try:
            q, origem = canal.recvfrom(65536)
            if not transito.valido(q) or q[30:34] != socket.inet_aton(IP):
                return
            a, b = struct.unpack("!HH", q[34:38])
            i = transito.casa(socket.inet_ntoa(q[26:30]), a)
            if i is not None and origem == f"{prefixo}-{i}" and b in transito.PORTAS_LAB:
                os.write(fd, q[14:])
        except OSError:
            pass

    def saida():
        try:
            q = bytes(12) + b"\x08\x00" + os.read(fd, 65535)
            if not transito.valido(q) or q[26:30] != socket.inet_aton(IP):
                return
            i = transito.casa(socket.inet_ntoa(q[30:34]), int.from_bytes(q[36:38], "big"))
            if i is not None:
                canal.sendto(q, f"{prefixo}-{i}")
        except OSError:
            pass

    loop.add_reader(canal, entrada)
    loop.add_reader(fd, saida)
    espelho = pasta / "espelho"
    arquivos = {"/" + str(p.relative_to(espelho)): p for p in espelho.rglob("*") if p.is_file()}
    head = json.loads(arquivos["/head.json"].read_bytes())
    pacote = json.loads(arquivos["/snapshots/catalog-00000003.json"].read_bytes())["items"][0]
    tracker = Tracker([bytes.fromhex(head["catalogMagnet"].split("btih:")[1][:40]),
                       bytes.fromhex(pacote["infoHash"])])
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(pasta / "cliente/tls.pem", pasta / "tls.key")
    def catalogo(_, url):
        return arquivos[url.path].read_bytes()

    def anunciar(host, url):
        if url.path != "/announce":
            raise ValueError
        return tracker.anuncio(host, url.query, (pasta / "so-pares").exists())

    https = await asyncio.start_server(lambda r, w: atender(r, w, catalogo), IP, 8443, ssl=tls)
    http = await asyncio.start_server(lambda r, w: atender(r, w, anunciar), IP, 6969)
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy") and not k.startswith("KMP_")}
    env.update(PYTHONPATH=str(kmp / "KMP"), KMP_SEED_MEMLOG="1", HOME=str(pasta))
    daemon = pasta / "kmp-torrentd"
    daemon.symlink_to(kmp / "build/torrentd/kmp-torrentd-linux-amd64")
    raiz = pasta / "seed"
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-B", kmp / "deploy/kmp-seed/kmp_seed_node.py", "--root", raiz,
        "--public-key", pasta / "cliente/teste.pub", "--sources", pasta / "fontes.txt",
        "--aria2", daemon, "--submissions-repo", "", env=env, stdin=subprocess.DEVNULL)
    fim = asyncio.Event()
    loop.add_reader(0, fim.set)
    ligado = False
    try:
        while not fim.is_set():
            if proc.returncode is not None:
                raise RuntimeError("nó do KMP encerrou")
            if (raiz / "status.json").is_file() and not (pasta / "pronto").exists():
                (pasta / "pronto").touch()
            ativos = any(p.is_socket() for p in caminho.parent.glob(caminho.name[:-3] + "[0-9]*"))
            if ligado and not ativos:
                return
            ligado |= ativos
            await asyncio.sleep(.3)
    finally:
        loop.remove_reader(0)
        http.close()
        https.close()
        if proc.returncode is None:
            proc.terminate()
            await proc.wait()


if __name__ == "__main__":
    alvo = sys.argv[3]
    with open(alvo + "-lab.lock", "a") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            asyncio.run(servir(Path(sys.argv[1]), Path(sys.argv[2]), alvo))
        finally:
            caminho = Path(alvo + "-lab")
            if caminho.is_socket():
                caminho.unlink(missing_ok=True)
