"""E11. Quadros de descoberta, corte e isolamento sem depender do provedor."""
import struct
import unittest
from unittest.mock import Mock

from test_interrupcoes import A, B, canal, rede, vr

v6 = vr.ip6


class IPv6(unittest.TestCase):
    def setUp(self):
        self.r = vr.Roteador(None, dict(rede(50), cenario="dual-stack"))
        self.r.transito.indice = 0
        self.r.transito.publico = self.r.transito.wan = "192.0.2.1"
        self.r.transito.prefixo = "teste"
        self.r.v6 = self.v = v6.Rede6(self.r, vr.enviar)
        self.a, self.b = self.r.vms
        self.x, self.y = canal(), canal()
        self.r.wan = canal()
        self.r.clientes = {self.a: self.x, self.b: self.y}
        self.r.qemu = Mock(pid=1)
        self.r.estado.estado = "ativa"
        self.src = self.v.rede[21].packed

    def enviar(self, destino, dados, proto=17):
        q = v6.pacote(v6.MAC, self.src, destino, proto, dados, 255)
        self.v.receber(q[:6] + A + q[12:], self.a, self.x)

    def test_anuncio_e_vizinho(self):
        self.enviar(v6.TODOS, bytes([133]) + bytes(7), 58)
        ra = self.x.write.call_args.args[0][4:]
        self.assertEqual(ra[54], 134)
        self.assertIn(self.v.prefixo, ra)
        self.assertIn(self.v.dns, ra)
        self.assertEqual(v6.igd.soma(ra[22:54] + struct.pack("!II", len(ra)-54, 58) + ra[54:]), bytes(2))
        self.enviar(v6.TODOS, bytes([135]) + bytes(7) + self.v.servidor, 58)
        self.assertEqual(self.x.write.call_args.args[0][58], 136)
        self.y.write.assert_not_called()

    def test_multicast_e_isolamento(self):
        destino = v6.IPV6("ff02::c").packed
        for isolar, ativo in ((False, True), (True, True), (False, False), (False, True)):
            self.r.isolamento = isolar
            self.r.familia("ipv6", ativo)
            self.y.write.reset_mock()
            self.enviar(destino, v6.udp(4111, 1900, b"M-SEARCH"))
            self.assertEqual(self.y.write.called, ativo and not isolar)
        self.r.wan.write.assert_not_called()
        self.r.liberar(self.a)
        self.assertFalse(self.v.enderecos(self.a))

    def test_dns_e_refletor(self):
        nome = b"\x05teste\x09portbench\x04test\0"
        pergunta = struct.pack("!6H", 1, 256, 1, 0, 0, 0) + nome + struct.pack("!HH", 28, 1)
        self.enviar(self.v.dns, v6.udp(4000, 53, pergunta))
        self.assertTrue(self.x.write.call_args.args[0].endswith(self.v.servidor))
        self.r.familia("ipv6", False)
        self.assertNotIn(self.v.servidor, self.v.resolver(pergunta))
        self.r.familia("ipv6", True)
        self.enviar(self.v.servidor, v6.udp(4000, 7000, b"teste"))
        self.assertIn(b"]:4000", self.x.write.call_args.args[0])
        self.r.rede["cenario"] = "ipv6"
        with self.assertRaises(vr.redes.ErroRede):
            self.r.familia("ipv4", True)

    def test_wan(self):
        self.v.backend = self.v.rota = True
        self.r._internet(True)
        self.v.locais = (v6.ipaddress.IPv6Network("2001:4860::/32"),)
        for ip in ("::1", "fe80::10", "fc00::1", "2001:4860::1", "2002::1", "ff02::c"):
            self.assertFalse(self.v.global_permitido(v6.IPV6(ip).packed))
        destino = v6.IPV6("2606:4700:4700::1111").packed
        for ativa in (True, False):
            self.r._internet(ativa)
            self.r.wan.write.reset_mock()
            self.enviar(destino, v6.udp(4400, 4401, b"teste"))
            self.assertEqual(self.r.wan.write.called, ativa)

    def test_descartes(self):
        """Corte total, cabo e família cortada aparecem nas métricas com motivos distintos."""
        destino = v6.IPV6("2606:4700:4700::1111").packed
        self.v.backend = self.v.rota = True
        self.r._internet(False)
        self.enviar(destino, v6.udp(4400, 443, b"x"))
        self.r.familia("ipv6", False)
        self.enviar(destino, v6.udp(4400, 443, b"x"))
        self.r.familia("ipv6", True)
        self.r._pausa(self.a, True)
        self.enviar(destino, v6.udp(4400, 443, b"x"))
        self.assertEqual(self.r.registro.descartes, dict(corte=1, familia=1, pausa=1))
        self.r.wan.write.assert_not_called()

    def consulta(self, nome, tipo):
        rotulos = b"".join(bytes([len(r)]) + r for r in nome.encode().split(b".")) + b"\0"
        self.x.write.reset_mock()
        self.enviar(self.v.dns, v6.udp(4000, 53, struct.pack("!6H", 7, 256, 1, 0, 0, 0) + rotulos
                                       + struct.pack("!HH", tipo, 1)))
        if not self.x.write.called:
            return None
        return self.x.write.call_args.args[0][4:][62:][3] & 15  # rcode da resposta

    def test_dns_responde_sem_familia(self):
        """Família IPv6 cortada: o DNS da LAN ainda responde na hora (o Dropbear do KNULLI travava)."""
        reverso4 = "2.51.168.192.in-addr.arpa"
        reverso6 = ".".join(reversed("fd42706200020000" + "0" * 15 + "1")) + ".ip6.arpa"
        self.r.familia("ipv6", False)
        self.assertEqual(self.consulta(reverso4, 12), 3)        # NXDOMAIN, reverso privado
        self.assertEqual(self.consulta(reverso6, 12), 3)        # ULA também é privado
        self.assertEqual(self.consulta("example.org", 28), 2)   # SERVFAIL
        self.r.familia("ipv6", True)
        self.r.bloqueios.dns = True
        self.assertEqual(self.consulta(reverso4, 12), 3)
        self.assertIsNone(self.consulta("example.org", 28))     # o bloqueio cala o resto
        self.assertIsNone(self.consulta("teste.portbench.test", 28))
        self.r.bloqueios.dns = False
        self.assertEqual(self.consulta("example.org", 28), 2)   # sem saída externa: SERVFAIL
        self.assertEqual(self.r.registro.descartes, dict(bloqueio=2))
        self.r.wan.write.assert_not_called()
