"""Interrupções programadas, restauração, eventos e métricas (T08.3), sem QEMU e com tempos curtos."""
import asyncio
from pathlib import Path
import socket
import struct
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import roteador as vr
from test_roteador import rede
from test_rede_qemu import A, B

ip = vr.ip
SLIRP = b"\x52\x55\xc0\xa8\x32\x02"


def canal():
    c = Mock()
    c.is_closing.return_value = False
    c.transport.get_write_buffer_size.return_value = 0
    return c


def quadro(destino_mac, destino_ip, dados=b"x"):
    return destino_mac + A + ip.IP + ip.ipv4_udp(socket.inet_aton("192.168.50.25"), socket.inet_aton(destino_ip),
                                                 41000, 9000, dados)


class Interrupcoes(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.r = vr.Roteador(None, rede(50))
        self.r.qemu = Mock(pid=1)
        self.r.estado.estado = "ativa"
        self.r.filtro.locais = ()
        self.a, self.b = self.r.vms
        self.r.wan = canal()

    def pedir(self, acao, vm=None, valor=None):
        return self.r.pedido(acao, vm, valor)

    def eventos(self):
        return [(e["tipo"], e["valor"] if not isinstance(e["valor"], dict) else e["valor"].get("estado"), e["origem"])
                for e in self.pedir("eventos", valor=0)["eventos"]]

    async def test_corte_com_restauracao(self):
        d = self.pedir("interromper", valor=dict(duracao=0.1, em=0))
        self.assertFalse(d["internet_permitida"])
        self.assertEqual([(i["alvo"], i["estado"]) for i in d["interrupcoes"]], [("internet", "ativa")])
        await asyncio.sleep(.2)
        d = self.pedir("estado")
        self.assertTrue(d["internet_permitida"])
        self.assertEqual(d["interrupcoes"], [])
        self.assertEqual(self.eventos(), [
            ("interrupcao", "agendada", "manual"), ("internet", False, "agendada"),
            ("interrupcao", "ativa", "agendada"), ("internet", True, "restauracao"),
            ("interrupcao", "encerrada", "restauracao")])
        t = [e["t"] for e in self.pedir("eventos", valor=0)["eventos"]]
        self.assertAlmostEqual(t[3] - t[1], .1, delta=.05)  # a queda durou o que foi pedido

    async def test_agendada_e_estado_anterior(self):
        self.pedir("internet", valor=False)  # já cortada à mão
        self.pedir("interromper", valor=dict(duracao=0.1, em=0.1))
        self.assertEqual(self.pedir("estado")["interrupcoes"][0]["estado"], "agendada")
        await asyncio.sleep(.35)
        self.assertFalse(self.pedir("estado")["internet_permitida"])  # volta ao que era antes, não ao padrão

    async def test_cabo_do_console(self):
        with self.assertRaises(vr.redes.ErroRede) as e:
            self.pedir("interromper", self.a, dict(duracao=1, em=0))
        self.assertEqual(e.exception.codigo, "vm_desligada")
        self.r.clientes[self.a] = canal()
        d = self.pedir("interromper", self.a, dict(duracao=0.1, em=0))
        self.assertTrue(d["clientes"][0]["suspensa"])
        self.assertTrue(d["internet_permitida"])
        with self.assertRaises(vr.redes.ErroRede) as e:
            self.pedir("interromper", self.a, dict(duracao=1, em=0))
        self.assertEqual(e.exception.codigo, "conflito")
        self.pedir("interromper", valor=dict(duracao=0.1, em=0))  # outro alvo, ao mesmo tempo
        await asyncio.sleep(.2)
        d = self.pedir("estado")
        self.assertFalse(d["clientes"][0]["suspensa"])
        self.assertTrue(d["internet_permitida"])

    async def test_vm_sai_antes_do_inicio(self):
        self.r.clientes[self.a] = canal()
        self.pedir("interromper", self.a, dict(duracao=1, em=0.05))
        del self.r.clientes[self.a]
        await asyncio.sleep(.1)
        self.assertEqual(self.pedir("estado")["interrupcoes"], [])
        self.assertIn(("interrupcao", "cancelada", "agendada"), self.eventos())

    async def test_restaurar(self):
        self.r.clientes[self.a] = canal()
        self.pedir("internet", valor=False)
        self.pedir("pausa", self.a, True)
        self.pedir("enlace", None, dict(direcao="envio", ajustes={"perda_pct": 50}))
        self.pedir("bloqueio", valor=dict(tipo="udp", ativo=True, dominio=None))
        self.pedir("interromper", valor=dict(duracao=0.1, em=0.05))
        d = self.pedir("restaurar")
        self.assertTrue(d["internet_permitida"])
        self.assertEqual((d["interrupcoes"], d["enlace_wan"], d["bloqueios"]["udp"], d["clientes"][0]["suspensa"]),
                         ([], {}, False, False))
        await asyncio.sleep(.2)
        self.assertTrue(self.pedir("estado")["internet_permitida"])  # a agendada foi cancelada

    async def test_restaurar_cenario_sem_saida(self):
        r = vr.Roteador(None, {**rede(50), "cenario": "lan-offline"})
        r.qemu, r.estado.estado = Mock(pid=1), "ativa"
        r.pedido("internet", valor=True)
        self.assertFalse(r.pedido("restaurar")["internet_permitida"])

    def test_valores(self):
        for valor in (dict(duracao=0, em=0), dict(duracao=-1, em=0), dict(duracao=True, em=0),
                      dict(duracao=90000, em=0), dict(duracao=1, em=-1), dict(duracao="1", em=0), dict(duracao=1)):
            with self.assertRaises(vr.redes.ErroRede, msg=valor):
                self.pedir("interromper", valor=valor)
        with self.assertRaises(vr.redes.ErroRede):
            self.pedir("eventos", valor=-1)

    async def test_eventos_desde(self):
        self.pedir("internet", valor=False)
        self.pedir("internet", valor=True)
        eventos = self.pedir("eventos", valor=1)["eventos"]
        self.assertEqual([e["valor"] for e in eventos], [True])


class Metricas(unittest.IsolatedAsyncioTestCase):
    async def test_trafego_e_descartes(self):
        r = vr.Roteador(None, rede(50))
        r.qemu, r.estado.estado = Mock(pid=1), "ativa"
        r.filtro.locais = ()
        a, b = r.vms
        r.pendentes[a] = True
        r.wan, r.clientes[b] = canal(), canal()

        async def mandar(*quadros):
            leitor = asyncio.StreamReader()
            for q in quadros:
                leitor.feed_data(struct.pack("!I", len(q)) + q)
            leitor.feed_eof()
            r.pendentes[a] = True
            await r.cliente(a, leitor, canal())

        lan, wan = quadro(B, "192.168.50.19"), quadro(SLIRP, "1.1.1.1")
        await mandar(lan, wan)
        r.pedido("internet", valor=False)
        await mandar(wan, wan)
        m = r.pedido("eventos", valor=0)["metricas"]
        nome_a, nome_b = r.vms[a]["nome"], r.vms[b]["nome"]
        self.assertEqual(m["trafego"][nome_a]["enviados"], dict(quadros=4, bytes=4 * len(lan)))
        self.assertEqual(m["trafego"][nome_b]["recebidos"]["quadros"], 1)
        self.assertEqual(m["trafego"]["wan"]["enviados"]["quadros"], 1)
        self.assertEqual(m["descartes"], {"corte": 2})
        r.pedido("pausa", b, True)
        await mandar(lan)  # o destino está com o cabo desligado
        self.assertEqual(r.pedido("eventos", valor=0)["metricas"]["descartes"]["pausa"], 1)
        tipos = [(e["tipo"], e["valor"]) for e in r.pedido("eventos", valor=0)["eventos"]]
        self.assertEqual(tipos.count(("conexao", True)), 3)
        self.assertEqual(tipos.count(("conexao", False)), 3)


if __name__ == "__main__":
    unittest.main()
