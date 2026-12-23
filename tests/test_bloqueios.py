"""Bloqueios seletivos de T08.5, sem QEMU: quadros montados à mão contra o filtro e o comutador."""
import asyncio
from pathlib import Path
import socket
import struct
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import bloqueios as bl
import roteador as vr
from test_roteador import rede
from test_rede_qemu import A

ip = vr.ip
CONSOLE = socket.inet_aton("192.168.50.25")
DNS = socket.inet_aton("192.168.50.3")
GITHUB = socket.inet_aton("140.82.121.4")
OUTRO = socket.inet_aton("1.1.1.1")
SLIRP = b"\x52\x55" + socket.inet_aton("192.168.50.2")


def tcp(destino, porta, flags, seq=1000, ack=0, dados=b"", origem=CONSOLE, porta_origem=40000, volta=False):
    seg = struct.pack("!HHIIBBHHH", porta_origem, porta, seq, ack, 5 << 4, flags, 65535, 0, 0) + dados
    cab = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(seg), 0, 0x4000, 64, 6, 0, origem, destino)
    if volta:
        return A + SLIRP + ip.IP + cab + seg
    return SLIRP + A + ip.IP + cab + seg


def volta(remoto, porta_remota, flags, seq=5000, ack=0):
    """Quadro da WAN para o console."""
    return tcp(CONSOLE, 40000, flags, seq, ack, origem=remoto, porta_origem=porta_remota, volta=True)


def udp(destino, porta, dados=b"x", origem=CONSOLE, porta_origem=41000, volta=False):
    corpo = ip.ipv4_udp(origem, destino, porta_origem, porta, dados)
    return (A + SLIRP if volta else SLIRP + A) + ip.IP + corpo


def hello(nome=None, enchimento=0):
    ext = b""
    if nome:
        n = nome.encode()
        lista = b"\0" + struct.pack("!H", len(n)) + n
        ext += struct.pack("!HH", 0, len(lista) + 2) + struct.pack("!H", len(lista)) + lista
    # Um key_share grande, como o X25519MLKEM768, empurra o ClientHello para vários segmentos.
    ext = struct.pack("!HH", 51, enchimento) + bytes(enchimento) + ext if enchimento else ext
    corpo = (b"\x03\x03" + bytes(32) + b"\x20" + bytes(32) + b"\x00\x02\x13\x01" + b"\x01\x00"
             + struct.pack("!H", len(ext)) + ext)
    hs = b"\x01" + len(corpo).to_bytes(3, "big") + corpo
    return b"\x16\x03\x01" + struct.pack("!H", len(hs)) + hs


def resposta_dns(nome, ips):
    rot = b"".join(bytes([len(r)]) + r.encode() for r in nome.split(".")) + b"\0"
    msg = b"\x12\x34\x81\x80" + struct.pack("!4H", 1, len(ips), 0, 0) + rot + b"\0\1\0\1"
    for x in ips:
        msg += b"\xc0\x0c\0\1\0\1\0\0\0\x3c\0\4" + x  # nome comprimido, como os servidores mandam
    return udp(CONSOLE, 41000, msg, origem=DNS, porta_origem=53, volta=True)


class Filtro(unittest.TestCase):
    def setUp(self):
        self.b = bl.Bloqueios()

    def conexao(self, destino, dados, porta_origem=40000):
        """Abre uma conexão TLS e devolve o veredito do último segmento enviado."""
        self.assertEqual(self.b.saida(tcp(destino, 443, 2, porta_origem=porta_origem), DNS), (True, None))
        seq, resultado = 1001, None
        for parte in dados:
            q = tcp(destino, 443, 0x18, seq, 7000, parte, porta_origem=porta_origem)
            resultado = self.b.saida(q, DNS)
            if not resultado[0]:
                return resultado
            seq += len(parte)
        return resultado

    def test_sni(self):
        for nome, esperado in (("github.com", "github.com"), ("API.GitHub.com", "api.github.com")):
            self.assertEqual(bl.sni(hello(nome)), (esperado, True))
        self.assertEqual(bl.sni(hello()), (None, True))
        self.assertEqual(bl.sni(b"GET / HTTP/1.1\r\n"), (None, True))
        self.assertFalse(bl.sni(hello("github.com", 1500)[:900])[1])

    def test_https_por_sni(self):
        self.b.configurar("https", True, "github.com")
        passa, rst = self.conexao(GITHUB, [hello("api.github.com")])
        self.assertFalse(passa)
        # O RST sai do servidor para o console, com o número que o console espera.
        self.assertEqual((rst[:6], rst[26:30], rst[30:34], rst[47]), (A, GITHUB, CONSOLE, 0x14))
        self.assertEqual(struct.unpack("!I", rst[38:42])[0], 7000)
        self.assertEqual(bl._soma(rst[14:34]), 0)
        self.assertFalse(self.b.retorno(volta(GITHUB, 443, 0x18), DNS))
        # Outro domínio no mesmo IP passa; o nome que só termina igual também.
        self.assertTrue(self.conexao(GITHUB, [hello("example.org")], 40001)[0])
        self.assertTrue(self.conexao(OUTRO, [hello("notgithub.com")], 40002)[0])

    def test_hello_em_dois_segmentos(self):
        self.b.configurar("https", True, "github.com")
        h = hello("github.com", 1500)
        self.assertIsNone(bl.sni(h[:1200])[0])
        passa, rst = self.conexao(GITHUB, [h[:1200], h[1200:]])
        self.assertFalse(passa)
        self.assertIsNotNone(rst)

    def test_sem_sni_pelos_ips_resolvidos(self):
        self.b.configurar("https", True, "github.com")
        self.assertTrue(self.b.retorno(resposta_dns("github.com", [GITHUB]), DNS))
        self.assertFalse(self.conexao(GITHUB, [hello()])[0])
        self.assertTrue(self.conexao(OUTRO, [hello()], 40001)[0])

    def test_conexao_anterior_e_desbloqueio(self):
        aberta = tcp(GITHUB, 443, 0x18, 9000, 7000, b"dados")
        self.b.configurar("https", True, "github.com")
        self.assertEqual(self.b.saida(aberta, DNS), (True, None))
        self.b.configurar("https", False, "github.com")
        self.assertTrue(self.conexao(GITHUB, [hello("github.com")], 40001)[0])
        self.assertEqual(self.b.resumo()["https"], [])

    def test_dns(self):
        self.b.configurar("dns", True)
        for destino in (DNS, OUTRO):
            self.assertFalse(self.b.saida(udp(destino, 53), DNS)[0])
            self.assertFalse(self.b.saida(tcp(destino, 53, 2), DNS)[0])
        self.assertTrue(self.b.saida(udp(OUTRO, 443), DNS)[0])
        self.assertTrue(self.b.saida(tcp(OUTRO, 443, 2), DNS)[0])

    def test_udp(self):
        self.b.configurar("udp", True)
        for porta in (6881, 443, 1900):
            self.assertFalse(self.b.saida(udp(OUTRO, porta), DNS)[0])
            self.assertFalse(self.b.retorno(udp(CONSOLE, 41000, origem=OUTRO, porta_origem=porta, volta=True), DNS))
        # O DNS do roteador continua; um DNS público por UDP, não.
        self.assertTrue(self.b.saida(udp(DNS, 53), DNS)[0])
        self.assertTrue(self.b.retorno(resposta_dns("github.com", [GITHUB]), DNS))
        self.assertFalse(self.b.saida(udp(OUTRO, 53), DNS)[0])
        self.assertTrue(self.b.saida(tcp(OUTRO, 443, 2), DNS)[0])

    def test_entrada(self):
        self.b.configurar("entrada", True)
        self.assertFalse(self.b.retorno(volta(OUTRO, 50000, 2), DNS))
        self.assertTrue(self.b.retorno(volta(OUTRO, 443, 0x12), DNS))
        self.assertTrue(self.b.retorno(volta(OUTRO, 443, 0x10), DNS))
        self.assertTrue(self.b.saida(tcp(OUTRO, 443, 2), DNS)[0])

    def test_limpar(self):
        for tipo in bl.TIPOS:
            self.b.configurar(tipo, True)
        self.b.configurar("https", True, "github.com")
        self.b.limpar()
        self.assertEqual(self.b.resumo(), dict(dns=False, udp=False, entrada=False, https=[]))

    def test_dominios(self):
        for d in ("github.com", "raw.githubusercontent.com", "xn--bcher-kva.example"):
            self.assertTrue(bl.dominio_valido(d), d)
        for d in ("github", "-a.com", "a..com", "a.com/x", "", None, "a" * 64 + ".com"):
            self.assertFalse(bl.dominio_valido(d), d)


class Comutador(unittest.IsolatedAsyncioTestCase):
    def roteador(self):
        r = vr.Roteador(None, rede(50))
        r.filtro.locais = ()
        a = next(iter(r.vms))
        r.pendentes[a] = True
        r.wan = Mock()
        r.wan.is_closing.return_value = False
        r.wan.transport.get_write_buffer_size.return_value = 0
        return r, a

    async def passar(self, r, a, quadros):
        console = Mock()
        console.is_closing.return_value = False
        console.transport.get_write_buffer_size.return_value = 0
        leitor = asyncio.StreamReader()
        for q in quadros:
            leitor.feed_data(struct.pack("!I", len(q)) + q)
        leitor.feed_eof()
        await r.cliente(a, leitor, console)
        return ([c.args[0][4:] for c in r.wan.write.call_args_list],
                [c.args[0][4:] for c in console.write.call_args_list])

    def test_pedido(self):
        r, _ = self.roteador()
        r.qemu = Mock(pid=1)
        r.estado.estado = "ativa"
        r.estado.observada = True
        d = r.pedido("bloqueio", valor=dict(tipo="https", ativo=True, dominio="github.com"))
        self.assertEqual(d["bloqueios"]["https"], ["github.com"])
        self.assertIsNone(d["internet_observada"])
        for ruim in (dict(tipo="https", ativo=True, dominio="x"), dict(tipo="dns", ativo=1, dominio=None),
                     dict(tipo="dns", ativo=True, dominio="github.com"), dict(tipo="icmp", ativo=True, dominio=None),
                     dict(tipo="limpar", ativo=True)):
            with self.assertRaises(vr.redes.ErroRede):
                r.pedido("bloqueio", valor=ruim)
        self.assertFalse(r.pedido("bloqueio", valor=dict(tipo="limpar"))["bloqueios"]["https"])

    async def test_dns_bloqueado_responde_so_o_reverso(self):
        r, a = self.roteador()
        r.bloqueios.configurar("dns", True)
        consultas = []
        for nome, tipo in (("2.50.168.192.in-addr.arpa", 12), ("github.com", 1)):
            rot = b"".join(bytes([len(x)]) + x.encode() for x in nome.split(".")) + b"\0"
            consultas.append(udp(DNS, 53, b"\xbe\xef\x01\x00\0\1" + bytes(6) + rot + struct.pack("!2H", tipo, 1)))
        wan, console = await self.passar(r, a, consultas)
        self.assertEqual(wan, [])
        self.assertEqual(len(console), 1)
        self.assertEqual(console[0][45] & 15, 3)  # NXDOMAIN só para o reverso privado

    async def test_https_bloqueado_no_comutador(self):
        r, a = self.roteador()
        r.bloqueios.configurar("https", True, "github.com")
        quadros = [tcp(GITHUB, 443, 2), tcp(GITHUB, 443, 0x18, 1001, 7000, hello("github.com")),
                   tcp(OUTRO, 443, 2, porta_origem=40001),
                   tcp(OUTRO, 443, 0x18, 1001, 7000, hello("example.org"), porta_origem=40001)]
        wan, console = await self.passar(r, a, quadros)
        self.assertEqual(wan, [quadros[0], quadros[2], quadros[3]])
        self.assertEqual(len(console), 1)
        self.assertEqual(console[0][47], 0x14)


if __name__ == "__main__":
    unittest.main()
