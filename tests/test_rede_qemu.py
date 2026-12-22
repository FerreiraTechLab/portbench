"""Prova de LAN do E01. QEMU sem discos, sockets Unix e TCP local."""

import contextlib
import os
import select
import shutil
import socket
import struct
import subprocess
import tempfile
import unittest

QEMU = shutil.which("qemu-system-aarch64")
BROADCAST = b"\xff" * 6
A = bytes.fromhex("525400000001")
B = bytes.fromhex("525400000002")


def udp(mac, dados, origem=4000, destino=4000, ip="192.168.50.10"):
    segmento = struct.pack("!4H", origem, destino, 8 + len(dados), 0) + dados
    cab = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(segmento), 1, 0,
                      64, 17, 0, socket.inet_aton(ip), BROADCAST[:4])
    soma = sum(struct.unpack("!10H", cab))
    while soma >> 16:
        soma = (soma & 65535) + (soma >> 16)
    cab = cab[:10] + struct.pack("!H", 65535 - soma) + cab[12:]
    return BROADCAST + mac + b"\x08\x00" + cab + segmento


def descobrir(mac):
    bootp = struct.pack("!4BIHH", 1, 1, 6, 0, mac[-1], 0, 0x8000)
    bootp = (bootp + bytes(16) + mac).ljust(236, b"\0")
    opcoes = bytes.fromhex("63825363 350101 ff")
    return udp(mac, (bootp + opcoes).ljust(300, b"\0"), 68, 67, "0.0.0.0")


def enviar(canal, quadro):
    canal.sendall(struct.pack("!I", len(quadro)) + quadro)


def receber(canal):
    def ler(n):
        dados = bytearray()
        while len(dados) < n:
            parte = canal.recv(n - len(dados))
            if not parte:
                raise EOFError("QEMU fechou a conexão")
            dados.extend(parte)
        return bytes(dados)

    return ler(struct.unpack("!I", ler(4))[0])


@contextlib.contextmanager
def iniciar(pasta, redes):
    args = [QEMU, "-M", "none", "-nodefaults", "-display", "none",
            "-qmp", "stdio"]
    for i, rede in enumerate(redes):
        args.extend(["-netdev", f"{rede},id=n{i}", "-netdev",
                     f"hubport,id=h{i},hubid=0,netdev=n{i}"])
    with subprocess.Popen(args, cwd=pasta, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            # A saudação QMP só chega depois da criação dos backends.
            if not select.select([proc.stdout], [], [], 5)[0] or not proc.stdout.readline():
                raise RuntimeError("QEMU não iniciou")
            yield proc
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            if proc.returncode:
                raise RuntimeError(proc.stderr.read().decode())


@unittest.skipUnless(os.environ.get("PORTBENCH_TESTE_REDE") == "1",
                     "integração opcional com QEMU e sockets locais")
@unittest.skipUnless(QEMU, "QEMU ARM64 ausente")
class RedeQemu(unittest.TestCase):
    def test_lan(self):
        with contextlib.ExitStack() as pilha:
            pasta = pilha.enter_context(tempfile.TemporaryDirectory())
            links = [f"stream,addr.type=unix,addr.path=vm{i}" for i in range(2)]
            with socket.socket() as reserva:
                reserva.bind(("127.0.0.1", 0))
                porta_ssh = reserva.getsockname()[1]
            vr = ["user,restrict=on,ipv6=off,net=192.168.50.0/24,"
                  f"hostfwd=tcp:127.0.0.1:{porta_ssh}-192.168.50.15:22"]
            pilha.enter_context(iniciar(pasta, vr + [s + ",server=on" for s in links]))
            clientes = []
            for i, link in enumerate(links):
                porta = f"cliente{i}"
                pilha.enter_context(iniciar(pasta, [
                    link + ",server=off",
                    f"stream,addr.type=unix,addr.path={porta},server=on",
                ]))
                local = pilha.enter_context(socket.socket(socket.AF_UNIX))
                local.settimeout(3)
                local.connect(os.path.join(pasta, porta))
                clientes.append(local)
            a, b = clientes
            for origem, destino, mac in ((a, b, A), (b, a, B)):
                quadro = udp(mac, b"partida-portbench")
                enviar(origem, quadro)
                self.assertEqual(receber(destino), quadro)

            ofertas = {}
            for origem, destino, mac in ((a, b, A), (b, a, B)):
                pedido = descobrir(mac)
                enviar(origem, pedido)
                self.assertEqual(receber(destino), pedido)
                oferta = receber(origem)
                self.assertEqual(oferta[34:38], struct.pack("!HH", 67, 68))
                self.assertEqual(oferta[70:76], mac)
                self.assertEqual(oferta[58:61], bytes([192, 168, 50]))
                self.assertEqual(receber(destino), oferta)
                ofertas[mac] = oferta[58:62]
            self.assertEqual(ofertas, {A: socket.inet_aton("192.168.50.15"),
                                       B: socket.inet_aton("192.168.50.16")})

            # O VR antecipa os dois DISCOVER. Repetir na ordem inversa
            # representa as VMs iniciando depois dessa preparação.
            for origem, destino, mac in ((b, a, B), (a, b, A)):
                pedido = descobrir(mac)
                enviar(origem, pedido)
                self.assertEqual(receber(destino), pedido)
                oferta = receber(origem)
                self.assertEqual(receber(destino), oferta)
                self.assertEqual(oferta[58:62], ofertas[mac])

            # Simular o ARP do primeiro console e observar o início do TCP.
            # Não há sshd: a prova termina no SYN destinado à porta 22.
            alvo = socket.inet_aton("192.168.50.15")
            with socket.create_connection(("127.0.0.1", porta_ssh), timeout=3):
                quadro = receber(a)
                if quadro[12:14] == b"\x08\x06":
                    self.assertEqual(quadro[38:42], alvo)
                    gateway = quadro[6:12]
                    resposta = gateway + A + quadro[12:20] + b"\x00\x02"
                    enviar(a, resposta + A + alvo + gateway + quadro[28:32])
                    quadro = receber(a)
                self.assertEqual(quadro[:6], A)
                self.assertEqual(quadro[23], 6)
                self.assertEqual(quadro[30:34], alvo)
                self.assertEqual(quadro[36:38], struct.pack("!H", 22))
                self.assertTrue(quadro[47] & 2)


if __name__ == "__main__":
    unittest.main()
