"""Condições do enlace (T08.2) sem QEMU: filas com relógio real curto e o comutador com canais falsos."""
import asyncio
from pathlib import Path
import random
import socket
import struct
import sys
import time
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import enlace
import roteador as vr
from test_roteador import rede
from test_rede_qemu import A, B

ip = vr.ip
SEM = dict.fromkeys(enlace.LIMITES, 0)


class Configuracao(unittest.TestCase):
    def test_edicao_parcial_e_limpeza(self):
        e = enlace.Enlaces()
        e.configurar("vm", "envio", {"latencia_ms": 50})
        e.configurar("vm", "envio", {"perda_pct": 2.5})
        self.assertEqual(e.resumo("vm"), {"envio": {**SEM, "latencia_ms": 50, "perda_pct": 2.5}})
        e.configurar("vm", "envio", {"latencia_ms": 0, "perda_pct": 0})
        self.assertEqual(e.resumo("vm"), {})  # tudo zero: a fila some e o quadro passa direto
        e.configurar(None, "recepcao", {"banda_kbps": 512})
        e.configurar(None, "recepcao", {})
        self.assertEqual(e.resumo(None), {})

    def test_valores_invalidos(self):
        e = enlace.Enlaces()
        for direcao, ajustes in (("ida", {}), ("envio", {"atraso": 1}), ("envio", {"latencia_ms": -1}),
                                 ("envio", {"latencia_ms": 1.5}), ("envio", {"perda_pct": 101}),
                                 ("envio", {"latencia_ms": True}), ("envio", {"banda_kbps": "10"}),
                                 ("envio", {"jitter_ms": 60001}), ("envio", [])):
            with self.assertRaises(enlace.redes.ErroRede, msg=(direcao, ajustes)):
                e.configurar("vm", direcao, ajustes)
        self.assertEqual(e.resumo("vm"), {})


class Fila(unittest.IsolatedAsyncioTestCase):
    async def entregas(self, config, quadros, espera):
        chegadas = []
        inicio = time.monotonic()
        f = enlace.Fila({**SEM, **config})
        for q in quadros:
            f.passar(q, lambda x: chegadas.append((x, time.monotonic() - inicio)))
        await asyncio.sleep(espera)
        return chegadas

    async def test_sem_efeito_entrega_na_hora(self):
        f = enlace.Fila(dict(SEM))
        chegou = []
        f.passar(b"q", chegou.append)
        self.assertEqual(chegou, [b"q"])

    async def test_perda(self):
        random.seed(7)
        self.assertEqual(await self.entregas({"perda_pct": 100}, [b"q"] * 50, 0), [])
        n = len(await self.entregas({"perda_pct": 30}, [b"q"] * 2000, 0))
        self.assertTrue(1250 < n < 1550, n)

    async def test_latencia_e_ordem_com_jitter(self):
        quadros = [bytes([i]) for i in range(40)]
        chegadas = await self.entregas({"latencia_ms": 60, "jitter_ms": 30}, quadros, .25)
        self.assertEqual([q for q, _ in chegadas], quadros)  # o jitter não reordena
        tempos = [t for _, t in chegadas]
        self.assertGreaterEqual(min(tempos), .025)
        self.assertLess(max(tempos), .2)

    async def test_banda(self):
        # 10 quadros de 1250 bytes a 1000 kbit/s: 10 ms cada, o último em ~100 ms.
        chegadas = await self.entregas({"banda_kbps": 1000}, [bytes(1250)] * 10, .3)
        self.assertEqual(len(chegadas), 10)
        self.assertGreaterEqual(chegadas[-1][1], .09)
        self.assertLess(chegadas[-1][1], .2)
        self.assertLess(chegadas[0][1], .05)

    async def test_fila_limitada(self):
        chegadas = await self.entregas({"latencia_ms": 20}, [b"q"] * 1100, .2)
        self.assertEqual(len(chegadas), 1024)

    async def test_cancelar(self):
        f = enlace.Fila({**SEM, "latencia_ms": 30})
        chegou = []
        f.passar(b"q", chegou.append)
        f.cancelar()
        await asyncio.sleep(.06)
        self.assertEqual(chegou, [])


def quadro(destino_mac, destino_ip, dados=b"x"):
    return destino_mac + A + ip.IP + ip.ipv4_udp(socket.inet_aton("192.168.50.25"), socket.inet_aton(destino_ip),
                                                 41000, 9000, dados)


class Separacao(unittest.IsolatedAsyncioTestCase):
    """O enlace da WAN não toca a LAN; o do cliente vale para as duas."""

    def canal(self):
        c = Mock()
        c.is_closing.return_value = False
        c.transport.get_write_buffer_size.return_value = 0
        return c

    async def enviar(self, alvo, direcao, ajustes):
        r = vr.Roteador(None, rede(50))
        r.filtro.locais = ()
        a, b = r.vms
        r.pendentes[a] = True
        r.wan, r.clientes[b] = self.canal(), self.canal()
        r.enlaces.configurar(a if alvo == "cliente" else None, direcao, ajustes)
        leitor = asyncio.StreamReader()
        for q in (quadro(B, "192.168.50.19"), quadro(b"\x52\x55\xc0\xa8\x32\x02", "1.1.1.1")):
            leitor.feed_data(struct.pack("!I", len(q)) + q)
        leitor.feed_eof()
        await r.cliente(a, leitor, self.canal())
        return r.wan.write.call_count, r.clientes[b].write.call_count

    async def test_perda_total(self):
        self.assertEqual(await self.enviar("wan", "envio", {"perda_pct": 100}), (0, 1))
        self.assertEqual(await self.enviar("cliente", "envio", {"perda_pct": 100}), (0, 0))
        self.assertEqual(await self.enviar("wan", "recepcao", {"perda_pct": 100}), (1, 1))

    async def test_wan_vazia_sem_efeito(self):
        self.assertEqual(await self.enviar("wan", "envio", {}), (1, 1))


if __name__ == "__main__":
    unittest.main()
