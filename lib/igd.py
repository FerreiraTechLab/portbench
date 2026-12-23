"""SSDP e HTTP local do IGD. Só quadros da LAN virtual, sem servidor no host."""
import secrets
import socket
import struct
import time

if __package__:
    from . import portas, rede_ipv4 as ip
else:
    import portas
    import rede_ipv4 as ip

GRUPO = socket.inet_aton("239.255.255.250")
GRANDE = b"<root>" + b" " * 1048576 + b"</root>"


def soma(d):
    n = sum(x[0] for x in struct.iter_unpack("!H", d + bytes(len(d) % 2)))
    while n >> 16:
        n = (n & 65535) + (n >> 16)
    return struct.pack("!H", 65535 - n)


def tcp(q, seq, ack, flags, dados=b""):
    origem, destino = q[30:34], q[26:30]
    seg = q[36:38] + q[34:36] + struct.pack("!IIBBH4x", seq % 2**32, ack % 2**32, 80, flags, 32768) + dados
    crc = soma(origem + destino + struct.pack("!HH", 6, len(seg)) + seg)
    cab = struct.pack("!BBHHHBBH", 69, 0, 20 + len(seg), 0, 0, 64, 6, 0) + origem + destino
    return (q[6:12] + b"\x52\x55" + origem + ip.IP + cab[:10] + soma(cab) + cab[12:]
            + seg[:16] + crc + seg[18:])


class IGD:
    def __init__(self, servico):
        self.servico = servico
        self.gateway = servico.vr.filtro.gateway
        self.http = {}
        self.anuncio = 0

    def limpar(self, vm=None):
        agora = time.monotonic()
        self.http = {k: v for k, v in self.http.items() if k[0] != vm and v["fim"] > agora}

    def ssdp(self, anuncio=False):
        cfg = self.servico.cfg
        for falso in (True, False):
            if not (cfg["ssdp"] != "off" if falso else cfg["upnp"]):
                continue
            porta = 5001 if falso else 5000
            host = socket.inet_ntoa(self.gateway)
            if falso and cfg["ssdp"] == "externo":
                host = "100.64.0.1"  # endereço compartilhado, sempre barrado pela política do VR
            linha = ("NOTIFY * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nNTS: ssdp:alive\r\nNT"
                     if anuncio else "HTTP/1.1 200 OK\r\nEXT:\r\nST")
            yield (f"{linha}: {portas.IGD}\r\nLOCATION: http://{host}:{porta}/igd.xml\r\n"
                   f"CACHE-CONTROL: max-age=120\r\nSERVER: Portbench/1 UPnP/1.0 IGD/1\r\n"
                   f"USN: uuid:portbench-{porta}::{portas.IGD}\r\n\r\n").encode()

    def anuncios(self):
        for d in self.ssdp(True):
            yield (b"\x01\x00\x5e\x7f\xff\xfa\x52\x55" + self.gateway + ip.IP
                   + ip.ipv4_udp(self.gateway, GRUPO, 1900, 1900, d))

    def responder(self, vm, q):
        if (len(q) < 42 or q[12:15] != ip.IP + b'E' or int.from_bytes(q[20:22], "big") & 0x3fff):
            return
        origem, destino = struct.unpack("!HH", q[34:38])
        if q[23] == 6 and q[30:34] == self.gateway and destino in (5000, 5001):
            falso = destino == 5001
            ativo = self.servico.cfg["ssdp"] != "off" if falso else self.servico.cfg["upnp"]
            if ativo:
                yield from self.conexao(vm, q, falso)
        elif q[23] == 17:
            dados = q[42:34 + int.from_bytes(q[38:40], "big")]
            if destino == 5351 and q[30:34] == self.gateway:
                respostas = [self.servico.datagrama(vm, dados)]
            elif destino == 1900 and q[30:34] == GRUPO and dados.startswith(b"M-SEARCH * HTTP/1.1"):
                respostas = self.ssdp()
            else:
                return
            for d in respostas:
                if d:
                    yield (q[6:12] + b"\x52\x55" + self.gateway + ip.IP
                           + ip.ipv4_udp(self.gateway, q[26:30], destino, origem, d))

    def pedido(self, vm, falso, linha, corpo):
        modo = self.servico.cfg["ssdp"] if falso else "off"
        if linha.startswith(b"GET /igd.xml "):
            if modo == "malformado":
                return 200, b"<root>"
            if modo == "grande":
                return 200, GRANDE
            wan = portas.WAN if modo != "inesperado" else "urn:schemas-upnp-org:service:Printer:1"
            return 200, (f'<root xmlns="urn:schemas-upnp-org:device-1-0"><device><deviceType>{portas.IGD}</deviceType>'
                         f'<friendlyName>Portbench</friendlyName><serviceList><service><serviceType>{wan}</serviceType>'
                         '<controlURL>/controle</controlURL></service></serviceList></device></root>').encode()
        if linha.startswith(b"POST /controle ") and (not falso or modo == "segundo"):
            return self.servico.soap(vm, corpo)
        return 404, b""

    def conexao(self, vm, q, falso):
        # TCP restrito a um pedido HTTP por conexão. Janela curta para a descrição grande.
        if len(q) < 54:
            return
        chave = vm, q[34:38]
        seq, ack = struct.unpack("!II", q[38:46])
        flags = q[47]
        if flags & 4:
            self.http.pop(chave, None)
            return
        if flags & 2:
            if len(self.http) < 64:
                n = secrets.randbits(31)
                self.http[chave] = dict(fim=time.monotonic() + 12, inicio=n + 1, esperado=(seq + 1) % 2**32,
                                        pedido=b"", resposta=None, enviado=0)
                yield tcp(q, n, seq + 1, 18)
            return
        c = self.http.get(chave)
        if not c or seq != c["esperado"] or not flags & 16 or q[46] >> 4 < 5:
            return
        pos = ack - c["inicio"]
        if pos < 0 or pos > c["enviado"] + 1:
            return
        if c["resposta"] is None:
            bloco = q[34 + (q[46] >> 4) * 4:14 + int.from_bytes(q[16:18], "big")]
            if not bloco or pos:
                return
            c["esperado"] = (seq + len(bloco)) % 2**32
            c["pedido"] += bloco
            cab, completo, dados = c["pedido"].partition(b"\r\n\r\n")
            campos = {a.strip().lower(): b.strip() for a, _, b in
                      (l.partition(b":") for l in cab.split(b"\r\n")[1:])}
            tamanho = campos.get(b"content-length", b"0")
            if len(c["pedido"]) > 32768 or len(tamanho) > 6 or not tamanho.isdigit():
                self.http.pop(chave)
                yield tcp(q, ack, c["esperado"], 20)
                return
            if not completo or len(dados) < int(tamanho):
                yield tcp(q, ack, c["esperado"], 16)
                return
            status, corpo = self.pedido(vm, falso, cab, dados)
            motivo = "OK" if status == 200 else "Error"
            c["resposta"] = (f"HTTP/1.1 {status} {motivo}\r\nContent-Type: text/xml\r\n"
                             f"Content-Length: {len(corpo)}\r\nConnection: close\r\n\r\n").encode() + corpo
        resposta = c["resposta"]
        if flags & 1:
            self.http.pop(chave)
            yield tcp(q, ack, seq + 1, 16)
            return
        while c["enviado"] < min(pos + 12000, len(resposta)):
            i = c["enviado"]
            bloco = resposta[i:i + 1200]
            c["enviado"] += len(bloco)
            yield tcp(q, c["inicio"] + i, c["esperado"], 25 if c["enviado"] == len(resposta) else 24, bloco)
