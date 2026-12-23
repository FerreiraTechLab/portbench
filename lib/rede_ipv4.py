"""Quadros Ethernet do VR. Só o IPv4 validado pode alcançar o SLIRP."""
import ipaddress
import struct

ARP = b"\x08\x06"
IP = b"\x08\x00"
TODOS = b"\xff" * 6
ZERO = bytes(4)


def endereco(ip):
    return ipaddress.IPv4Address(ip).packed


def redes_locais(rotas):
    # Inclui endereços globais da máquina e redes diretamente conectadas.
    return tuple(ipaddress.IPv4Network(r["dst"], strict=False) for r in rotas
                 if r.get("dst") not in (None, "default", "0.0.0.0/0")
                 and (r.get("type") == "local" or r.get("scope") == "link"))


def opcoes(dados):
    resultado = {}
    while dados:
        chave = dados[0]
        dados = dados[1:]
        if chave == 255:
            break
        if chave == 0:
            continue
        if not dados or dados[0] >= len(dados):
            return {}
        tamanho = dados[0] + 1
        resultado[chave] = dados[1:tamanho]
        dados = dados[tamanho:]
    return resultado


def resposta_dhcp(q, mac, ip, gateway, dns=None):
    """Reserva fixa por porta. Nunca repassar pedidos ao DHCP interno do SLIRP."""
    boot = q[42:]
    if (boot[:3] != b'\x01\x01\x06' or boot[28:34] != mac
            or boot[236:240] != b'\x63\x82\x53\x63'):
        return None
    opts = opcoes(boot[240:])
    tipo = opts.get(53)
    if tipo not in (b'\x01', b'\x03') or opts.get(54, gateway) != gateway:
        return None
    resposta = 2 if tipo == b'\x01' else 5
    if resposta == 5 and opts.get(50, boot[12:16]) not in (ip, ZERO):
        resposta = 6  # NAK de endereço antigo para o cliente reiniciar o DHCP
    dados = (b'\x02\x01\x06\x00' + boot[4:12] + ZERO
             + (ZERO if resposta == 6 else ip) + gateway + ZERO + mac).ljust(236, b'\0')
    dados += boot[236:240] + bytes([53, 1, resposta, 54, 4]) + gateway
    if resposta != 6:
        dados += (bytes([1, 4, 255, 255, 255, 0, 3, 4]) + gateway +
                  bytes([6, 4]) + (dns or gateway[:3] + b'\x03') + bytes([51, 4]) + struct.pack('!I', 86400))
    dados = (dados + b'\xff').ljust(300, b'\0')
    udp = struct.pack("!4H", 67, 68, 8 + len(dados), 0) + dados
    cab = struct.pack("!BBHHHBBH4s4s", 69, 0, 20 + len(udp), 0, 0, 64, 17, 0, gateway, TODOS[:4])
    soma = sum(struct.unpack("!10H", cab))
    while soma >> 16:
        soma = (soma & 65535) + (soma >> 16)
    cab = cab[:10] + struct.pack("!H", 65535 - soma) + cab[12:]
    return TODOS + b'\x52\x55' + gateway + IP + cab + udp


def ipv4_udp(origem, destino, porta_origem, porta_destino, dados):
    """Cabeçalho IPv4 + UDP sem opções; o UDP vai sem soma, que o IPv4 permite."""
    udp = struct.pack("!4H", porta_origem, porta_destino, 8 + len(dados), 0) + dados
    cab = struct.pack("!BBHHHBBH4s4s", 69, 0, 20 + len(udp), 0, 0, 64, 17, 0, origem, destino)
    soma = sum(struct.unpack("!10H", cab))
    while soma >> 16:
        soma = (soma & 65535) + (soma >> 16)
    return cab[:10] + struct.pack("!H", 65535 - soma) + cab[12:] + udp


def _reverso_privado(rotulos):
    # "2.50.168.192.in-addr.arpa" (ou só o começo da zona) aponta para um IPv4 da casa.
    fim = [r.lower() for r in rotulos[-2:]]
    if len(rotulos) >= 3 and fim == [b"ip6", b"arpa"]:
        # IPv6: um nibble por rótulo, do fim para o começo. ULA (fc00::/7) e link-local (fe80::/10).
        nibbles = [r.decode().lower() for r in rotulos[:-2][::-1]]
        if not all(len(n) == 1 and n in "0123456789abcdef" for n in nibbles) or len(nibbles) < 3:
            return False
        valor = int("".join(nibbles[:3]), 16)
        return valor >> 5 == 0xfc >> 1 or valor >> 2 == 0xfe8 >> 2
    if len(rotulos) < 3 or fim != [b"in-addr", b"arpa"]:
        return False
    octetos = rotulos[:-2][::-1]
    if not 1 <= len(octetos) <= 4 or not all(o.isdigit() and int(o) < 256 for o in octetos):
        return False
    rede = ipaddress.IPv4Network(".".join(o.decode() for o in octetos + [b"0"] * (4 - len(octetos)))
                                 + f"/{8 * len(octetos)}", strict=False)
    return rede.is_private


def resposta_dns_offline(q, dns, apenas_reverso=False):
    """Resposta do DNS da LAN (.3) com a internet cortada, como um roteador doméstico sem WAN.

    O roteador de casa continua respondendo na hora: NXDOMAIN para o reverso de IPs privados e
    SERVFAIL para o resto. Descartar a consulta faz quem resolve nomes travar até o tempo limite;
    o Dropbear do KNULLI, por exemplo, procura o nome do cliente antes do banner e o SSH caía.
    Com apenas_reverso (bloqueio de DNS, T08.5), só o reverso privado é respondido: o resto fica
    sem resposta, que é o efeito que o bloqueio quer mostrar.
    """
    if (len(q) < 54 or q[12:15] != IP + b"\x45" or q[23] != 17 or q[30:34] != dns
            or q[36:38] != b"\x005" or int.from_bytes(q[20:22], "big") & 0x3fff):
        return None
    tamanho = int.from_bytes(q[38:40], "big")
    pedido = q[42:34 + tamanho]
    if tamanho < 20 or len(pedido) != tamanho - 8:
        return None
    dados = dns_offline(pedido, apenas_reverso)
    if dados is None:
        return None
    return (q[6:12] + b"\x52\x55" + dns + IP
            + ipv4_udp(dns, q[26:30], 53, int.from_bytes(q[34:36], "big"), dados))


def dns_offline(pedido, apenas_reverso=False):
    """A mensagem DNS de resposta (cabeçalho e pergunta) de resposta_dns_offline, para IPv4 e IPv6."""
    if len(pedido) < 12 or pedido[2] & 0x80 or pedido[4:6] != b"\0\1":
        return None
    rotulos, i = [], 12
    while i < len(pedido) and pedido[i]:
        n = pedido[i]
        if n & 0xc0 or i + 1 + n > len(pedido):
            return None  # consulta não usa compressão; o resto é lixo
        rotulos.append(pedido[i + 1:i + 1 + n])
        i += 1 + n
    if i + 5 > len(pedido):
        return None
    pergunta = pedido[12:i + 5]
    opcode = pedido[2] >> 3 & 15
    tipo = int.from_bytes(pedido[i + 1:i + 3], "big")
    reverso = not opcode and tipo == 12 and _reverso_privado(rotulos)
    if apenas_reverso and not reverso:
        return None
    rcode = 4 if opcode else 3 if reverso else 2
    cabecalho = (pedido[:2] + bytes([0x80 | pedido[2] & 0x79, 0x80 | rcode])
                 + b"\0\1" + bytes(6))
    return cabecalho + pergunta


class Politica:
    def __init__(self, rede):
        self.gateway = ipaddress.IPv4Network(rede["subrede"])[2].packed
        self.dns = self.gateway[:3] + b'\x03'
        self.locais = None  # manter saída fechada até conhecer as rotas do host
        self.ssh = set()

    def permite(self, q, online, retorno=False):
        if q[12:14] == ARP:
            return len(q) >= 42 and (retorno or q[38:42] in (self.gateway, self.dns))
        if (len(q) < 42 or q[12:15] != IP + b'\x45' or q[23] not in (6, 17)
                or int.from_bytes(q[20:22], "big") & 0x3fff):
            return False
        remoto, local = (q[26:30], q[30:34]) if retorno else (q[30:34], q[26:30])
        porta, origem = (q[34:36], q[36:38]) if retorno else (q[36:38], q[34:36])
        if remoto == self.gateway:
            if q[23] != 6 or origem != b'\x00\x16' or len(q) < 54:
                return False
            # Só respostas aos fluxos iniciados pelo hostfwd, nunca um SYN do convidado.
            fluxo = (local, porta)
            if retorno and q[47] & 2:
                self.ssh.add(fluxo)
            if fluxo not in self.ssh or (not retorno and not q[47] & 0x14):
                return False
            if q[47] & 4:
                self.ssh.discard(fluxo)
            return True
        if not online or self.locais is None or porta in (b'\x00C', b'\x00D'):
            return False
        if remoto == self.dns:
            return porta == b'\x005'
        ip = ipaddress.IPv4Address(remoto)
        return (ip.is_global and not ip.is_multicast and not ip.is_reserved
                and not any(ip in net for net in self.locais))
