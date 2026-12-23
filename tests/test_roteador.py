"""Contratos do VR e integração opcional com dois QEMUs sem discos."""
from concurrent.futures import ThreadPoolExecutor
import asyncio
import os
from pathlib import Path
import struct
import signal
import socket
import sys
import tempfile
import time
import unittest
import uuid
from unittest.mock import Mock

from ensaio_lpd import BUSCA

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import roteador as vr
from test_rede_qemu import A, B, QEMU, descobrir, enviar, receber, udp

ip = vr.ip


def rede(n):
    return dict(id=uuid.uuid4().hex, nome=f"rede{n}", cenario="domestica",
                subrede=f"192.168.{n}.0/24", dhcp=dict(inicio=f"192.168.{n}.15", fim=f"192.168.{n}.30"),
                vinculos=[dict(id=uuid.uuid4().hex, mac=mac.hex(":"), nome=f"teste{i}",
                               ipv4=f"192.168.{n}.{i}", ssh_porta=None, biblioteca="/tmp")
                          for mac, i in ((A, 25), (B, 19))])


def pedir(mac, reserva):
    q = descobrir(mac)
    return q[:284] + bytes([3, 50, 4]) + reserva + b'\xff'


def anuncios():
    lpd = (b"BT-SEARCH * HTTP/1.1\r\nHost: 239.192.152.143:6771\r\nPort: 6881\r\n"
           b"Infohash: " + b"a" * 40 + b"\r\ncookie: teste\r\n\r\n\r\n")
    for grupo, porta, dados in (("239.192.152.143", 6771, lpd), ("239.255.255.250", 1900, BUSCA)):
        destino = ip.endereco(grupo)
        mac = bytes.fromhex("01005e") + bytes([destino[1] & 127]) + destino[2:]
        yield mac + A + ip.IP + ip.ipv4_udp(ip.endereco("192.168.50.25"), destino, 41000, porta, dados)


class Multicast(unittest.IsolatedAsyncioTestCase):
    async def test_sem_envio_ao_host(self):
        # Observar a escrita na fronteira com o SLIRP, sem abrir sockets físicos.
        for online in (False, True):
            r = vr.Roteador(None, rede(50))
            r.filtro.locais = ()
            r.estado.permitida = online
            a, b = r.vms
            r.pendentes[a] = True
            r.wan, r.clientes[b] = Mock(), Mock()
            for canal in (r.wan, r.clientes[b]):
                canal.is_closing.return_value = False
                canal.transport.get_write_buffer_size.return_value = 0
            leitor = asyncio.StreamReader()
            for q in anuncios():
                leitor.feed_data(struct.pack("!I", len(q)) + q)
            leitor.feed_eof()
            await r.cliente(a, leitor, Mock())
            self.assertEqual([c.args[0][4:] for c in r.clientes[b].write.call_args_list], list(anuncios()))
            r.wan.write.assert_not_called()


class Politica(unittest.TestCase):
    def test_dhcp(self):
        gateway = ip.endereco("192.168.50.2")
        reservado = ip.endereco("192.168.50.25")
        for q, tipo in ((descobrir(A), 2), (pedir(A, reservado), 5), (pedir(A, gateway), 6)):
            resposta = ip.resposta_dhcp(q, A, reservado, gateway)
            opts = ip.opcoes(resposta[282:])
            self.assertEqual(opts[53], bytes([tipo]))
            if tipo != 6:
                self.assertEqual(opts[3], gateway)
                self.assertEqual(opts[6], ip.endereco("192.168.50.3"))
        self.assertIsNone(ip.resposta_dhcp(descobrir(B), A, reservado, gateway))

    def test_dns_configurado(self):
        resposta = ip.resposta_dhcp(descobrir(A), A, ip.endereco("192.168.50.90"),
                                    ip.endereco("192.168.50.2"), ip.endereco("1.1.1.1"))
        self.assertEqual(ip.opcoes(resposta[282:])[6], ip.endereco("1.1.1.1"))

    def test_troca_de_rotas(self):
        politica = ip.Politica(rede(50))
        q = udp(A, bytes(12))
        for destino in ("192.168.100.1", "100.64.0.1", "127.0.0.1", "224.0.0.1", "1.1.1.1"):
            pacote = q[:30] + ip.endereco(destino) + q[34:]
            politica.locais = ip.redes_locais([dict(dst="1.1.1.0/24", scope="link")])
            self.assertFalse(politica.permite(pacote, True))
            politica.locais = ip.redes_locais([dict(dst="1.1.1.1", type="local")])
            self.assertFalse(politica.permite(pacote, True))
            politica.locais = ()
            self.assertEqual(politica.permite(pacote, True), destino == "1.1.1.1")
            self.assertFalse(politica.permite(pacote, False))


@unittest.skipUnless(QEMU and os.getenv("PORTBENCH_TESTE_REDE") == "1", "integração com QEMU")
class Integracao(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = tmp.name

    def gerente(self, n):
        g = vr.Gerente(rede(n), self.base)
        self.addCleanup(self.parado, g)
        return g

    def parado(self, g):
        for _ in range(80):
            if g.comando("estado")["estado"] == "parada":
                return
            time.sleep(.05)
        self.fail("VR não encerrou")

    def ligar(self, g, i):
        v = g.rede["vinculos"][i]
        caminho = g.comando("iniciar", v["id"])["socket"]
        canal = self.enterContext(socket.socket(socket.AF_UNIX))
        canal.settimeout(2)
        canal.connect(caminho)
        mac, reserva = bytes.fromhex(v["mac"].replace(":", "")), ip.endereco(v["ipv4"])
        for pedido, tipo in ((descobrir(mac), 2), (pedir(mac, reserva), 5)):
            enviar(canal, pedido)
            resposta = receber(canal)
            self.assertEqual(resposta[58:62], reserva)
            self.assertEqual(resposta[284], tipo)
        return canal

    def test_transito_com_e_sem_operadora(self):
        for modo in ("casas", "cgnat"):
            a, b = self.gerente(50), self.gerente(51)
            for g in (a, b):
                g.rede["cenario"] = modo
            x, y = self.ligar(a, 0), self.ligar(b, 1)
            y.settimeout(.4)
            def mandar(host, porta):
                enviar(x, b"\x52\x55" + ip.endereco("192.168.50.2") + A + ip.IP +
                       ip.ipv4_udp(ip.endereco("192.168.50.25"), ip.endereco(host), 32000, porta, b"teste"))
            mandar("203.0.113.1", 7000)
            visto = receber(x)[42:].decode().strip().split(":")
            self.assertEqual(visto[0], a.comando("estado")["transito"]["publico"])
            b.comando("servico", valor=dict(nome="natpmp", estado=True))
            enviar(y, b"\x52\x55" + ip.endereco("192.168.51.2") + B + ip.IP +
                   ip.ipv4_udp(ip.endereco("192.168.51.19"), ip.endereco("192.168.51.2"), 44123, 5351,
                               bytes.fromhex("000100007d007d000000003c")))
            self.assertEqual(receber(y)[42:46], bytes.fromhex("00810000"))
            destino = b.comando("estado")["transito"]
            self.assertEqual(destino["publico"] == visto[0], modo == "cgnat")
            mandar(destino["publico"], 32000)
            if modo == "casas":
                self.assertEqual(receber(y)[42:], b"teste")
            else:
                with self.assertRaises(socket.timeout):
                    receber(y)
            x.close()
            y.close()

    def test_ipv6_entre_casas(self):
        g, h = self.gerente(50), self.gerente(51)
        g.rede["cenario"] = "dual-stack"
        h.rede["cenario"] = "ipv6"
        x, y = self.ligar(g, 0), self.ligar(h, 1)
        ips = []
        def quadro(mac, src, dst, porta=7000):
            q = vr.ip6.pacote(vr.ip6.MAC, src, dst, 17, vr.ip6.udp(45000, porta, b"teste"))
            return q[:6] + mac + q[12:]

        def dados(canal):
            while True:
                q = receber(canal)
                if q[12:14] == vr.ip6.IP6 and q[20] == 17:
                    return q[62:]

        for gerente, cliente, mac in ((g, x, A), (h, y, B)):
            f = gerente.comando("estado")["familias"]
            self.assertTrue(f["backend"])
            ips.append(vr.ip6.ipaddress.IPv6Network(f["prefixo"])[25].packed)
            enviar(cliente, quadro(mac, ips[-1], vr.ip6.IPV6(f["servidor"]).packed))
            self.assertIn(b"]:45000", dados(cliente))
        enviar(x, quadro(A, ips[0], ips[1], 9000))
        self.assertEqual(dados(y), b"teste")
        y.settimeout(.3)
        h.comando("familia", valor=dict(nome="ipv6", ativa=False))
        enviar(x, quadro(A, ips[0], ips[1], 9000))
        with self.assertRaises(socket.timeout):
            dados(y)
        h.comando("restaurar")
        enviar(x, quadro(A, ips[0], ips[1], 9000))
        self.assertEqual(dados(y), b"teste")
        self.assertFalse(h.comando("estado")["familias"]["ipv4"])

    def test_visitantes(self):
        g = self.gerente(50)
        g.rede["cenario"] = "visitantes"
        a, b = self.ligar(g, 0), self.ligar(g, 1)
        b.settimeout(.3)
        unicast = B + udp(A, b"teste", ip="192.168.50.25")[6:]
        for q in (*anuncios(), unicast, udp(A, b"teste", ip="192.168.50.25")):
            enviar(a, q)
            with self.assertRaises(socket.timeout):
                receber(b)
        self.assertTrue(g.comando("estado")["internet_permitida"])

    def test_isolamento_multicast(self):
        g, h = self.gerente(50), self.gerente(51)
        a, b, c = self.ligar(g, 0), self.ligar(g, 1), self.ligar(h, 1)
        c.settimeout(.25)
        for online in (True, False, True):
            g.comando("internet", valor=online)
            for q in anuncios():
                enviar(a, q)
                self.assertEqual(receber(b), q)
                with self.assertRaises(socket.timeout):
                    receber(c)

    def test_duas_redes(self):
        g, h = self.gerente(50), self.gerente(51)
        with ThreadPoolExecutor(2) as pool:
            ids = list(pool.map(lambda v: g.comando("iniciar", v["id"])["pid"], g.rede["vinculos"]))
        self.assertEqual(ids[0], ids[1])
        b, a, c = self.ligar(g, 1), self.ligar(g, 0), self.ligar(h, 0)
        self.assertFalse(g.comando("internet", valor=False)["internet_permitida"])
        self.assertTrue(h.comando("estado")["internet_permitida"])
        q = udp(A, b"partida", ip="192.168.50.25")
        enviar(a, q)
        self.assertEqual(receber(b), q)
        grupo = bytes.fromhex("01005e0000fb") + q[6:]
        enviar(a, grupo)
        self.assertEqual(receber(b), grupo)
        c.settimeout(.2)
        with self.assertRaises(socket.timeout):
            receber(c)
        self.assertTrue(g.comando("internet", valor=True)["internet_permitida"])
        a.close()
        time.sleep(.2)
        self.assertEqual(len(g.comando("estado")["clientes"]), 1)

    @unittest.skipUnless(os.getenv("PORTBENCH_TESTE_DNS") == "1", "consulta DNS externa opcional")
    def test_dns_independente(self):
        def consultar(canal, n, tx, offline=False):
            dns = ip.endereco(f"192.168.{n}.3")
            msg = struct.pack("!6H", tx, 256, 1, 0, 0, 0) + bytes.fromhex(
                "07 6578616d706c65 03 6f7267 00 0001 0001")
            q = bytearray(udp(A, msg, 45678, 53, f"192.168.{n}.25"))
            q[:6] = b"\x52\x55" + dns
            q[30:34] = dns
            q[24:26] = bytes(2)
            soma = sum(struct.unpack("!10H", q[14:34]))
            while soma >> 16:
                soma = (soma & 65535) + (soma >> 16)
            q[24:26] = struct.pack("!H", 65535 - soma)
            enviar(canal, q)
            resposta = receber(canal)
            if resposta[12:14] == ip.ARP:
                # O SLIRP precisa aprender o MAC antes de devolver a primeira resposta.
                gateway = resposta[6:12]
                enviar(canal, gateway + A + resposta[12:20] + b"\x00\x02" +
                       A + resposta[38:42] + gateway + resposta[28:32])
                resposta = receber(canal)
            self.assertEqual(resposta[26:30], dns)
            self.assertEqual(resposta[42:44], msg[:2])
            self.assertTrue(resposta[44] & 0x80)
            self.assertEqual(resposta[45] & 15, 2 if offline else 0)
            respostas = int.from_bytes(resposta[48:50], "big")
            if offline:
                self.assertEqual(respostas, 0)
            else:
                self.assertGreater(respostas, 0)

        g, h = self.gerente(53), self.gerente(54)
        a, b = self.ligar(g, 0), self.ligar(h, 0)
        for gerente in (g, h):
            for _ in range(30):
                if gerente.comando("estado")["rotas_disponiveis"]:
                    break
                time.sleep(.1)
        consultar(a, 53, 10)
        g.comando("internet", valor=False)
        # O DNS local continua ativo no corte. Só a pausa simula cabo desconectado.
        consultar(a, 53, 11, offline=True)
        cliente = g.rede["vinculos"][0]["id"]
        g.comando("pausa", cliente, True)
        with self.assertRaises(socket.timeout):
            consultar(a, 53, 14, offline=True)
        g.comando("pausa", cliente, False)
        consultar(b, 54, 12)
        g.comando("internet", valor=True)
        consultar(a, 53, 13)

    def test_cancelar_e_encerrar(self):
        g = self.gerente(56)
        chave = g.rede["vinculos"][0]["id"]
        g.comando("iniciar", chave)
        g.comando("cancelar", chave)
        self.parado(g)
        g.comando("iniciar", chave)
        self.assertEqual(g.comando("encerrar")["estado"], "parada")
        self.ligar(g, 0)
        with self.assertRaisesRegex(vr.redes.ErroRede, "ligados"):
            g.comando("encerrar")

    def test_ssh_por_cliente(self):
        g = self.gerente(57)
        v = g.rede["vinculos"][0]
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            endereco = s.getsockname()
            v["ssh_porta"] = endereco[1]
            self.ligar(g, 1)
            g.comando("iniciar", v["id"], False)
            g.comando("cancelar", v["id"])
        a = self.ligar(g, 0)
        with socket.create_connection(endereco, timeout=2):
            self.assertIn(endereco[1], [c["ssh_porta"] for c in g.comando("estado")["clientes"]])
        a.close()
        time.sleep(.3)
        self.assertEqual(len(g.comando("estado")["clientes"]), 1)
        with self.assertRaises(ConnectionRefusedError):
            socket.create_connection(endereco, timeout=1)

    def test_falha_parcial(self):
        g = self.gerente(55)
        with socket.socket() as ocupada:
            ocupada.bind(("127.0.0.1", 0))
            ocupada.listen()
            vm = g.rede["vinculos"][0]
            vm["ssh_porta"] = ocupada.getsockname()[1]
            with self.assertRaises(vr.redes.ErroRede):
                g.comando("iniciar", vm["id"])
        self.ligar(g, 0)

    def test_falha(self):
        g = self.gerente(52)
        a = self.ligar(g, 0)
        estado = g.comando("estado")
        os.kill(estado["qemu"], signal.SIGTERM)
        self.assertEqual(a.recv(1), b"")
        self.parado(g)
        self.ligar(g, 0)
        self.assertNotEqual(estado["pid"], g.comando("estado")["pid"])


if __name__ == "__main__":
    unittest.main()
