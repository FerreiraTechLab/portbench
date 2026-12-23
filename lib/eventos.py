"""Linha do tempo e contadores do VR (T08.3). Só memória: somem quando o VR para."""
from collections import deque
from datetime import datetime
import time

MAX_EVENTOS = 500


def contador():
    return dict(quadros=0, bytes=0)


class Registro:
    def __init__(self):
        self.inicio = time.monotonic()
        self.eventos = deque(maxlen=MAX_EVENTOS)
        self.numero = 0
        self.trafego = {}  # alvo ("wan" ou ID da VM) -> sentido -> contador
        self.descartes = {}  # motivo -> quantidade

    def anotar(self, tipo, alvo=None, valor=None, origem="manual"):
        """origem: manual (CLI, agente, GUI), agendada (início de uma interrupção) ou restauracao."""
        self.numero += 1
        self.eventos.append(dict(n=self.numero, hora=datetime.now().astimezone().isoformat(timespec="milliseconds"),
                                 t=round(time.monotonic() - self.inicio, 3), tipo=tipo, alvo=alvo,
                                 valor=valor, origem=origem))

    def contar(self, alvo, sentido, q):
        c = self.trafego.setdefault(alvo, {}).setdefault(sentido, contador())
        c["quadros"] += 1
        c["bytes"] += len(q)

    def descartar(self, motivo, n=1):
        self.descartes[motivo] = self.descartes.get(motivo, 0) + n

    def lista(self, desde=0):
        return [e for e in self.eventos if e["n"] > desde]

    def metricas(self, nomes, enlaces):
        trafego = {}
        for alvo, sentidos in self.trafego.items():
            nome = "wan" if alvo == "wan" else nomes.get(alvo, alvo)
            trafego[nome] = {s: dict(c) for s, c in sentidos.items()}
        descartes = dict(self.descartes)
        for (vm, direcao), c in enlaces.items():
            for motivo, n in c.items():
                if n:
                    chave = f"enlace_{motivo}"
                    descartes[chave] = descartes.get(chave, 0) + n
        return dict(desde_s=round(time.monotonic() - self.inicio, 3), trafego=trafego, descartes=descartes)
