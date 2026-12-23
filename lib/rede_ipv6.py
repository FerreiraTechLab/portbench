"""IPv6 do laboratório: SLAAC, DNS, refletor e filtro por família."""
import asyncio
import ipaddress
import json
import struct
import time

if __package__:
    from . import igd, rede_ipv4 as ip
else:
    import igd
    import rede_ipv4 as ip

CENARIOS = ("dual-stack", "ipv6")
IP6 = b"\x86\xdd"
MAC = bytes.fromhex("525600000002")
ZERO = bytes(16)
IPV6 = ipaddress.IPv6Address
LINK = IPV6("fe80::2").packed
TODOS = IPV6("ff02::1").packed
REDE = IPV6("fd42:7062::").packed[:6]


def pacote(mac, origem, destino, proto, dados, saltos=64):
    cab = struct.pack("!IHBB", 6 << 28, len(dados), proto, saltos)
    pos = {58: 2, 17: 6, 6: 16}[proto]
    dados = dados[:pos] + bytes(2) + dados[pos+2:]
    soma = igd.soma(origem + destino + struct.pack("!II", len(dados), proto) + dados)
    if proto == 17 and soma == bytes(2):
        soma = b"\xff\xff"
    return mac + MAC + IP6 + cab + origem + destino + dados[:pos] + soma + dados[pos+2:]


def udp(a, b, dados):
    return struct.pack("!HHHH", a, b, len(dados)+8, 0) + dados


class Rede6:
    def __init__(self, vr, enviar):
        self.vr = vr
        self.enviar = enviar
        self.ipv4 = vr.rede["cenario"] != "ipv6"
        self.ipv6 = True
        self.backend = False
        self.rota = False
        self.locais = ()
        self.donos = {}
        self.proximo = 0
        self.fluxos = {}
        self.prefixo = REDE + struct.pack("!H", vr.transito.indice + 1)
        self.rede = ipaddress.IPv6Network((self.prefixo + bytes(8), 64))
        self.gateway = self.rede[2].packed
        self.dns = self.rede[3].packed
        self.servidor = self.rede[0x7000].packed

    def resumo(self):
        return dict(ipv4=self.ipv4, ipv6=self.ipv6, prefixo=str(self.rede), dns=str(IPV6(self.dns)),
                    servidor=str(IPV6(self.servidor)), rota_host=self.rota, backend=self.backend,
                    saida_ipv6=self.externa())

    def externa(self):
        return self.ipv6 and self.backend and self.rota and self.vr.estado.permitida

    def enderecos(self, vm):
        return [str(IPV6(a)) for a, k in self.donos.items() if vm == k and a.startswith(self.prefixo)]

    def liberar(self, vm):
        self.donos = {a: k for a, k in self.donos.items() if k != vm}
        self.fluxos = {f: k for f, k in self.fluxos.items() if k[0] != vm}

    async def rotas(self):
        try:
            proc = await asyncio.create_subprocess_exec(
                "ip", "-j", "-6", "route", "show", "table", "all", stdout=asyncio.subprocess.PIPE)
            dados, _ = await proc.communicate()
            rotas = json.loads(dados) if not proc.returncode else []
            self.locais = tuple(ipaddress.IPv6Network(r["dst"], strict=False) for r in rotas
                                if r.get("dst") not in (None, "default", "::/0"))
            self.rota = any(r.get("dst") in ("default", "::/0") and r.get("dev") not in (None, "lo")
                            and r.get("type", "unicast") == "unicast" for r in rotas)
        except (ValueError, OSError, TypeError):
            self.rota = False

    def anuncio(self):
        ra = struct.pack("!BBHBBHII", 134, 0, 0, 64, 0, 180, 0, 0)
        ra += b"\x01\x01" + MAC
        ra += struct.pack("!BBBBIII", 3, 4, 64, 192, 3600, 1800, 0) + self.rede.network_address.packed
        ra += struct.pack("!BBHI", 25, 3, 0, 180) + self.dns
        return pacote(bytes.fromhex("333300000001"), LINK, TODOS, 58, ra, 255)

    def anunciar(self, agora):
        if agora >= self.proximo:
            self.proximo = agora + 10
            self.fluxos = {f: k for f, k in self.fluxos.items() if k[1] > agora}
            for vm, escritor in self.vr.clientes.items():
                if not self.vr.suspensa(vm):
                    self.enviar(escritor, self.anuncio())

    def resolver(self, d):
        nome = b"\x05teste\x09portbench\x04test\0"
        fim = 12 + len(nome)
        if (len(d) < fim + 4 or d[12:fim].lower() != nome or d[4:6] != b"\0\1"
                or d[2] & 128 or d[fim+2:fim+4] != b"\0\1"):
            return
        tipo = int.from_bytes(d[fim:fim+2], "big")
        valor = {1: ip.endereco("203.0.113.1") if self.ipv4 else None,
                 28: self.servidor if self.ipv6 else None}.get(tipo)
        cab = d[:2] + struct.pack("!5H", 0x8180, 1, int(bool(valor)), 0, 0) + d[12:fim+4]
        return cab + (struct.pack("!HHHIH", 0xc00c, tipo, 1, 0, len(valor)) + valor if valor else b"")

    def dns4(self, q, escritor):
        if q[23:24] != b"\x11" or q[30:34] != self.vr.filtro.dns or q[36:38] != b"\0\x35":
            return False
        dados = self.resolver(q[42:]) if not self.vr.bloqueios.dns else None
        if dados:
            self.enviar(escritor, q[6:12] + b"\x52\x55" + q[30:34] + ip.IP +
                        ip.ipv4_udp(q[30:34], q[26:30], 53, int.from_bytes(q[34:36], "big"), dados))
            return True
        return False

    def receber(self, q, vm, escritor):
        if len(q) < 62 or q[14] >> 4 != 6:
            return
        if self.vr.suspensa(vm):
            self.vr.registro.descartar("pausa")
            return
        n = int.from_bytes(q[18:20], "big")
        proto, origem, destino = q[20], q[22:38], q[38:54]
        d = q[54:54+n]
        if len(d) != n or n < 8 or proto not in (6, 17, 58):
            return
        if proto == 58 and d[0] == 133 and q[21] == 255:
            self.enviar(escritor, self.anuncio())
            return
        locais = (LINK, self.gateway, self.dns, self.servidor, self.rede.network_address.packed)
        nd = proto == 58 and d[0] in (135, 136)
        # O Linux também usa uma opção nonce durante detecção de duplicatas.
        if nd and (q[21] != 255 or n not in (24, 32) or
                   (n == 32 and not (origem == ZERO and d[24:26] == b"\x0e\x01")
                    and (d[24] not in (1, 2) or d[25] != 1 or d[26:32] != q[6:12]))):
            return
        candidato = d[8:24] if nd and origem == ZERO and d[0] == 135 else origem
        if (candidato in locais or not (candidato.startswith(self.prefixo) or IPV6(candidato).is_link_local)
                or self.donos.get(candidato, vm) != vm):
            return
        if candidato not in self.donos and list(self.donos.values()).count(vm) < 12:
            self.donos[candidato] = vm
        if self.donos.get(candidato) != vm:
            return
        if nd and d[0] == 136 and self.donos.get(d[8:24]) != vm:
            return
        if nd and d[0] == 135 and d[8:24] in locais:
            alvo = d[8:24]
            na = bytes.fromhex("88000000e0000000") + alvo + b"\x02\x01" + MAC
            self.enviar(escritor, pacote(q[6:12], alvo, origem, 58, na, 255))
            return
        if not self.ipv6:
            # Como um roteador de casa sem o IPv6 da operadora: o DNS da LAN ainda responde na hora.
            # Calado, ele travaria quem resolve nomes (o Dropbear do KNULLI consulta o reverso antes do banner).
            if proto == 17 and destino == self.dns and d[2:4] == b"\0\x35":
                self.responder_dns(q, d, False)
            else:
                self.vr.registro.descartar("familia")  # família cortada: mede a perda vista pela aplicação
            return
        if proto == 58 and d[0] not in (128, 129, 135, 136):
            return
        if proto == 6 and (n < 20 or not 20 <= (d[12] >> 4) * 4 <= n):
            return
        if proto == 17 and int.from_bytes(d[4:6], "big") != n:
            return
        self.vr.registro.contar(vm, "enviados", q)
        self.vr.enlaces.passar(vm, "envio", q[:54+n], self.comutar, vm, escritor)

    def comutar(self, q, vm, escritor):
        if not self.ipv6 or self.vr.suspensa(vm) or self.vr.clientes.get(vm) is not escritor:
            return
        proto, origem, destino, d = q[20], q[22:38], q[38:54], q[54:]
        a, b = struct.unpack("!HH", d[:4])
        if destino in (self.servidor, self.dns, self.gateway, LINK):
            resposta = None
            if proto == 58 and d[0] == 128:
                resposta = b"\x81" + d[1:]
            elif destino == self.dns and proto == 17 and b == 53:
                valor = None if self.vr.bloqueios.dns else self.resolver(d[8:])
                if valor is not None:
                    resposta = udp(b, a, valor)
                elif self.externa() and not self.vr.bloqueios.dns:
                    self.sair(q, vm)
                    return
                else:
                    # Sem saída: NXDOMAIN no reverso privado e SERVFAIL no resto. Com o bloqueio de DNS
                    # (T08.5), só o reverso privado, como no IPv4.
                    self.responder_dns(q, d, self.vr.bloqueios.dns)
                    return
            elif destino == self.servidor and b == 7000:
                texto = f"[{IPV6(origem)}]:{a}\n".encode()
                if proto == 17 and not self.vr.bloqueios.udp:
                    resposta = udp(b, a, texto)
                elif proto == 6:
                    seq, ack = struct.unpack("!II", d[4:12])
                    if d[13] & 2:
                        resposta = struct.pack("!HHIIBBH4x", b, a, 7000, (seq+1) % 2**32, 80, 18, 32768)
                    elif d[13] == 16 and ack == 7001:
                        resposta = struct.pack("!HHIIBBH4x", b, a, ack, seq, 80, 25, 32768) + texto
            if resposta:
                self.entregar(pacote(q[6:12], destino, origem, proto, resposta), vm)
            return
        if IPV6(destino).is_multicast or destino in self.donos:
            if not self.vr.isolamento:
                for k in self.vr.clientes:
                    if k != vm and (IPV6(destino).is_multicast or self.donos.get(destino) == k):
                        self.entregar(q, k)
            return
        if proto not in (6, 17) or not origem.startswith(self.prefixo):
            return
        if self.vr.bloqueios.udp and proto == 17 or self.vr.bloqueios.dns and b == 53:
            return
        if self.vr.bloqueios.https and b == 443:
            return
        if destino.startswith(REDE) and not self.vr.isolamento:
            i = int.from_bytes(destino[6:8], "big") - 1
            if 0 <= i < 48 and i != self.vr.transito.indice:
                self.vr.enlaces.passar(None, "envio", q, self.outra_casa, i, vm)
        elif self.global_permitido(destino):
            if self.externa():
                self.vr.enlaces.passar(None, "envio", q, self.sair, vm)
            elif not self.vr.estado.permitida:
                self.vr.registro.descartar("corte")  # sairia pelo IPv6 do PC se a internet estivesse ligada

    def responder_dns(self, q, d, apenas_reverso):
        valor = ip.dns_offline(d[8:], apenas_reverso)
        if valor is None:
            self.vr.registro.descartar("bloqueio" if apenas_reverso else "familia")
            return
        a, b = struct.unpack("!HH", d[:4])
        resposta = pacote(q[6:12], q[38:54], q[22:38], 17, udp(b, a, valor))
        vm = self.donos.get(q[22:38])
        if self.ipv6:
            self.entregar(resposta, vm)  # passa pelo enlace do console, como as outras respostas do VR
        elif vm in self.vr.clientes:
            self.enviar(self.vr.clientes[vm], resposta)

    def global_permitido(self, addr):
        remoto = IPV6(addr)
        return (addr[0] >> 5 == 1 and remoto.is_global and not remoto.is_reserved
                and not remoto.sixtofour and not remoto.teredo and not any(remoto in r for r in self.locais))

    def outra_casa(self, q, i, vm):
        if self.ipv6 and not self.vr.suspensa(vm) and self.donos.get(q[22:38]) == vm:
            try:
                self.vr.transito.canal.sendto(q, f"{self.vr.transito.prefixo}-{i}")
            except OSError:
                self.vr.registro.descartar("transito")

    def sair(self, q, vm):
        if not self.externa() or self.vr.suspensa(vm) or self.donos.get(q[22:38]) != vm:
            return
        if not (q[38:54] == self.dns or self.global_permitido(q[38:54])):
            return
        chave = q[20], q[38:54], q[22:38], q[56:58], q[54:56]
        if len(self.fluxos) < 4096 or chave in self.fluxos:
            self.fluxos[chave] = vm, time.monotonic() + 180
            self.enviar(self.vr.wan, MAC + q[6:])

    def retorno(self, q, casa=False):
        if not self.ipv6 or len(q) < 62:
            return
        vm = self.donos.get(q[38:54])
        if not casa and q[20] == 58 and q[54] == 135:
            alvo = q[62:78]
            k = self.donos.get(alvo)
            if k and self.externa():
                mac = bytes.fromhex(self.vr.vms[k]["mac"].replace(":", ""))
                na = bytes.fromhex("8800000060000000") + alvo + b"\x02\x01" + mac
                r = pacote(q[6:12], alvo, q[22:38], 58, na, 255)
                self.enviar(self.vr.wan, r[:6] + mac + r[12:])
            return
        if not vm or q[20] not in (6, 17) or (q[20] == 6 and len(q) < 74):
            return
        if casa:
            if self.vr.isolamento or self.vr.bloqueios.entrada and q[20] == 6 and q[67] & 0x12 == 2:
                return
        else:
            chave = q[20], q[22:38], q[38:54], q[54:56], q[56:58]
            if not self.externa() or self.fluxos.get(chave, (None,))[0] != vm:
                return
        if self.vr.bloqueios.udp and q[20] == 17 and q[54:56] != b"\0\x35":
            return
        mac = bytes.fromhex(self.vr.vms[vm]["mac"].replace(":", ""))
        self.vr.enlaces.passar(None, "recepcao", mac + MAC + q[12:], self.entregar, vm)

    def entregar(self, q, vm):
        if vm in self.vr.clientes and self.ipv6 and not self.vr.suspensa(vm):
            self.vr.enlaces.passar(vm, "recepcao", q, self.vr.entregar, vm, self.vr.clientes[vm], None)
