"""Dois pontos na mesma LAN. O VR mantém o relógio da troca e da sonda."""
import asyncio
import time

if __package__:
    from . import redes
else:
    import redes


class Mesh:
    def __init__(self, vr):
        self.vr = vr
        self.pontos = {"ap1": True, "ap2": True}
        self.associacao = {}
        self.trocas = {}
        self.timers = {}
        self.inicio = {}
        self.fim = {}
        self.sondas = {}

    def ponto(self, vm):
        return self.associacao.get(vm, "ap1")

    def suspensa(self, vm):
        return vm in self.timers or not self.pontos[self.ponto(vm)]

    def limpar(self, vm):
        if vm in self.timers:
            self.timers.pop(vm).cancel()
            self.vr.registro.anotar("troca_cancelada", self.vr.nome(vm), self.trocas[vm].copy())
        for tabela in (self.associacao, self.trocas, self.inicio, self.fim, self.sondas):
            tabela.pop(vm, None)

    def configurar(self, ponto, ativo):
        redes.exigir(ponto in ("ap1", "ap2") and type(ativo) is bool, "ponto ou estado inválido")
        if not ativo:
            redes.exigir(all(self.ponto(k) != ponto for k in self.timers),
                         "troca em curso para esse ponto", "conflito")
            for vm in self.vr.clientes:
                if self.ponto(vm) == ponto:
                    self.vr.enlaces.esvaziar(vm)
        self.pontos[ponto] = ativo
        self.vr.registro.anotar("ponto", ponto, ativo)

    def mover(self, vm, ponto, duracao):
        redes.exigir(vm in self.vr.clientes, "VM desconectada", "vm_desligada")
        redes.exigir(ponto in ("ap1", "ap2") and self.pontos[ponto], "ponto indisponível")
        redes.exigir(type(duracao) in (float, int) and 0 <= duracao <= 86400, "use de 0 a 86400 s")
        redes.exigir(vm not in self.timers and ponto != self.ponto(vm),
                     "troca em curso ou mesmo ponto", "conflito")
        redes.exigir(vm not in self.vr.pausas and
                     all(i["alvo_id"] != vm for i in self.vr.interrupcoes.values()),
                     "console em pausa ou com interrupção programada", "conflito")
        self.limpar_medicao(vm)
        self.trocas[vm] = dict(origem=self.ponto(vm), destino=ponto, duracao=duracao,
                               interrupcao_ms=None, recuperacao_aplicacao_ms=None, perdidos=0)
        self.associacao[vm] = ponto
        self.inicio[vm] = time.monotonic()
        self.vr.registro.anotar("troca", self.vr.nome(vm), self.trocas[vm].copy())
        if duracao:
            self.vr.enlaces.esvaziar(vm)
            self.timers[vm] = asyncio.get_running_loop().call_later(duracao, self.terminar, vm)
        else:
            self.terminar(vm)

    def limpar_medicao(self, vm):
        self.sondas.pop(vm, None)
        self.fim.pop(vm, None)

    def terminar(self, vm):
        self.timers.pop(vm, None)
        self.fim[vm] = time.monotonic()
        t = self.trocas[vm]
        inicio = self.inicio.pop(vm)
        t["interrupcao_ms"] = round((self.fim[vm] - inicio) * 1000, 3) if t["duracao"] else 0
        self.vr.registro.anotar("reassociacao", self.vr.nome(vm), t.copy(), "mesh")

    def perder(self, vm):
        if vm in self.timers:
            self.trocas[vm]["perdidos"] += 1

    def observar(self, vm, q):
        # A aplicação confirma uma sequência enviada depois da reassociação.
        # Nenhum tráfego genérico, inclusive SSH, prova que a sessão voltou.
        if (vm not in self.fim or len(q) < 51 or q[14] != 69 or q[23] != 17 or q[36:38] != b'\x7e\x35'
                or q[38:40] != b'\x00\x11' or q[42:46] != b'PB09'):
            return
        chave = q[30:36] + q[47:51]
        if q[46:47] == b'?':
            self.sondas[vm] = chave
        elif q[46:47] == b'!' and self.sondas.get(vm) == chave:
            ms = round((time.monotonic() - self.fim[vm]) * 1000, 3)
            self.trocas[vm]["recuperacao_aplicacao_ms"] = ms
            self.limpar_medicao(vm)
            self.vr.registro.anotar("recuperacao", self.vr.nome(vm), self.trocas[vm].copy(), "sonda")
