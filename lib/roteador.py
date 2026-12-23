"""VR do portbench. Uma instância por usuário e ID de rede, sem TAP nem sudo."""
import asyncio
import ctypes
import fcntl
import json
import os
from pathlib import Path
import signal
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

if __package__:
    from . import bloqueios, enlace, eventos, igd, mesh, portas, redes, transito, rede_ipv4 as ip, rede_ipv6 as ip6
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import bloqueios
    import enlace
    import eventos
    import igd
    import mesh
    import portas
    import transito
    import redes
    import rede_ipv4 as ip
    import rede_ipv6 as ip6


def linha(dados):
    return (json.dumps(dados, separators=(",", ":")) + "\n").encode()


def pasta_vr(base, chave):
    pasta = Path(base) / f"pbvr-{os.getuid()}" / chave
    for d in (pasta.parent, pasta):
        d.mkdir(mode=0o700, exist_ok=True)
        st = d.lstat()
        redes.exigir(d.is_dir() and not d.is_symlink() and st.st_uid == os.getuid()
                     and not st.st_mode & 0o077, f"diretório inseguro: {d}")
    return pasta


class Gerente:
    """API interna síncrona para os consumidores da CLI e do agente."""
    def __init__(self, rede, base=None):
        redes.validar({"versao": 1, "redes": [rede]})
        self.rede = rede
        self.pasta = pasta_vr(base or os.getenv("XDG_RUNTIME_DIR") or "/tmp", rede["id"])
        self.controle = self.pasta / "ctl"

    def _pedido(self, acao, vm=None, valor=None):
        if not self.controle.is_socket():
            return None
        with socket.socket(socket.AF_UNIX) as canal:
            canal.settimeout(5)
            try:
                canal.connect(str(self.controle))
                canal.sendall(linha(dict(acao=acao, vm=vm, valor=valor)))
                with canal.makefile("rb") as entrada:
                    # Até 500 eventos com as métricas das trocas podem passar de 64 KiB.
                    dados = entrada.readline(1024 * 1024 if acao == "eventos" else 65536)
            except (FileNotFoundError, ConnectionRefusedError, ConnectionResetError, BrokenPipeError):
                return None
            if not dados:
                return None
            resposta = json.loads(dados)
        if not resposta["ok"]:
            raise redes.ErroRede(resposta["codigo_erro"], resposta["erro"])
        return resposta

    def comando(self, acao, vm=None, valor=None):
        try:
            return self._comando(acao, vm, valor)
        except (OSError, ValueError, subprocess.TimeoutExpired) as erro:
            raise redes.ErroRede("erro_vr", f"falha no controle do roteador: {erro}") from erro

    def _comando(self, acao, vm, valor):
        with (self.pasta / "trava").open("a") as trava:
            redes.aguardar_trava(trava)
            if acao == "iniciar":
                redes.validar({"versao": 1, "redes": [self.rede]})
                redes.exigir(any(v["id"] == vm for v in self.rede["vinculos"]), "VM sem vínculo")
                valor = {"rede": self.rede, "ssh": valor is not False}
            resposta = self._pedido(acao, vm, valor)
            if resposta is not None and acao != "encerrar":
                return resposta
            # O socket de controle pode desaparecer antes de o QEMU liberar as
            # portas. Esperar o dono anterior sem remover ou sinalizar seus PIDs.
            with (self.pasta / "ativo").open("a") as ativo:
                for _ in range(100):
                    try:
                        fcntl.flock(ativo, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        time.sleep(.05)
                else:
                    raise redes.ErroRede("ocupado", "o roteador anterior ainda está encerrando")
            if acao in ("estado", "encerrar"):
                return dict(ok=True, **redes.Execucao(self.rede["cenario"], redes.opcoes(self.rede)["saida"]).resumo(), clientes=[])
            redes.exigir(acao == "iniciar", "roteador desligado", "rede_inativa")
            for programa in ("qemu-system-aarch64", "ip"):
                redes.exigir(shutil.which(programa), f"programa ausente: {programa}", "dependencia_ausente")
            # Não herdar o terminal, a trava ou os descritores de uma VM.
            with tempfile.TemporaryFile() as config, (self.pasta / "log").open("w") as log:
                config.write(linha(dict(rede=self.rede, vm=vm, ssh=valor["ssh"])))
                config.seek(0)
                proc = subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), str(self.pasta)],
                                        stdin=config, stdout=log, stderr=log, start_new_session=True)
            for _ in range(150):
                if proc.poll() is not None:
                    detalhe = (self.pasta / "log").read_text(errors="replace").strip()[-500:]
                    raise redes.ErroRede("falha_inicio", detalhe or "roteador encerrou ao iniciar")
                resposta = self._pedido(acao, vm, valor)
                if resposta:
                    threading.Thread(target=proc.wait, daemon=True).start()
                    return resposta
                time.sleep(.05)
            proc.terminate()
            proc.wait(timeout=5)
            raise redes.ErroRede("falha_inicio", "tempo esgotado ao iniciar o roteador")


async def quadro(leitor):
    n, = struct.unpack("!I", await leitor.readexactly(4))
    if not 14 <= n <= 65536:
        raise ValueError("quadro inválido")
    return await leitor.readexactly(n)


def enviar(destino, q):
    # Um console lento não deve paralisar o VR ou acumular dados sem limite.
    if not destino.is_closing() and destino.transport.get_write_buffer_size() < 262144:
        destino.write(struct.pack("!I", len(q)) + q)


def acompanhar_pai(pid):
    # O QEMU auxiliar não pode manter as portas SSH se o VR morrer abruptamente.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGTERM, 0, 0, 0) != 0 or os.getppid() != pid:
        os._exit(1)


class Roteador:
    def __init__(self, pasta, rede):
        self.pasta, self.rede = pasta, rede
        cfg = redes.opcoes(rede)
        self.estado = redes.Execucao(rede["cenario"], cfg["saida"])
        self.isolamento = cfg["isolamento"]
        self.dns_dhcp = ip.endereco(redes.dns_dhcp(rede))
        self.filtro = ip.Politica(rede)
        self.vms = {v["id"]: v for v in rede["vinculos"]}
        self.clientes = {}
        self.pendentes = {}
        self.pausas = set()
        self.mesh = mesh.Mesh(self) if rede["cenario"] == "easymesh" else None
        self.concessoes = set()
        self.fim = asyncio.Event()
        self.servidores = []
        self.qemu = self.wan = None
        self.ssh = set()
        self.enlaces = enlace.Enlaces()
        self.bloqueios = bloqueios.Bloqueios()
        self.geracao_wan = 0
        self.registro = eventos.Registro()
        self.v6 = None
        self.transito = transito.Transito(self) if rede["cenario"] in transito.CENARIOS else None
        self.portas = portas.Portas(self)
        self.igd = igd.IGD(self.portas)
        self.interrupcoes = {}  # id -> interrupção agendada ou em curso (T08.3)
        self.n_interrupcao = 0

    def nome(self, vm):
        return "wan" if vm is None else self.vms[vm]["nome"]

    def familia(self, nome, ativa):
        redes.exigir(self.v6 and nome in ("ipv4", "ipv6") and type(ativa) is bool, "família inválida")
        redes.exigir(not (nome == "ipv4" and ativa and self.rede["cenario"] == "ipv6"),
                     "IPv4 reservado à administração neste cenário")
        if getattr(self.v6, nome) != ativa:
            setattr(self.v6, nome, ativa)
            self.v6.proximo = 0
            self.v6.fluxos.clear()
            self.enlaces.esvaziar(None)
            for k in self.clientes:
                self.enlaces.esvaziar(k)
            self.registro.anotar("familia", nome, ativa)

    def _internet(self, valor, origem="manual"):
        anterior = self.estado.permitida
        self.estado.internet(valor)
        if anterior != valor:
            self.geracao_wan += 1
            if self.v6:
                self.v6.fluxos.clear()
            self.enlaces.esvaziar(None)
            self.registro.anotar("internet", "wan", valor, origem)

    def _pausa(self, vm, valor, origem="manual"):
        if valor == (vm in self.pausas):
            return
        if valor:
            self.enlaces.esvaziar(vm)
        (self.pausas.add if valor else self.pausas.discard)(vm)
        self.registro.anotar("pausa", self.nome(vm), valor, origem)

    def suspensa(self, vm):
        return vm in self.pausas or (self.mesh is not None and self.mesh.suspensa(vm))

    def interromper(self, vm, duracao, em):
        """Corta a internet (vm=None) ou o cabo de um console por um tempo e restaura o estado de antes."""
        for campo, x, minimo in (("duração", duracao, 0.1), ("início", em, 0)):
            redes.exigir(type(x) in (int, float) and minimo <= x <= 86400, f"{campo} inválido: use 0 a 86400 s")
        alvo = vm or "internet"
        redes.exigir(all(i["alvo_id"] != alvo for i in self.interrupcoes.values()),
                     "já há uma interrupção agendada ou em curso para esse alvo", "conflito")
        if vm:
            redes.exigir(vm in self.clientes, "a VM não está conectada à rede", "vm_desligada")
        self.n_interrupcao += 1
        n = self.n_interrupcao
        agora = time.time()
        hora = lambda t: time.strftime("%H:%M:%S", time.localtime(t))
        self.interrupcoes[n] = dict(id=n, alvo_id=alvo, alvo="internet" if vm is None else self.nome(vm),
                                    duracao_s=duracao, inicio=hora(agora + em), fim=hora(agora + em + duracao),
                                    estado="agendada", antes=None, handle=None)
        self.registro.anotar("interrupcao", self.interrupcoes[n]["alvo"],
                             dict(id=n, duracao_s=duracao, em_s=em, estado="agendada"))
        if em:
            self.interrupcoes[n]["handle"] = asyncio.get_running_loop().call_later(em, self._comecar, n)
        else:
            self._comecar(n)

    def _comecar(self, n):
        item = self.interrupcoes.get(n)
        if not item:
            return
        vm = None if item["alvo_id"] == "internet" else item["alvo_id"]
        if vm is not None and vm not in self.clientes:
            self.interrupcoes.pop(n)
            self.registro.anotar("interrupcao", item["alvo"], dict(id=n, estado="cancelada",
                                                                   motivo="VM desconectada"), "agendada")
            return
        # Guardar o estado de antes: a restauração devolve exatamente ele, mesmo que já estivesse cortado.
        item["antes"] = self.estado.permitida if vm is None else vm in self.pausas
        if vm is None:
            self._internet(False, "agendada")
        else:
            self._pausa(vm, True, "agendada")
        item["estado"] = "ativa"
        self.registro.anotar("interrupcao", item["alvo"], dict(id=n, estado="ativa"), "agendada")
        item["handle"] = asyncio.get_running_loop().call_later(item["duracao_s"], self._terminar, n)

    def _terminar(self, n):
        item = self.interrupcoes.pop(n, None)
        if not item:
            return
        vm = None if item["alvo_id"] == "internet" else item["alvo_id"]
        if vm is None:
            self._internet(item["antes"], "restauracao")
        elif vm in self.clientes:
            self._pausa(vm, item["antes"], "restauracao")
        self.registro.anotar("interrupcao", item["alvo"], dict(id=n, estado="encerrada"), "restauracao")

    def restaurar(self):
        """Volta aos valores do cenário: sem interrupções, pausas, enlaces nem bloqueios."""
        for item in self.interrupcoes.values():
            if item["handle"]:
                item["handle"].cancel()
        self.interrupcoes.clear()
        if self.v6:
            self.familia("ipv4", self.rede["cenario"] != "ipv6")
            self.familia("ipv6", True)
        self.portas.limpar(tudo=True)
        if self.transito:
            self.transito.regras.clear()
            self.transito.domesticas.clear()
        self.portas = portas.Portas(self)
        self.igd = igd.IGD(self.portas)
        if self.mesh:
            for vm in self.clientes:
                self.mesh.limpar(vm)
            self.mesh = mesh.Mesh(self)
        self._internet(self.estado.padrao, "restauracao")
        for vm in list(self.pausas):
            self._pausa(vm, False, "restauracao")
        self.enlaces.encerrar()
        self.bloqueios.limpar()
        self.estado.observada = None
        self.registro.anotar("restaurar", None, dict(internet=self.estado.padrao))

    def resumo_interrupcoes(self):
        return [{k: v for k, v in i.items() if k not in ("handle", "alvo_id", "antes")}
                for i in self.interrupcoes.values()]

    def encaminhar(self, chave, habilitar):
        porta = self.vms[chave]["ssh_porta"]
        if not porta or habilitar == (chave in self.ssh):
            return
        regra = f"tcp:127.0.0.1:{porta}"
        if habilitar:
            comando = f"hostfwd_add nat {regra}-{self.vms[chave]['ipv4']}:22"
        else:
            comando = f"hostfwd_remove nat {regra}"
        try:
            self.monitor(comando, habilitar)
        except (OSError, ValueError) as erro:
            raise redes.ErroRede("erro_ssh", f"porta SSH {porta}: {erro}") from erro
        (self.ssh.add if habilitar else self.ssh.discard)(chave)

    def publicar(self, habilitar, protocolo, externa, endereco, interna):
        if self.transito:
            tabela = self.transito.domesticas if self.transito.cgnat else self.transito.regras
            redes.exigir(not habilitar or (protocolo, externa) not in tabela,
                         "porta em uso pelo trânsito", "conflito")
            self.registro.anotar("mapeamento", endereco, dict(ativo=habilitar, protocolo=protocolo,
                                                             externa=externa, interna=interna, via="transito"))
            return
        regra = f"{protocolo.lower()}:127.0.0.1:{externa}"
        comando = (f"hostfwd_add nat {regra}-{endereco}:{interna}" if habilitar
                   else f"hostfwd_remove nat {regra}")
        try:
            self.monitor(comando, habilitar)
        except (OSError, ValueError) as erro:
            raise redes.ErroRede("erro_porta", f"porta {externa}: {erro}") from erro
        self.registro.anotar("mapeamento", endereco, dict(ativo=habilitar, protocolo=protocolo,
                                                         externa=externa, interna=interna))

    def monitor(self, comando, habilitar):
        # O monitor é privado do VR. Não bloquear indefinidamente o comutador.
        with socket.socket(socket.AF_UNIX) as canal:
            canal.settimeout(2)
            canal.connect(str(self.pasta / "qmp"))
            with canal.makefile("rb") as f:
                json.loads(f.readline())
                for pedido in ({"execute": "qmp_capabilities"},
                               {"execute": "human-monitor-command",
                                "arguments": {"command-line": comando}}):
                    canal.sendall(linha(pedido))
                    while True:
                        resposta = json.loads(f.readline())
                        if "event" not in resposta:
                            break
                    if "error" in resposta:
                        raise ValueError(resposta["error"]["desc"])
        msg = resposta["return"].strip()
        if msg and not (not habilitar and msg.lower().endswith(" removed")):
            raise ValueError(msg)

    def liberar(self, chave):
        if self.v6:
            self.v6.liberar(chave)
        if self.transito:
            self.transito.limpar(chave)
        self.igd.limpar(chave)
        self.portas.limpar(chave)
        self.pendentes.pop(chave, None)
        reservado = ip.endereco(self.vms[chave]["ipv4"])
        self.filtro.ssh = {fluxo for fluxo in self.filtro.ssh if fluxo[0] != reservado}
        try:
            self.encaminhar(chave, False)
        except redes.ErroRede as erro:
            print(erro, file=sys.stderr, flush=True)
            self.fim.set()


    def socket_vm(self, chave):
        return self.pasta / ("v" + self.vms[chave]["mac"].replace(":", ""))

    async def rotas(self):
        while True:
            try:
                proc = await asyncio.create_subprocess_exec(
                    "ip", "-j", "-4", "route", "show", "table", "all", stdout=subprocess.PIPE)
                saida, _ = await proc.communicate()
                self.filtro.locais = ip.redes_locais(json.loads(saida)) if not proc.returncode else None
            except (OSError, ValueError, TypeError):
                self.filtro.locais = None
            if self.v6:
                await self.v6.rotas()
            await asyncio.sleep(2)

    def pedido(self, acao, vm=None, valor=None):
        if self.mesh and acao in ("interromper", "pausa"):
            redes.exigir(vm not in self.mesh.timers, "troca em curso", "conflito")
        if acao in ("iniciar", "pausa", "cancelar"):
            redes.exigir(vm in self.vms, "VM sem vínculo")
        if acao == "iniciar":
            redes.exigir(valor["rede"] == self.rede, "cadastro mudou com o VR ativo", "conflito")
            if vm not in self.clientes:
                self.encaminhar(vm, valor["ssh"])
                self.pendentes[vm] = time.monotonic() + 60
        elif acao == "cancelar":
            if vm not in self.clientes:
                self.liberar(vm)
        elif acao == "internet":
            self._internet(valor)
        elif acao == "familia":
            redes.campos(valor, "nome ativa")
            self.familia(**valor)
        elif acao == "servico":
            redes.campos(valor, "nome estado")
            k, estado = valor["nome"], valor["estado"]
            redes.exigir(k in ("upnp", "natpmp", "ssdp") and
                         (estado in portas.MODOS if k == "ssdp" else type(estado) is bool), "serviço inválido")
            self.portas.cfg[k] = estado
            self.portas.limpar()
            self.igd.http.clear()
            self.igd.anuncio = 0
            self.registro.anotar("servico", k, estado)
        elif acao in ("mover", "ponto"):
            redes.exigir(self.mesh is not None, "use o cenário easymesh")
            if acao == "mover":
                redes.campos(valor, "ponto duracao")
                self.mesh.mover(vm, **valor)
            else:
                redes.campos(valor, "ponto ativo")
                self.mesh.configurar(**valor)
        elif acao == "interromper":
            redes.exigir(vm is None or vm in self.vms, "VM sem vínculo", "vinculo_diferente")
            redes.exigir(self.estado.estado == "ativa", "rede inativa", "rede_inativa")
            redes.campos(valor, "duracao em")
            self.interromper(vm, valor["duracao"], valor["em"])
        elif acao == "restaurar":
            self.restaurar()
        elif acao == "eventos":
            redes.exigir(type(valor) is int and valor >= 0, "use um número de evento")
        elif acao == "bloqueio":
            redes.exigir(isinstance(valor, dict), "bloqueio inválido")
            tipo = valor.get("tipo")
            if tipo == "limpar":
                redes.campos(valor, "tipo")
                self.bloqueios.limpar()
            else:
                redes.campos(valor, "tipo ativo dominio")
                redes.exigir(tipo in bloqueios.TIPOS + ("https",) and type(valor["ativo"]) is bool,
                             "bloqueio inválido")
                redes.exigir((tipo == "https") == (valor["dominio"] is not None)
                             and (tipo != "https" or bloqueios.dominio_valido(valor["dominio"])),
                             "domínio inválido")
                self.bloqueios.configurar(tipo, valor["ativo"], valor["dominio"])
            # A medição anterior deixa de valer, como numa troca da política de saída.
            self.estado.observada = None
            self.registro.anotar("bloqueio", None, self.bloqueios.resumo())
        elif acao == "enlace":
            redes.exigir(vm is None or vm in self.vms, "VM sem vínculo", "vinculo_diferente")
            redes.campos(valor, "direcao ajustes")
            self.enlaces.configurar(vm, valor["direcao"], valor["ajustes"])
            self.registro.anotar("enlace", f"{self.nome(vm)} {valor['direcao']}",
                                 self.enlaces.resumo(vm).get(valor["direcao"], {}))
        elif acao == "pausa":
            redes.exigir(type(valor) is bool, "pausa exige um booleano")
            self._pausa(vm, valor)
        elif acao == "encerrar":
            redes.exigir(not self.clientes, "há consoles ligados", "rede_em_uso")
            self.fim.set()
        else:
            redes.exigir(acao == "estado", "operação desconhecida")
        extra = {}
        if acao == "eventos":
            extra = dict(eventos=self.registro.lista(valor),
                         metricas=self.registro.metricas({k: v["nome"] for k, v in self.vms.items()},
                                                         {(self.nome(vm), d): c for (vm, d), c
                                                          in self.enlaces.contagens.items()}))
        return dict(ok=True, **self.estado.resumo(), pid=os.getpid(), qemu=self.qemu.pid, **extra,
                    familias=self.v6.resumo() if self.v6 else None,
                    transito=self.transito.resumo() if self.transito else None,
                    servicos=self.portas.cfg, mapeamentos=self.portas.resumo(),
                    pontos=self.mesh.pontos if self.mesh else {},
                    interrupcoes=self.resumo_interrupcoes(),
                    enlace_wan=self.enlaces.resumo(None), bloqueios=self.bloqueios.resumo(),
                    enlaces={k: self.enlaces.resumo(k) for k in self.vms},
                    rotas_disponiveis=self.filtro.locais is not None,
                    socket=str(self.socket_vm(vm)) if acao == "iniciar" else None,
                    clientes=[dict(id=k, ssh_porta=self.vms[k]["ssh_porta"] if k in self.ssh else None,
                                    mac=self.vms[k]["mac"], suspensa=self.suspensa(k),
                                    ipv6=self.v6.enderecos(k) if self.v6 else [],
                                    ponto=self.mesh.ponto(k) if self.mesh else None,
                                    troca=self.mesh.trocas.get(k) if self.mesh else None,
                                    ipv4=self.vms[k]["ipv4"] if k in self.concessoes else None)
                              for k in self.clientes])

    async def controle(self, leitor, escritor):
        try:
            try:
                pedido = json.loads(await asyncio.wait_for(leitor.readline(), 3))
                resposta = self.pedido(**pedido)
            except redes.ErroRede as erro:
                resposta = erro.resposta()
            except (ValueError, TypeError, asyncio.TimeoutError):
                resposta = redes.ErroRede("pedido_invalido", "pedido inválido").resposta()
            escritor.write(linha(resposta))
            await escritor.drain()
        finally:
            escritor.close()

    async def cliente(self, chave, leitor, escritor):
        if chave in self.clientes or chave not in self.pendentes:
            escritor.close()
            return
        self.pendentes.pop(chave)
        self.clientes[chave] = escritor
        self.registro.anotar("conexao", self.nome(chave), True, "console")
        v = self.vms[chave]
        mac, reservado = bytes.fromhex(v["mac"].replace(":", "")), ip.endereco(v["ipv4"])
        try:
            while True:
                q = await quadro(leitor)
                if q[6:12] != mac:
                    continue
                if self.v6 and q[12:14] == ip6.IP6:
                    self.v6.receber(q, chave, escritor)
                    continue
                if q[12:14] == ip.ARP:
                    if len(q) < 42 or q[22:28] != mac or q[28:32] not in (reservado, ip.ZERO):
                        continue
                elif q[12:14] == ip.IP:
                    if q[14:15] == b'\x45' and q[23:24] == b'\x11' and q[34:38] == b'\x00D\x00C':
                        resposta = ip.resposta_dhcp(q, mac, reservado, self.filtro.gateway, self.dns_dhcp)
                        if resposta:
                            enviar(escritor, resposta)
                            if ip.opcoes(resposta[282:]).get(53) == b"\x05" and chave not in self.concessoes:
                                self.concessoes.add(chave)
                                self.registro.anotar("dhcp", self.nome(chave), v["ipv4"], "console")
                        continue
                    if q[26:30] != reservado:
                        continue
                else:
                    continue
                ativa = not self.suspensa(chave)
                if self.v6 and ativa and q[12:14] == ip.IP and self.v6.dns4(q, escritor):
                    continue
                if self.v6 and not self.v6.ipv4:
                    # Manter apenas ARP do gateway, DHCP e respostas ao SSH do host.
                    if self.filtro.permite(q, False):
                        enviar(self.wan, q)
                    elif q[12:14] == ip.IP:
                        resposta = ip.resposta_dns_offline(q, self.filtro.dns)
                        if resposta:
                            enviar(escritor, resposta)
                        else:
                            self.registro.descartar("familia")
                    continue
                if ativa and q[12:14] == ip.IP and q[30:34] in (self.filtro.gateway, igd.GRUPO):
                    for resposta in self.igd.responder(chave, q):
                        enviar(escritor, resposta)
                if q[12:14] == ip.ARP or q[30:34] == self.filtro.gateway:
                    # O filtro só deixa passar ARP e o SSH iniciado pelo host no gateway.
                    if self.filtro.permite(q, False) or (
                            ativa and self.estado.permitida and self.portas.permite(chave, q, False)):
                        enviar(self.wan, q)
                    if ativa and not self.isolamento and q[12:14] == ip.ARP:
                        self.distribuir(q, chave)
                    continue
                if not ativa:
                    if self.mesh:
                        self.mesh.perder(chave)
                    self.registro.descartar("pausa")
                    continue
                if not self.estado.permitida or self.bloqueios.dns:
                    # Sem internet o DNS da LAN responde na hora em vez de sumir (ver rede_ipv4).
                    # Com o DNS bloqueado, só o reverso privado, para o SSH não cair.
                    resposta = ip.resposta_dns_offline(q, self.filtro.dns,
                                                       apenas_reverso=self.estado.permitida)
                    if resposta:
                        enviar(escritor, resposta)
                        continue
                if self.mesh:
                    self.mesh.observar(chave, q)
                self.registro.contar(chave, "enviados", q)
                self.enlaces.passar(chave, "envio", q, self.comutar, chave, escritor, self.geracao_wan)
        except (asyncio.IncompleteReadError, ConnectionError, ValueError):
            pass
        finally:
            self.registro.anotar("conexao", self.nome(chave), False, "console")
            self.enlaces.esvaziar(chave)
            self.clientes.pop(chave)
            self.liberar(chave)
            self.concessoes.discard(chave)
            self.pausas.discard(chave)
            if self.mesh:
                self.mesh.limpar(chave)
            escritor.close()

    def comutar(self, q, chave, escritor, geracao):
        if self.clientes.get(chave) is not escritor or self.suspensa(chave):
            return
        if self.transito and q[30:33] in transito.REDES:
            if transito.valido(q) and self.bloqueios.saida(q, self.filtro.dns)[0]:
                self.enlaces.passar(None, "envio", q, self.transito.enviar, chave, escritor)
            else:
                self.registro.descartar("bloqueio")
            return
        if geracao == self.geracao_wan and self.filtro.permite(q, self.estado.permitida):
            passa, resposta = self.bloqueios.saida(q, self.filtro.dns)
            if passa:
                self.enlaces.passar(None, "envio", q, self.sair, chave, escritor, geracao)
            else:
                self.registro.descartar("bloqueio")
                if resposta:
                    enviar(escritor, resposta)
        elif not self.estado.permitida and self.filtro.permite(q, True):
            self.registro.descartar("corte")  # iria para a internet se ela estivesse ligada
        if not self.isolamento:
            self.distribuir(q, chave)

    def sair(self, q, chave, escritor, geracao):
        # Rotas e política podem mudar enquanto o quadro aguarda transmissão.
        if (geracao == self.geracao_wan and self.clientes.get(chave) is escritor
                and not self.suspensa(chave) and self.filtro.permite(q, self.estado.permitida)
                and self.bloqueios.saida(q, self.filtro.dns)[0]):
            self.registro.contar("wan", "enviados", q)
            enviar(self.wan, q)

    def receber(self, q, chave, destino, geracao):
        if geracao == self.geracao_wan and self.clientes.get(chave) is destino and not self.suspensa(chave):
            self.enlaces.passar(chave, "recepcao", q, self.entregar, chave, destino, geracao)

    def entregar(self, q, chave, destino, geracao):
        if self.clientes.get(chave) is not destino or self.suspensa(chave):
            return
        if geracao is None or (geracao == self.geracao_wan and self.filtro.permite(q, self.estado.permitida, True)
                               and self.bloqueios.retorno(q, self.filtro.dns)):
            self.registro.contar(chave, "recebidos", q)
            enviar(destino, q)

    def distribuir(self, q, origem=None):
        for chave, destino in self.clientes.items():
            mac = bytes.fromhex(self.vms[chave]["mac"].replace(":", ""))
            if chave == origem or (q[:6] != mac and not q[0] & 1):
                continue
            if origem is None:
                if self.v6 and not self.v6.ipv4:
                    if self.filtro.permite(q, False, True):
                        enviar(destino, q)
                    continue
                if (q[12:14] == ip.IP and q[26:30] == self.filtro.gateway and self.estado.permitida
                        and not self.suspensa(chave) and self.portas.permite(chave, q, True)):
                    enviar(destino, q)
                    continue
                if not self.filtro.permite(q, self.estado.permitida and not self.suspensa(chave), True):
                    if self.mesh and chave in self.mesh.timers and self.filtro.permite(q, self.estado.permitida, True):
                        self.mesh.perder(chave)
                    continue
                if q[12:14] == ip.ARP or q[26:30] == self.filtro.gateway:
                    enviar(destino, q)
                elif self.bloqueios.retorno(q, self.filtro.dns):
                    self.enlaces.passar(None, "recepcao", q, self.receber, chave, destino, self.geracao_wan)
                else:
                    self.registro.descartar("bloqueio")
            elif not self.suspensa(chave):
                if q[12:14] == ip.ARP:
                    enviar(destino, q)
                else:
                    self.enlaces.passar(chave, "recepcao", q, self.entregar, chave, destino, None)
            elif q[12:14] != ip.ARP:
                if self.mesh:
                    self.mesh.perder(chave)
                self.registro.descartar("pausa")  # o cabo do destino está desligado

    async def receber_wan(self, leitor):
        while True:
            q = await quadro(leitor)
            if self.v6 and q[12:14] == ip6.IP6:
                self.v6.retorno(q)
                continue
            if q[12:14] == ip.IP and q[26:30] != self.filtro.gateway:
                self.registro.contar("wan", "recebidos", q)
            self.distribuir(q)

    async def abrir_qemu(self, tentar_ipv6=True):
        caminho = self.pasta / "wan"
        ipv6 = f"ipv4=on,ipv6=on,ipv6-net={self.v6.rede}" if self.v6 and tentar_ipv6 else "ipv6=off"
        net = f"user,id=nat,{ipv6},net={self.rede['subrede']}"
        # O SLIRP reserva uma janela de 16 endereços, mesmo com um pool menor.
        inicio = self.rede["dhcp"]["inicio"]
        prefixo, ultimo = inicio.rsplit(".", 1)
        net += f",dhcpstart={prefixo}.{min(239, int(ultimo))}"
        pid = os.getpid()
        self.qemu = await asyncio.create_subprocess_exec(
            "qemu-system-aarch64", "-M", "none", "-nodefaults", "-display", "none",
            "-qmp", "unix:qmp,server=on,wait=off",
            "-netdev", net, "-netdev", "hubport,id=h0,hubid=0,netdev=nat",
            "-netdev", "stream,id=lan,server=on,addr.type=unix,addr.path=wan",
            "-netdev", "hubport,id=h1,hubid=0,netdev=lan", cwd=self.pasta,
            stdin=subprocess.DEVNULL, preexec_fn=lambda: acompanhar_pai(pid))
        for _ in range(100):
            if self.qemu.returncode is not None:
                if self.v6 and tentar_ipv6:
                    # A LAN local e o SSH funcionam mesmo se o SLIRP não aceita IPv6.
                    for nome in ("qmp", "wan"):
                        arquivo = self.pasta / nome
                        if arquivo.is_socket():
                            arquivo.unlink()
                    return await self.abrir_qemu(False)
                raise RuntimeError("QEMU não iniciou")
            try:
                leitor, self.wan = await asyncio.open_unix_connection(caminho)
                if self.v6:
                    self.v6.backend = tentar_ipv6
                return leitor
            except (FileNotFoundError, ConnectionRefusedError):
                await asyncio.sleep(.04)
        raise RuntimeError("QEMU não abriu o canal de rede")

    async def servir(self, vm, ssh):
        self.estado.transitar("iniciando")
        loop = asyncio.get_running_loop()
        for sinal in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sinal, self.fim.set)
        arquivos = [self.pasta / "wan", self.pasta / "qmp"]
        tarefas = []
        try:
            if self.transito:
                self.transito.abrir()
            if self.rede["cenario"] in ip6.CENARIOS:
                self.v6 = ip6.Rede6(self, enviar)
            leitor = await self.abrir_qemu()
            self.estado.transitar("ativa")
            self.pedido("iniciar", vm, {"rede": self.rede, "ssh": ssh})
            for chave in self.vms:
                caminho = self.socket_vm(chave)
                arquivos.append(caminho)
                self.servidores.append(await asyncio.start_unix_server(
                    lambda r, w, k=chave: self.cliente(k, r, w), caminho))
            arquivos.append(self.pasta / "ctl")
            self.servidores.append(await asyncio.start_unix_server(self.controle, arquivos[-1]))
            tarefas = [asyncio.create_task(c) for c in (self.receber_wan(leitor), self.rotas(), self.qemu.wait())]
            while not self.fim.is_set():
                for tarefa in tarefas:
                    if tarefa.done():
                        tarefa.result()
                        raise RuntimeError("serviço do roteador encerrou inesperadamente")
                agora = time.monotonic()
                self.portas.limpar()
                if self.transito:
                    self.transito.limpar()
                self.igd.limpar()
                if self.v6:
                    self.v6.anunciar(agora)
                if (not self.v6 or self.v6.ipv4) and agora >= self.igd.anuncio:
                    self.igd.anuncio = agora + 60
                    for anuncio in self.igd.anuncios():
                        for k, cliente in self.clientes.items():
                            if not self.suspensa(k):
                                enviar(cliente, anuncio)
                for k, t in list(self.pendentes.items()):
                    if t <= agora:
                        self.liberar(k)
                if not self.clientes and not self.pendentes:
                    break
                await asyncio.sleep(.1)
        finally:
            for item in self.interrupcoes.values():
                if item["handle"]:
                    item["handle"].cancel()
            self.enlaces.encerrar()
            if self.transito:
                self.transito.fechar()
            for servidor in self.servidores:
                servidor.close()
            for tarefa in tarefas:
                tarefa.cancel()
            if self.wan:
                self.wan.close()
            for escritor in self.clientes.values():
                escritor.close()
            if self.qemu and self.qemu.returncode is None:
                try:
                    self.qemu.terminate()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(self.qemu.wait(), 3)
                except asyncio.TimeoutError:
                    self.qemu.kill()
                    await self.qemu.wait()
            for caminho in arquivos:
                if caminho.is_socket():
                    caminho.unlink(missing_ok=True)


if __name__ == "__main__":
    entrada = json.load(sys.stdin)
    redes.validar({"versao": 1, "redes": [entrada["rede"]]})
    pasta = Path(sys.argv[1])
    redes.exigir(pasta == pasta_vr(pasta.parent.parent, entrada["rede"]["id"]), "pasta inválida")
    with (pasta / "ativo").open("a") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Apenas o detentor da trava pode limpar sockets de uma execução interrompida.
        for caminho in pasta.iterdir():
            if caminho.is_socket() and (caminho.name in ("ctl", "wan", "qmp") or
                                        (caminho.name.startswith("v") and len(caminho.name) == 13)):
                caminho.unlink()
        asyncio.run(Roteador(pasta, entrada["rede"]).servir(entrada["vm"], entrada["ssh"]))
