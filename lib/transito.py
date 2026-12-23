"""Trânsito IPv4 entre VRs do mesmo cadastro. Nenhum pacote sai por uma interface do PC."""
import asyncio
import fcntl
import hashlib
from pathlib import Path
import socket
import struct
import time

if __package__:
    from . import igd, redes, rede_ipv4 as ip
else:
    import igd
    import redes
    import rede_ipv4 as ip

CENARIOS = ("casas", "cgnat", "dual-stack", "ipv6")
REDES = tuple(socket.inet_aton(x)[:3] for x in ("192.0.2.0", "198.51.100.0", "203.0.113.0"))
SERVIDOR = "203.0.113.1"
LAB = "203.0.113.2"
PORTAS_LAB = (8443, 6969, 6881)
PUBLICO = "198.51.100.1"
BASE = 16384
BLOCO = 1024
MAX_CASAS = 48


def prefixo(pasta):
    cadastro = str(redes.Cadastro().arquivo.resolve()).encode()
    return str(pasta.absolute() / ("t" + hashlib.sha256(cadastro).hexdigest()[:12]))


def traduzir(q, origem, destino, a, b):
    """Trocar a tupla IPv4 e recalcular as somas inclusive do pseudo-cabeçalho."""
    tamanho = int.from_bytes(q[16:18], "big")
    d = bytearray(q[:14 + tamanho])
    d[26:34] = socket.inet_aton(origem) + socket.inet_aton(destino)
    d[34:38] = struct.pack("!HH", a, b)
    d[24:26] = bytes(2)
    d[24:26] = igd.soma(bytes(d[14:34]))
    pos = 50 if d[23] == 6 else 40
    d[pos:pos+2] = bytes(2)
    crc = igd.soma(bytes(d[26:34]) + struct.pack("!HH", d[23], tamanho - 20) + bytes(d[34:]))
    d[pos:pos+2] = b"\xff\xff" if crc == bytes(2) else crc
    return bytes(d)


def valido(q):
    if len(q) < 42 or q[12:15] != ip.IP + b"E" or int.from_bytes(q[20:22], "big") & 0x3fff:
        return False
    n = int.from_bytes(q[16:18], "big")
    if n + 14 > len(q) or not all(struct.unpack("!HH", q[34:38])):
        return False
    if q[23] == 6:
        return n >= 40 and 20 <= (q[46] >> 4) * 4 <= n - 20
    return q[23] == 17 and n >= 28 and int.from_bytes(q[38:40], "big") == n - 20


def casa(endereco, porta):
    if endereco == PUBLICO and BASE <= porta <= 65535:
        return (porta - BASE) // BLOCO
    if endereco.startswith("192.0.2."):
        i = int(endereco.split(".")[-1]) - 1
        if 0 <= i < MAX_CASAS:
            return i


class Transito:
    def __init__(self, vr):
        self.vr = vr
        self.cgnat = vr.rede["cenario"] == "cgnat"
        self.regras = {}
        self.domesticas = {}
        self.trava = self.canal = None
        self.indice = None
        self.proxima = 0
        self.negadas = 0

    def abrir(self):
        # Uma faixa de portas por casa evita corrida entre processos da operadora.
        self.prefixo = prefixo(self.vr.pasta.parent)
        for i in range(MAX_CASAS):
            trava = open(f"{self.prefixo}-{i}.lock", "a")
            try:
                fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                trava.close()
                continue
            self.trava = trava
            self.indice = i
            self.publico = PUBLICO if self.cgnat else f"192.0.2.{i+1}"
            self.wan = f"100.64.0.{i+1}" if self.cgnat else self.publico
            self.caminho = Path(f"{self.prefixo}-{i}")
            if self.caminho.is_socket():
                self.caminho.unlink()
            self.canal = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            self.canal.setblocking(False)
            self.canal.bind(str(self.caminho))
            asyncio.get_running_loop().add_reader(self.canal, self.ler)
            return
        raise RuntimeError("limite de casas no trânsito")

    def fechar(self):
        if self.canal:
            asyncio.get_running_loop().remove_reader(self.canal)
            self.canal.close()
            if self.caminho.is_socket():
                self.caminho.unlink()
        if self.trava:
            self.trava.close()

    def limpar(self, vm=None):
        agora = time.monotonic()
        for tabela in (self.regras, self.domesticas):
            for chave, r in list(tabela.items()):
                if r["vm"] == vm or r["fim"] <= agora:
                    del tabela[chave]

    def resumo(self):
        return dict(laboratorio=LAB if Path(self.prefixo + "-lab").is_socket() else None,
                    wan=self.wan, publico=self.publico, servidor=SERVIDOR, porta=7000,
                    nat="simetrico" if self.cgnat else "independente", recusados=self.negadas,
                    traducoes=[dict(vm=self.vr.nome(r["vm"]), protocolo=p, interna=r["interna"],
                                    porta_wan=r["wan"], externa=e, destino=r["destino"], porta_destino=r["porta"])
                               for (p, e), r in list(self.regras.items())[-32:]])

    def domestica(self, vm, protocolo, interna, agora):
        for (p, e), r in self.vr.portas.regras.items():
            if (p, r["id"], r["interna"]) == (protocolo, vm, interna):
                return e
        if not self.cgnat:
            return
        # O primeiro NAT conserva a porta para todos os destinos. Somente o
        # segundo NAT aloca uma porta pública por destino.
        for (p, e), r in self.domesticas.items():
            if (p, r["vm"], r["interna"]) == (protocolo, vm, interna):
                r["fim"] = agora + 120
                return e
        for e in range(40000, 40000 + BLOCO):
            chave = protocolo, e
            if chave not in self.domesticas and chave not in self.vr.portas.regras:
                self.domesticas[chave] = dict(vm=vm, interna=interna, fim=agora + 120)
                return e

    def origem(self, vm, protocolo, interna, destino, porta):
        agora = time.monotonic()
        wan = self.domestica(vm, protocolo, interna, agora)
        if (not self.cgnat and wan is not None) or (self.cgnat and wan is None):
            return wan
        for (p, e), r in self.regras.items():
            if (p, r["vm"], r["interna"]) != (protocolo, vm, interna):
                continue
            if self.cgnat and (wan, destino, porta) != (r["wan"], r["destino"], r["porta"]):
                continue
            break
        else:
            for _ in range(BLOCO):
                e = BASE + BLOCO * self.indice + self.proxima
                self.proxima = (self.proxima + 1) % BLOCO
                chave = protocolo, e
                if chave not in self.regras and chave not in self.vr.portas.regras:
                    r = self.regras[chave] = dict(vm=vm, interna=interna, wan=wan or e, pares={})
                    break
            else:
                return
        r.update(destino=destino, porta=porta, fim=agora + 120)
        if len(r["pares"]) >= 32 and (destino, porta) not in r["pares"]:
            del r["pares"][next(iter(r["pares"]))]
        r["pares"][destino, porta] = agora + 120
        return e

    def enviar(self, q, vm, escritor):
        if self.vr.clientes.get(vm) is not escritor or self.vr.suspensa(vm):
            return
        destino = socket.inet_ntoa(q[30:34])
        interna, porta = struct.unpack("!HH", q[34:38])
        alvo = casa(destino, porta)
        if destino == LAB and porta in PORTAS_LAB:
            alvo = "lab"
        if destino != SERVIDOR and (alvo is None or alvo == self.indice):
            return
        protocolo = "TCP" if q[23] == 6 else "UDP"
        externa = self.origem(vm, protocolo, interna, destino, porta)
        if externa is None:
            self.negadas += 1
            return
        q = traduzir(q, self.publico, destino, externa, porta)
        self.vr.registro.contar("transito", "enviados", q)
        if destino == SERVIDOR:
            if porta == 7000:
                self.servidor(q, externa)
            return
        try:
            self.canal.sendto(q, f"{self.prefixo}-{alvo}")
        except OSError:
            self.negadas += 1

    def servidor(self, q, externa):
        # Refletor distribuído. Cada VR vê o endereço após a última tradução.
        dado = f"{self.publico}:{externa}\n".encode()
        if q[23] == 17:
            resposta = q[:14] + ip.ipv4_udp(q[30:34], q[26:30], 7000, externa, dado)
        elif q[47] & 2:
            resposta = igd.tcp(q, 7000, int.from_bytes(q[38:42], "big") + 1, 18)
        elif q[47] == 16 and int.from_bytes(q[42:46], "big") == 7001:
            resposta = igd.tcp(q, 7001, int.from_bytes(q[38:42], "big"), 25, dado)
        else:
            return
        self.receber(resposta)

    def ler(self):
        try:
            q, caminho = self.canal.recvfrom(65536)
        except BlockingIOError:
            return
        if self.vr.v6 and len(q) >= 62 and q[12:14] == b"\x86\xdd":
            i = int.from_bytes(q[28:30], "big") - 1
            if (0 <= i < MAX_CASAS and caminho == f"{self.prefixo}-{i}"
                    and q[22:28] == self.vr.v6.prefixo[:6]):
                self.vr.v6.retorno(q, casa=True)
        elif valido(q):
            origem = socket.inet_ntoa(q[26:30])
            i = "lab" if origem == LAB else casa(origem, int.from_bytes(q[34:36], "big"))
            if i is not None and caminho == f"{self.prefixo}-{i}":
                self.receber(q)

    def receber(self, q):
        if self.vr.v6 and not self.vr.v6.ipv4:
            return
        if q[30:34] != ip.endereco(self.publico):
            return
        origem = socket.inet_ntoa(q[26:30])
        porta, externa = struct.unpack("!HH", q[34:38])
        chave = ("TCP" if q[23] == 6 else "UDP", externa)
        fixa = None if self.cgnat else self.vr.portas.regras.get(chave)
        r = self.regras.get(chave)
        if fixa:
            vm, interna = fixa["id"], fixa["interna"]
        elif r and r["pares"].get((origem, porta), 0) > time.monotonic():
            vm, interna = r["vm"], r["interna"]
            if self.cgnat:
                local = chave[0], r["wan"]
                d = self.domesticas.get(local) or self.vr.portas.regras.get(local)
                if not d or (d.get("vm", d.get("id")), d["interna"]) != (vm, interna):
                    self.negadas += 1
                    return
        else:
            self.negadas += 1
            return
        if vm not in self.vr.clientes or self.vr.suspensa(vm):
            return
        v = self.vr.vms[vm]
        q = traduzir(q, origem, v["ipv4"], porta, interna)
        q = bytes.fromhex(v["mac"].replace(":", "")) + b"\x52\x55" + self.vr.filtro.gateway + q[12:]
        if not self.vr.bloqueios.retorno(q, self.vr.filtro.dns):
            self.negadas += 1
            return
        self.vr.registro.contar("transito", "recebidos", q)
        self.vr.enlaces.passar(None, "recepcao", q, self.entregar, vm, self.vr.clientes[vm])

    def entregar(self, q, vm, escritor):
        if self.vr.clientes.get(vm) is escritor and not self.vr.suspensa(vm):
            self.vr.enlaces.passar(vm, "recepcao", q, self.vr.entregar, vm, escritor, None)
