"""Política de saída da sonda, sem QEMU nem sockets."""
import socket
import unittest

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
