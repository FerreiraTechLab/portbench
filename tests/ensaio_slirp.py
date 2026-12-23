"""T10.5. Medir o SLIRP puro contra dois servidores no loopback, sem CFW."""
from contextlib import ExitStack
from pathlib import Path
import socket
import struct
import tempfile

from test_rede_qemu import A, iniciar, enviar, receber
from test_interrupcoes import ip, vr


def medir():
    with ExitStack() as pilha:
        pasta = pilha.enter_context(tempfile.TemporaryDirectory())
        pilha.enter_context(iniciar(pasta, ["user,ipv6=off", "stream,server=on,addr.type=unix,addr.path=lan"]))
        lan = pilha.enter_context(socket.socket(socket.AF_UNIX))
        lan.connect(str(Path(pasta) / "lan"))
        lan.settimeout(1)
        local, gw = ip.endereco("10.0.2.15"), ip.endereco("10.0.2.2")
        mac = b"\x52\x55" + gw
        enviar(lan, bytes([255])*6 + A + ip.ARP + bytes.fromhex("0001080006040001")
               + A + local + bytes(6) + gw)
        receber(lan)
        for tipo in (socket.SOCK_DGRAM, socket.SOCK_STREAM):
            pares = [pilha.enter_context(socket.socket(socket.AF_INET, tipo)) for _ in range(3)]
            portas = []
            for i, par in enumerate(pares):
                par.bind(("127.0.0.1", 0))
                par.settimeout(2)
                porta = par.getsockname()[1]
                if i == 2:
                    break
                if tipo == socket.SOCK_DGRAM:
                    enviar(lan, mac + A + ip.IP + ip.ipv4_udp(local, gw, 31415, porta, b"teste"))
                    portas.append(par.recvfrom(50)[1][1])
                else:
                    par.listen()
                    molde = A + mac + ip.IP + ip.ipv4_udp(gw, local, porta, 31415, b"")
                    enviar(lan, vr.igd.tcp(molde, 123, 0, 2))
                    c, endereco = par.accept()
                    pilha.enter_context(c)
                    portas.append(endereco[1])
            print(tipo.name, "mesma origem para dois destinos", portas)
            if tipo == socket.SOCK_DGRAM:
                pares[2].sendto(b"terceiro", ("127.0.0.1", portas[0]))
                try:
                    print("UDP de outra porta chegou", receber(lan)[42:50] == b"terceiro")
                except TimeoutError:
                    print("UDP de outra porta sem resposta")
            else:
                print("TCP novo na porta observada, errno", pares[2].connect_ex(("127.0.0.1", portas[0])))


if __name__ == "__main__":
    medir()
