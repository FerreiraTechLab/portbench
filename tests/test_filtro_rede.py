"""Política de saída da sonda, sem QEMU nem sockets."""
from pathlib import Path
import socket
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import rede_ipv4 as ip
from ensaio_rede import permitir
from test_rede_qemu import A, descobrir, udp


def tcp(destino, porta, origem=34000):
    quadro = bytearray(udp(A, bytes(20), origem, porta))
    quadro[23] = 6
    quadro[30:34] = socket.inet_aton(destino)
    quadro[47] = 0x10
    return quadro


class Filtro(unittest.TestCase):
    def test_controle(self):
        for online in (True, False):
            self.assertTrue(permitir(descobrir(A), online))
            self.assertTrue(permitir(tcp("192.168.50.2", 35000, 22), online))
            self.assertFalse(permitir(tcp("192.168.50.2", 443), online))

    def test_sonda(self):
        sonda = tcp("1.1.1.1", 443)
        self.assertTrue(permitir(sonda, True))
        self.assertFalse(permitir(sonda, False))
        self.assertTrue(permitir(tcp("1.1.1.1", 80), True))
        for ip in ("127.0.0.1", "100.64.0.1", "169.254.1.1", "224.0.0.1", "10.0.0.1"):
            self.assertFalse(permitir(tcp(ip, 443), True))
        dns = tcp("192.168.50.3", 53)
        self.assertTrue(permitir(dns, True))
        dns[23] = 17
        self.assertTrue(permitir(dns, True))
        self.assertFalse(permitir(dns, False))
        retorno = tcp("192.168.50.15", 45000, 443)
        retorno[26:30] = socket.inet_aton("1.1.1.1")
        self.assertTrue(permitir(retorno, True, retorno=True))
        self.assertFalse(permitir(retorno, False, retorno=True))
        self.assertFalse(permitir(tcp("192.168.100.1", 443), True))
        self.assertFalse(permitir(sonda[:37], True))
        sonda[20] = 0x20
        self.assertFalse(permitir(sonda, True))


class DnsSemInternet(unittest.TestCase):
    """O .3 responde na hora com a internet cortada, como o roteador de casa sem WAN."""

    DNS = socket.inet_aton("192.168.50.3")

    def consulta(self, nome, tipo=12, flags=b"\x01\x00"):
        rotulos = b"".join(bytes([len(r)]) + r.encode() for r in nome.split("."))
        pedido = b"\xbe\xef" + flags + b"\0\1" + bytes(6) + rotulos + b"\0" + struct.pack("!2H", tipo, 1)
        q = bytearray(udp(A, pedido, 41000, 53, "192.168.50.15"))
        q[:6] = b"\x52\x55" + self.DNS
        q[30:34] = self.DNS
        return bytes(q)

    def responder(self, *args, **kw):
        r = ip.resposta_dns_offline(self.consulta(*args, **kw), self.DNS)
        self.assertIsNotNone(r)
        self.assertEqual((r[:6], r[6:12], r[26:30], r[30:34]), (A, b"\x52\x55" + self.DNS, self.DNS,
                                                                  socket.inet_aton("192.168.50.15")))
        self.assertEqual(struct.unpack("!2H", r[34:38]), (53, 41000))
        self.assertEqual(sum(struct.unpack("!10H", r[14:34])) % 65535, 0)  # soma do IPv4
        return r[42:]

    def test_reverso_privado_nxdomain(self):
        for nome in ("2.50.168.192.in-addr.arpa", "1.0.0.10.IN-ADDR.ARPA", "168.192.in-addr.arpa"):
            d = self.responder(nome)
            self.assertEqual(d[:2], b"\xbe\xef")
            self.assertEqual((d[2], d[3] & 15), (0x81, 3))  # resposta com RD copiado; NXDOMAIN

    def test_resto_servfail(self):
        for nome, tipo in (("github.com", 1), ("8.8.8.8.in-addr.arpa", 12), ("github.com", 28)):
            d = self.responder(nome, tipo)
            self.assertEqual(d[3] & 15, 2)
            self.assertEqual(d[4:12], b"\0\1" + bytes(6))

    def test_ignora_o_que_nao_e_consulta(self):
        q = self.consulta("github.com", 1)
        self.assertIsNone(ip.resposta_dns_offline(self.consulta("a.b", flags=b"\x81\x80"), self.DNS))
        self.assertIsNone(ip.resposta_dns_offline(q[:50], self.DNS))
        outro = bytearray(q)
        outro[30:34] = socket.inet_aton("1.1.1.1")
        self.assertIsNone(ip.resposta_dns_offline(bytes(outro), self.DNS))
        outro = bytearray(q)
        outro[23] = 6
        self.assertIsNone(ip.resposta_dns_offline(bytes(outro), self.DNS))
