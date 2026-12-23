"""Bloqueios seletivos da saída (T08.5), aplicados quadro a quadro pelo comutador do VR.

Valem para a rede inteira e duram até o VR parar, como o corte da internet. O SSH administrativo
(fluxos do gateway) nunca passa por aqui. Os quadros chegam já validados pela Politica: IPv4 sem
opções, sem fragmentos, TCP ou UDP, com destino fora da LAN.
"""
from collections import OrderedDict
import re
import struct
import time

TIPOS = ("dns", "udp", "entrada")
DOMINIO = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}")
MAX_FLUXOS = 4096
MAX_NOMES = 2048
MAX_HELLO = 16384  # um ClientHello com chaves pós-quânticas ocupa dois ou três segmentos
SYN, RST, ACK, FIN = 2, 4, 16, 1


def _int(b):
    return int.from_bytes(b, "big")


def dominio_valido(nome):
    return isinstance(nome, str) and bool(DOMINIO.fullmatch(nome))


def sni(dados):
    """(nome, decidido) do ClientHello em dados. decidido=False: faltam bytes para saber."""
    # Junta o handshake de registros TLS seguidos; o ClientHello pode ser fragmentado.
    hs, i = b"", 0
    while i + 5 <= len(dados):
        if dados[i] != 0x16:
            return None, True
        n = _int(dados[i + 3:i + 5])
        hs += dados[i + 5:i + 5 + n]
        i += 5 + n
    if i == 0 and dados and dados[0] != 0x16:
        return None, True
    if len(hs) < 4:
        return None, False
    if hs[0] != 1:
        return None, True
    fim = 4 + _int(hs[1:4])
    # Avança campo a campo; se faltar byte, ainda não dá para decidir.
    p = 4 + 2 + 32
    try:
        for largura in (1, 2, 1):
            if p + largura > len(hs):
                return None, False
            p += largura + _int(hs[p:p + largura])
        if p + 2 > len(hs):
            return None, False
        fim_ext = min(fim, p + 2 + _int(hs[p:p + 2]))
        p += 2
        while p + 4 <= min(fim_ext, len(hs)):
            tipo, n = _int(hs[p:p + 2]), _int(hs[p + 2:p + 4])
            if tipo == 0:
                corpo = hs[p + 4:p + 4 + n]
                if len(corpo) < n:
                    return None, False
                if n >= 5 and corpo[2] == 0:
                    tam = _int(corpo[3:5])
                    nome = corpo[5:5 + tam]
                    if len(nome) == tam:
                        return nome.decode("ascii", "replace").lower().rstrip("."), True
                return None, True
            p += 4 + n
    except IndexError:
        return None, False
    # Sem a extensão: só dá para afirmar quando o ClientHello inteiro chegou.
    return None, len(hs) >= fim


def _nome(msg, i):
    rotulos, saltos, fim = [], 0, None
    while True:
        if i >= len(msg) or saltos > 16:
            raise ValueError("nome DNS inválido")
        n = msg[i]
        if n & 0xc0 == 0xc0:
            if fim is None:
                fim = i + 2
            i = _int(msg[i:i + 2]) & 0x3fff
            saltos += 1
            continue
        if n == 0:
            return ".".join(rotulos).lower(), (fim if fim is not None else i + 1)
        rotulos.append(msg[i + 1:i + 1 + n].decode("ascii", "replace"))
        i += 1 + n


def enderecos_dns(dados):
    """(nome perguntado, IPv4 das respostas A) de uma resposta DNS; None se não servir."""
    if len(dados) < 12 or not dados[2] & 0x80 or _int(dados[4:6]) != 1:
        return None
    try:
        nome, i = _nome(dados, 12)
        i += 4
        ips = set()
        for _ in range(_int(dados[6:8])):
            _, i = _nome(dados, i)
            tipo, classe, n = _int(dados[i:i + 2]), _int(dados[i + 2:i + 4]), _int(dados[i + 8:i + 10])
            if tipo == 1 and classe == 1 and n == 4 and i + 14 <= len(dados):
                ips.add(bytes(dados[i + 10:i + 14]))
            i += 10 + n
    except ValueError:
        return None
    return nome, ips


def _soma(dados):
    if len(dados) % 2:
        dados += b"\0"
    s = sum(struct.unpack(f"!{len(dados) // 2}H", dados))
    while s >> 16:
        s = (s & 0xffff) + (s >> 16)
    return 0xffff - s


def rst_ao_cliente(q):
    """RST no lugar do servidor, para o cliente falhar na hora em vez de esperar o tempo limite."""
    thl = (q[46] >> 4) * 4
    dados = _int(q[16:18]) - 20 - thl
    seq = _int(q[42:46])  # o ACK do cliente é o próximo número que ele espera do servidor
    ack = (_int(q[38:42]) + max(dados, 0) + (1 if q[47] & (SYN | FIN) else 0)) & 0xffffffff
    tcp = struct.pack("!HHIIBBHHH", _int(q[36:38]), _int(q[34:36]), seq, ack, 5 << 4, RST | ACK, 0, 0, 0)
    pseudo = q[30:34] + q[26:30] + struct.pack("!BBH", 0, 6, len(tcp))
    tcp = tcp[:16] + struct.pack("!H", _soma(pseudo + tcp)) + tcp[18:]
    cab = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(tcp), 0, 0x4000, 64, 6, 0, q[30:34], q[26:30])
    cab = cab[:10] + struct.pack("!H", _soma(cab)) + cab[12:]
    return q[6:12] + q[0:6] + b"\x08\x00" + cab + tcp


class Fluxo:
    __slots__ = ("proximo", "dados", "estado")

    def __init__(self, proximo):
        self.proximo, self.dados, self.estado = proximo, b"", "pendente"


class Bloqueios:
    def __init__(self):
        self.dns = self.udp = self.entrada = False
        self.https = set()
        self.fluxos = OrderedDict()
        self.resolvidos = OrderedDict()  # nome -> (IPs, quando), aprendido das respostas DNS

    def configurar(self, tipo, ativo, dominio=None):
        if tipo == "https":
            if ativo:
                self.https.add(dominio)
            else:
                self.https.discard(dominio)
            if not self.https:
                self.fluxos.clear()
        else:
            setattr(self, tipo, ativo)

    def limpar(self):
        self.dns = self.udp = self.entrada = False
        self.https.clear()
        self.fluxos.clear()

    def resumo(self):
        return dict(dns=self.dns, udp=self.udp, entrada=self.entrada, https=sorted(self.https))

    def _bloqueado(self, nome):
        return any(nome == d or nome.endswith("." + d) for d in self.https)

    def _ips_bloqueados(self):
        limite = time.monotonic() - 3600
        return set().union(*(ips for nome, (ips, t) in self.resolvidos.items()
                             if t > limite and self._bloqueado(nome)))

    def saida(self, q, dns):
        """(passa, resposta ao cliente) para um quadro do console rumo à WAN."""
        tcp, porta = q[23] == 6, _int(q[36:38])
        if self.dns and porta == 53:
            return False, None
        if self.udp and not tcp and not (q[30:34] == dns and porta == 53):
            return False, None
        if self.https and tcp and porta == 443:
            return self._tls(q)
        return True, None

    def retorno(self, q, dns):
        """Se um quadro vindo da WAN pode chegar ao console."""
        tcp, porta = q[23] == 6, _int(q[34:36])
        if not tcp and porta == 53:
            self._aprender(q)
        if self.dns and porta == 53:
            return False
        if self.udp and not tcp and not (q[26:30] == dns and porta == 53):
            return False
        if tcp and self.entrada and q[47] & (SYN | ACK) == SYN:
            return False  # conexão aberta de fora; respostas a conexões do console passam
        if tcp and self.https and porta == 443:
            f = self.fluxos.get((q[30:34], q[36:38], q[26:30], q[34:36]))
            return not f or f.estado != "bloqueado"
        return True

    def _aprender(self, q):
        achado = enderecos_dns(q[42:14 + _int(q[16:18])])
        if achado and achado[1]:
            self.resolvidos[achado[0]] = (achado[1], time.monotonic())
            self.resolvidos.move_to_end(achado[0])
            while len(self.resolvidos) > MAX_NOMES:
                self.resolvidos.popitem(last=False)

    def _tls(self, q):
        # Chamado mais de uma vez para o mesmo quadro (antes e depois da fila do enlace):
        # só os bytes na sequência esperada entram no buffer, então repetir não muda nada.
        chave = (q[26:30], q[34:36], q[30:34], q[36:38])
        flags, seq = q[47], _int(q[38:42])
        f = self.fluxos.get(chave)
        if flags & SYN:
            # Um SYN sempre começa uma conexão nova, mesmo reaproveitando a porta de uma barrada.
            self.fluxos.pop(chave, None)
            self.fluxos[chave] = Fluxo((seq + 1) & 0xffffffff)
            while len(self.fluxos) > MAX_FLUXOS:
                self.fluxos.popitem(last=False)
            return True, None
        if f is None:
            return True, None  # aberta antes do bloqueio: um filtro por SNI não a vê começar
        if f.estado == "pendente":
            inicio = 34 + (q[46] >> 4) * 4
            dados = q[inicio:14 + _int(q[16:18])]
            if dados and seq == f.proximo and len(f.dados) < MAX_HELLO:
                f.dados += dados
                f.proximo = (seq + len(dados)) & 0xffffffff
            nome, decidido = sni(f.dados)
            if decidido or len(f.dados) >= MAX_HELLO:
                bloquear = self._bloqueado(nome) if nome else q[30:34] in self._ips_bloqueados()
                f.estado = "bloqueado" if bloquear else "livre"
                f.dados = b""
        bloqueado = f.estado == "bloqueado"
        if flags & (FIN | RST):
            self.fluxos.pop(chave, None)
        elif f.estado == "livre":
            self.fluxos.pop(chave, None)  # decidido: não precisa mais acompanhar
        if bloqueado:
            return False, None if flags & RST else rst_ao_cliente(q)
        return True, None
