"""Concessões de portas do laboratório, compartilhadas por IGD, NAT-PMP e PCP."""
import socket
import struct
import time
import xml.etree.ElementTree as ET

if __package__:
    from . import redes
else:
    import redes

EXTERNO = "127.0.0.1"
IPV4 = bytes(10) + b"\xff\xff"
IGD = "urn:schemas-upnp-org:device:InternetGatewayDevice:1"
WAN = "urn:schemas-upnp-org:service:WANIPConnection:1"
SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
MODOS = ("off", "segundo", "externo", "malformado", "grande", "inesperado")
PADRAO = dict(upnp=False, natpmp=False, ssdp="off")


class Recusa(ValueError):
    pass


class Portas:
    def __init__(self, vr):
        self.vr = vr
        self.inicio = time.monotonic()
        self.cfg = {k: redes.opcoes(vr.rede).get(k, v) for k, v in PADRAO.items()}
        self.regras = {}
        self.fluxos = {}

    @property
    def externo(self):
        return self.vr.transito.wan if self.vr.transito else EXTERNO

    def resumo(self):
        return [dict(vm=self.vr.nome(r["id"]), ipv4=r["ipv4"], protocolo=p, externa=e,
                     interna=r["interna"], metodo="pcp" if r["dono"][3] is not None else r["metodo"],
                     restante_s=max(0, int(r["fim"] - time.monotonic())))
                for (p, e), r in self.regras.items()]

    def remover(self, chave):
        r = self.regras[chave]
        self.vr.publicar(False, *chave, r["ipv4"], r["interna"])
        del self.regras[chave]
        self.fluxos = {k: v for k, v in self.fluxos.items() if v[0] != chave}

    def limpar(self, vm=None, tudo=False):
        agora = time.monotonic()
        for chave, r in list(self.regras.items()):
            if tudo or r["id"] == vm or r["fim"] <= agora or not self.cfg[r["metodo"]]:
                try:
                    self.remover(chave)
                except redes.ErroRede:
                    # Encerrar o auxiliar libera seus listeners mesmo se o monitor falhar.
                    self.vr.fim.set()
                    raise
        self.fluxos = {k: v for k, v in self.fluxos.items() if v[1] > agora}

    def mapear(self, vm, metodo, protocolo, interna, externa, prazo, nonce=None):
        reservado = {1900, 5351, 5000, 5001, *(v["ssh_porta"] for v in self.vr.vms.values())}
        if (not self.cfg[metodo] or protocolo not in ("TCP", "UDP") or prazo < 0
                or any(not 1024 <= p <= 65535 or p in reservado for p in (interna, externa))):
            raise Recusa(606)
        chave = protocolo, externa
        dono = vm, metodo, interna, nonce
        regra = self.regras.get(chave)
        if regra and regra["dono"] != dono:
            raise Recusa(718)
        if not prazo:
            if regra:
                self.remover(chave)
            return 0
        endereco = self.vr.vms[vm]["ipv4"]
        if not regra:
            if len(self.regras) >= 64:
                raise Recusa(728)
            self.vr.publicar(True, protocolo, externa, endereco, interna)
        prazo = min(prazo, 86400)
        self.regras[chave] = dict(id=vm, dono=dono, metodo=metodo, ipv4=endereco,
                                  interna=interna, fim=time.monotonic() + prazo)
        return prazo

    def permite(self, vm, q, entrada):
        # Nunca aceitar uma conexão iniciada pela VM para um serviço do host.
        if (self.vr.transito or not self.regras or len(q) < 42 or q[12:15] != b'\x08\x00E'
                or int.from_bytes(q[20:22], "big") & 0x3fff or q[23] not in (6, 17)):
            return False
        tcp = q[23] == 6
        if tcp and len(q) < 54:
            return False
        a, b = struct.unpack("!HH", q[34:38])
        local, remoto = (b, a) if entrada else (a, b)
        proto = "TCP" if tcp else "UDP"
        fluxo = vm, proto, local, remoto
        agora = time.monotonic()
        if not tcp and self.vr.bloqueios.udp:
            return False
        if entrada:
            if tcp and self.vr.bloqueios.entrada and q[47] & 0x12 == 2:
                return False
            if not tcp or q[47] & 2:
                for chave, r in self.regras.items():
                    if (chave[0], r["id"], r["interna"]) == (proto, vm, local) and r["fim"] > agora:
                        if len(self.fluxos) < 2048:
                            self.fluxos[fluxo] = chave, agora + (3600 if tcp else 30)
                        break
        elif tcp and not q[47] & 0x14:
            return False
        if fluxo not in self.fluxos:
            return False
        chave, limite = self.fluxos[fluxo]
        if limite <= agora or self.regras[chave]["fim"] <= agora:
            return False
        if tcp and q[47] & 4:
            del self.fluxos[fluxo]
        return True

    def datagrama(self, vm, d):
        if not self.cfg["natpmp"] or len(d) < 2 or d[1] & 128:
            return
        versao, op = d[:2]
        epoca = int(time.monotonic() - self.inicio)
        externo = socket.inet_aton(self.externo)
        if versao == 0:
            if op == 0 and len(d) == 2:
                return struct.pack("!BBHI", 0, 128, 0, epoca) + externo
            if op not in (1, 2) or len(d) != 12:
                return
            interna, externa, prazo = struct.unpack("!HHI", d[4:])
            externa = externa or interna
            erro = 0
            try:
                prazo = self.mapear(vm, "natpmp", "TCP" if op == 2 else "UDP", interna, externa, prazo)
            except (ValueError, redes.ErroRede):
                erro, prazo = 2, 0
            return struct.pack("!BBHIHHI", 0, op + 128, erro, epoca, interna, externa, prazo)
        if versao != 2 or len(d) < 24:
            return
        erro, prazo, corpo = 0, 0, b""
        if d[8:24] != IPV4 + socket.inet_aton(self.vr.vms[vm]["ipv4"]):
            erro = 12
        elif op == 1 and len(d) == 60:
            interna, externa = struct.unpack("!HH", d[40:44])
            externa = externa or interna
            try:
                prazo = self.mapear(vm, "natpmp", {6: "TCP", 17: "UDP"}.get(d[36]), interna, externa,
                                    int.from_bytes(d[4:8], "big"), d[24:36])
                corpo = d[24:42] + struct.pack("!H", externa) + IPV4 + externo
            except (ValueError, redes.ErroRede):
                erro = 2
        elif op or len(d) != 24:
            erro = 4
        return struct.pack("!BBBBII12x", 2, op + 128, 0, erro, prazo, epoca) + corpo

    def acao(self, vm, nome, args):
        if nome == "GetExternalIPAddress":
            return dict(ExternalIPAddress=self.externo)
        if nome == "GetGenericPortMappingEntry":
            i = int(args["PortMappingIndex"])
            regras = self.resumo()
            if not 0 <= i < len(regras):
                raise Recusa(713)
            r = regras[i]
            return dict(RemoteHost="", ExternalPort=r["externa"], Protocol=r["protocolo"],
                        InternalPort=r["interna"], InternalClient=r["ipv4"], Enabled=1,
                        PortMappingDescription="Portbench", LeaseDuration=r["restante_s"])
        if nome not in ("AddPortMapping", "DeletePortMapping"):
            raise Recusa(401)
        p, e = args["Protocol"], int(args["ExternalPort"])
        if args.get("RemoteHost"):
            raise Recusa(726)
        if nome == "AddPortMapping":
            if args["InternalClient"] != self.vr.vms[vm]["ipv4"] or args["Enabled"] != "1":
                raise Recusa(606)
            self.mapear(vm, "upnp", p, int(args["InternalPort"]), e, int(args["LeaseDuration"]) or 86400)
        else:
            regra = self.regras.get((p, e))
            if not regra:
                raise Recusa(714)
            self.mapear(vm, "upnp", p, regra["interna"], e, 0)
        return {}

    def soap(self, vm, dados):
        try:
            texto = dados.decode("utf8")
            if "<!" in texto or "\0" in texto:
                raise ValueError
            acao = ET.fromstring(texto).find(f"{{{SOAP}}}Body")[0]
            nome = acao.tag.removeprefix("{" + WAN + "}")
            if nome == acao.tag:
                raise Recusa(401)
            args = {f.tag.split("}")[-1].removeprefix("New"): f.text or "" for f in acao}
            valores = self.acao(vm, nome, args)
            campos = "".join(f"<New{k}>{v}</New{k}>" for k, v in valores.items())
            corpo = f'<u:{nome}Response xmlns:u="{WAN}">{campos}</u:{nome}Response>'
            status = 200
        except (ValueError, KeyError, TypeError, IndexError, ET.ParseError, redes.ErroRede) as erro:
            codigo = erro.args[0] if isinstance(erro, Recusa) else 402
            corpo = ('<s:Fault><faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring>'
                     '<detail><UPnPError xmlns="urn:schemas-upnp-org:control-1-0">'
                     f'<errorCode>{codigo}</errorCode></UPnPError></detail></s:Fault>')
            status = 500
        return status, f'<s:Envelope xmlns:s="{SOAP}"><s:Body>{corpo}</s:Body></s:Envelope>'.encode()
