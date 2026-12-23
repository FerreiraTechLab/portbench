"""Troca de ponto na mesma LAN e confirmação explícita pela aplicação."""
import asyncio
import socket
import unittest
from unittest.mock import Mock

from test_interrupcoes import A, B, canal, ip, rede, vr


def sonda(dados):
    return B + A + ip.IP + ip.ipv4_udp(socket.inet_aton("192.168.50.25"), socket.inet_aton("192.168.50.26"),
                                       41000, 32309, dados)


class EasyMesh(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.r = vr.Roteador(None, dict(rede(50), cenario="easymesh"))
        self.r.qemu = Mock(pid=1)
        self.r.estado.estado = "ativa"
        self.a, self.b = self.r.vms
        self.r.clientes = {self.a: canal(), self.b: canal()}
        self.r.concessoes.update(self.r.clientes)

    def mover(self, duracao=.03):
        return self.r.pedido("mover", self.a, dict(ponto="ap2", duracao=duracao))

    def ponto(self, ativo):
        return self.r.pedido("ponto", valor=dict(ponto="ap2", ativo=ativo))

    async def test_sessao(self):
        antes = self.r.pedido("estado")["clientes"][0]
        self.assertTrue(self.mover()["clientes"][0]["suspensa"])
        self.r.mesh.perder(self.a)
        await asyncio.sleep(.06)
        depois = self.r.pedido("estado")["clientes"][0]
        self.assertFalse(depois["suspensa"])
        self.assertEqual(depois["ponto"], "ap2")
        for chave in ("mac", "ipv4"):
            self.assertEqual(antes[chave], depois[chave])
        t = depois["troca"]
        self.assertGreater(t["interrupcao_ms"], 20)
        self.assertEqual(t["perdidos"], 1)
        for msg in (b"PB09!0001", b"PB09?0002", b"PB09!0001"):
            self.r.mesh.observar(self.a, sonda(msg))
        self.assertIsNone(t["recuperacao_aplicacao_ms"])
        self.r.mesh.observar(self.a, sonda(b"PB09!0002"))
        self.assertIsNotNone(t["recuperacao_aplicacao_ms"])
        self.assertEqual([e["tipo"] for e in self.r.registro.lista()], ["troca", "reassociacao", "recuperacao"])

    async def test_ponto(self):
        self.ponto(False)
        with self.assertRaises(vr.redes.ErroRede):
            self.mover()
        self.ponto(True)
        self.mover(0)
        a, b = self.ponto(False)["clientes"]
        self.assertTrue(a["suspensa"])
        self.assertFalse(b["suspensa"])
        self.r.pedido("pausa", self.a, True)
        self.assertTrue(self.ponto(True)["clientes"][0]["suspensa"])

    async def test_conflito_e_restauracao(self):
        for valor in (-1, float("nan"), True):
            with self.assertRaises(vr.redes.ErroRede):
                self.mover(valor)
        self.mover()
        with self.assertRaises(vr.redes.ErroRede):
            self.ponto(False)
        with self.assertRaises(vr.redes.ErroRede):
            self.r.pedido("interromper", self.a, dict(duracao=1, em=0))
        self.r.pedido("restaurar")
        await asyncio.sleep(.06)
        self.assertEqual(self.r.mesh.ponto(self.a), "ap1")
        self.assertFalse(self.r.mesh.trocas)
