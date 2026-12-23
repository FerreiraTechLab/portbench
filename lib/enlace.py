"""Condições temporárias por sentido do enlace, no relógio monotônico do VR."""
import asyncio
import random

if __package__:
    from . import redes
else:
    import redes

LIMITES = {"latencia_ms": 60000, "jitter_ms": 60000, "perda_pct": 100, "banda_kbps": 10000000}
DIRECOES = ("envio", "recepcao")


class Fila:
    def __init__(self, config, contagem=None):
        self.config = config
        # Descartes ficam fora da fila para sobreviver a uma troca de configuração (T08.3).
        self.contagem = contagem if contagem is not None else dict(perda=0, fila=0)
        self.livre = self.ultimo = 0
        self.pendentes = set()
        self.bytes = 0

    def cancelar(self):
        for evento in self.pendentes:
            evento.cancel()
        self.pendentes.clear()
        self.bytes = 0
        self.livre = self.ultimo = 0

    def passar(self, quadro, entregar, *args):
        cfg = self.config
        if cfg["perda_pct"] and random.random() * 100 < cfg["perda_pct"]:
            self.contagem["perda"] += 1
            return
        if not (cfg["banda_kbps"] or cfg["latencia_ms"] or cfg["jitter_ms"]):
            entregar(quadro, *args)
            return
        # Descarte na cauda. Uma rajada não deve consumir a memória do host.
        if len(self.pendentes) >= 1024 or self.bytes + len(quadro) > 2 * 1024 * 1024:
            self.contagem["fila"] += 1
            return
        loop = asyncio.get_running_loop()
        agora = loop.time()
        banda = cfg["banda_kbps"]
        duracao = len(quadro) * 8 / (1000 * banda) if banda else 0
        # A transmissão do próximo quadro pode começar durante a propagação do anterior.
        livre = max(self.livre, agora) + duracao
        variacao = random.uniform(-cfg["jitter_ms"], cfg["jitter_ms"])
        prazo = max(self.ultimo, livre + max(0, cfg["latencia_ms"] + variacao) / 1000)

        def concluir():
            self.pendentes.remove(evento)
            self.bytes -= len(quadro)
            entregar(quadro, *args)

        # call_at não garante ordem para tempos iguais.
        self.ultimo = max(prazo, self.ultimo + 0.0000001)
        self.livre = livre
        evento = loop.call_at(self.ultimo, concluir)
        self.pendentes.add(evento)
        self.bytes += len(quadro)


class Enlaces:
    def __init__(self):
        self.filas = {}
        self.contagens = {}  # (vm, direção) -> descartes por perda e por fila cheia

    def configurar(self, vm, direcao, ajustes):
        redes.exigir(direcao in DIRECOES and isinstance(ajustes, dict), "direção ou parâmetros inválidos")
        chave = (vm, direcao)
        anterior = self.filas.get(chave)
        # Um dicionário vazio limpa a direção. Edições parciais mantêm os demais campos.
        cfg = anterior.config.copy() if anterior and ajustes else dict.fromkeys(LIMITES, 0)
        for campo, valor in ajustes.items():
            redes.exigir(campo in LIMITES and type(valor) in (int, float)
                         and (campo == "perda_pct" or type(valor) is int)
                         and 0 <= valor <= LIMITES[campo], f"valor inválido para {campo}")
            cfg[campo] = valor
        if anterior and anterior.config == cfg:
            return
        if anterior:
            anterior.cancelar()
            del self.filas[chave]
        if any(cfg.values()):
            self.filas[chave] = Fila(cfg, self.contagens.setdefault(chave, dict(perda=0, fila=0)))

    def resumo(self, vm):
        return {d: self.filas[vm, d].config.copy() for d in DIRECOES if (vm, d) in self.filas}

    def passar(self, vm, direcao, quadro, entregar, *args):
        fila = self.filas.get((vm, direcao))
        if fila:
            fila.passar(quadro, entregar, *args)
        else:
            entregar(quadro, *args)

    def esvaziar(self, vm):
        for direcao in DIRECOES:
            fila = self.filas.get((vm, direcao))
            if fila:
                fila.cancelar()

    def encerrar(self):
        for fila in self.filas.values():
            fila.cancelar()
        self.filas.clear()
