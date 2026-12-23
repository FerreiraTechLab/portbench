"""E12 sem VM. Sockets de publicação substituídos pelo monitor de teste."""
import socket
import struct
import unittest
from unittest.mock import Mock

from test_interrupcoes import A, ip, rede, vr

p = vr.portas


class Mapeamentos(unittest.TestCase):
    def setUp(self):
        r = rede(50)
        r["vinculos"][0]["ssh_porta"] = 2222
        self.vr = vr.Roteador(None, r)
        self.vr.qemu = Mock(pid=1)
        self.vr.estado.estado = "ativa"
        self.vr.monitor = Mock()
        self.a, self.b = self.vr.vms
        self.s = self.vr.portas
        self.igd = self.vr.igd
        self.local = socket.inet_aton("192.168.50.25")

    def servico(self, nome, estado):
        return self.vr.pedido("servico", valor=dict(nome=nome, estado=estado))

    def test_ssdp(self):
        q = bytes(6) + A + ip.IP + ip.ipv4_udp(self.local, vr.igd.GRUPO, 4242, 1900, b"M-SEARCH * HTTP/1.1\r\n")
        self.assertEqual(list(self.igd.responder(self.a, q)), [])
        self.servico("upnp", True)
        self.assertIn(b"NOTIFY", next(self.igd.anuncios()))
        self.assertIn(b"http://192.168.50.2:5000/igd.xml", next(self.igd.responder(self.a, q)))
        for modo in p.MODOS[1:]:
            self.servico("ssdp", modo)
            self.assertEqual(len(list(self.igd.responder(self.a, q))), 2)
        self.servico("upnp", False)
        self.assertFalse(self.s.cfg["upnp"])

    def soap(self, acao, **args):
        xml = "".join(f"<New{k}>{v}</New{k}>" for k, v in args.items())
        return self.s.soap(self.a, (f'<Envelope xmlns="{p.SOAP}"><Body><{acao} xmlns="{p.WAN}">'
                                     f'{xml}</{acao}></Body></Envelope>').encode())

    def test_soap(self):
        self.servico("upnp", True)
        args = dict(InternalClient="192.168.50.25", Protocol="TCP", ExternalPort=12345,
                    InternalPort=23456, Enabled=1, LeaseDuration=120)
        for _ in range(2):
            self.assertEqual(self.soap("AddPortMapping", **args)[0], 200)
        self.vr.monitor.assert_called_once_with("hostfwd_add nat tcp:127.0.0.1:12345-192.168.50.25:23456", True)
        self.assertIn(b"127.0.0.1", self.soap("GetExternalIPAddress")[1])
        self.assertIn(b"23456", self.soap("GetGenericPortMappingEntry", PortMappingIndex=0)[1])
        self.assertEqual(self.soap("DeletePortMapping", **args)[0], 200)
        self.assertFalse(self.s.regras)
        for campo, valor in (("InternalClient", "192.168.50.19"), ("InternalPort", 2222), ("ExternalPort", 80)):
            self.assertEqual(self.soap("AddPortMapping", **{**args, campo: valor})[0], 500)
        self.assertEqual(self.s.soap(self.a, b"<x>")[0], 500)
        self.assertFalse(self.s.regras)

    def test_natpmp(self):
        d = struct.pack("!BBHHHI", 0, 1, 0, 3456, 4567, 60)
        self.assertIsNone(self.s.datagrama(self.a, d))
        self.servico("natpmp", True)
        self.assertEqual(self.s.datagrama(self.a, bytes(2))[-4:], socket.inet_aton("127.0.0.1"))
        self.assertEqual(self.s.datagrama(self.a, d)[8:], d[4:])
        self.assertEqual(self.s.datagrama(self.b, d)[3], 2)
        self.s.regras["UDP", 4567]["fim"] = 0
        self.s.limpar()
        self.assertFalse(self.s.regras)
        self.s.datagrama(self.a, d)
        self.vr.liberar(self.a)
        self.assertFalse(self.s.regras)

    def test_udp_so_responde_a_fluxo_publicado(self):
        self.servico("natpmp", True)
        self.s.mapear(self.a, "natpmp", "UDP", 12345, 23456, 60)
        gw = self.vr.filtro.gateway
        ida = A + bytes(6) + ip.IP + ip.ipv4_udp(gw, self.local, 34567, 12345, b"pedido")
        volta = bytes(6) + A + ip.IP + ip.ipv4_udp(self.local, gw, 12345, 34567, b"resposta")
        self.assertFalse(self.s.permite(self.a, volta, False))
        self.assertTrue(self.s.permite(self.a, ida, True))
        self.assertTrue(self.s.permite(self.a, volta, False))
        self.assertFalse(self.s.permite(self.b, volta, False))
        self.vr.bloqueios.udp = True
        self.assertFalse(self.s.permite(self.a, volta, False))
        self.vr.bloqueios.udp = False
        self.vr.pedido("restaurar")
        self.assertFalse(self.s.permite(self.a, volta, False))

    def test_pcp(self):
        self.servico("natpmp", True)
        d = struct.pack("!BBHI", 2, 1, 0, 600) + p.IPV4 + self.local + bytes(12) + struct.pack("!B3xHH16x", 6, 3444, 4555)
        self.assertEqual(self.s.datagrama(self.b, d)[3], 12)
        resposta = self.s.datagrama(self.a, d)
        self.assertEqual(resposta[:8], b"\x02\x81" + d[2:8])
        self.assertEqual(resposta[24:44], d[24:44])
        self.assertEqual(self.s.datagrama(self.a, d[:24] + b"x" + d[25:])[3], 2)
        self.servico("natpmp", False)
        self.assertFalse(self.s.regras)
