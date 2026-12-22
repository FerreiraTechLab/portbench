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


def resposta_dhcp(q, mac, ip, gateway):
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
                  bytes([6, 4]) + gateway[:3] + b'\x03' + bytes([51, 4]) + struct.pack('!I', 86400))
    dados = (dados + b'\xff').ljust(300, b'\0')
    udp = struct.pack("!4H", 67, 68, 8 + len(dados), 0) + dados
    cab = struct.pack("!BBHHHBBH4s4s", 69, 0, 20 + len(udp), 0, 0, 64, 17, 0, gateway, TODOS[:4])
    soma = sum(struct.unpack("!10H", cab))
    while soma >> 16:
        soma = (soma & 65535) + (soma >> 16)
    cab = cab[:10] + struct.pack("!H", 65535 - soma) + cab[12:]
    return TODOS + b'\x52\x55' + gateway + IP + cab + udp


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
