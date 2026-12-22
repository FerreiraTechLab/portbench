"""Contratos do E02, sem QEMU, root, rede ou bibliotecas reais."""
from concurrent.futures import ProcessPoolExecutor
import importlib.util
import json
import multiprocessing
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("redes", Path(__file__).resolve().parents[1] / "lib/redes.py")
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)


def criar_em_paralelo(pasta, i):
    R.Cadastro(pasta).criar(f"casa-{i}")


class Cadastro(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=tmp.name))
        self.c = R.Cadastro(self.base / "config")
        self.inv = {"libs": [], "vms": []}
        self.pc = self.vm("pc", 2222)

    def vm(self, fonte, porta):
        lib = self.base / fonte
        (lib / "muos").mkdir(parents=True)
        (lib / "muos/vm.conf").write_text("PROFILE=muos\n")
        self.inv["libs"].append(dict(path=str(lib), source=fonte))
        vm = dict(name="muos", id=f"muos@{fonte}", lib=str(lib),
                  ssh_port=str(porta), running=False, disk=True)
        self.inv["vms"].append(vm)
        return vm

    def ligar_rede(self, nome="casa", ref="muos"):
        return self.c.vincular(nome, ref, lambda: self.inv)

    def test_legado(self):
        self.assertEqual(self.c.situacao(self.inv), [])
        self.assertEqual(self.c.plano(self.inv, "muos"), {"modo": "nat-individual"})
        self.assertFalse(self.c.pasta.exists())
        self.assertFalse(R.marcador(self.pc).exists())
        self.c.criar("casa")
        self.assertEqual(self.ligar_rede(), self.ligar_rede())
        self.assertEqual(R.Cadastro(self.c.pasta).ler(), self.c.ler())
        self.assertEqual(self.c.arquivo.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.base / "pc/muos/vm.conf").read_text(), "PROFILE=muos\n")
        self.ligar_rede(None)
        self.assertEqual(self.c.situacao(self.inv), [])
        self.c.remover("casa")

    def test_homonimas(self):
        outra = self.vm("cartucho", 2223)
        self.c.criar("casa")
        with self.assertRaises(R.ErroRede) as e:
            self.ligar_rede()
        self.assertEqual(e.exception.resposta()["codigo_erro"], "vm_ambigua")
        a = self.ligar_rede(ref="muos@pc")
        b = self.ligar_rede(ref="muos@cartucho")
        self.assertNotEqual(a["id"], b["id"])
        self.assertNotEqual(a["ipv4"], b["ipv4"])
        self.assertEqual(b, self.ligar_rede(ref="muos@" + outra["lib"]))
        self.inv["vms"].remove(outra)
        self.assertEqual([v["disponivel"] for v in self.c.situacao(self.inv)], [True, False])
        self.inv["vms"].append(outra)
        self.assertTrue(all(v["disponivel"] for v in self.c.situacao(self.inv)))

    def test_mover_e_recriar(self):
        self.c.criar("casa")
        antigo = self.ligar_rede()
        novo = self.base / "nova pasta"
        (self.base / "pc").rename(novo)
        self.pc["lib"] = str(novo)
        self.assertEqual(self.c.situacao(self.inv)[0]["biblioteca_atual"], str(novo))
        self.assertEqual(self.ligar_rede()["mac"], antigo["mac"])
        R.marcador(self.pc).unlink()
        self.assertFalse(self.c.situacao(self.inv)[0]["disponivel"])
        self.c.confirmar_exclusao(antigo["id"])
        self.assertEqual(self.c.situacao(self.inv), [])
        self.assertNotEqual(antigo["id"], self.ligar_rede()["id"])

    def test_plano_e_porta_alterada(self):
        self.c.criar("casa")
        vinculo = self.ligar_rede()
        plano = self.c.plano(self.inv, "muos")
        self.assertEqual(plano["gateway"], "192.168.50.2")
        self.assertEqual(plano["dns"], "192.168.50.3")
        self.assertEqual(plano["ipv4"], vinculo["ipv4"])
        self.pc["ssh_port"] = "2224"
        with self.assertRaisesRegex(R.ErroRede, "porta SSH mudou"):
            self.c.plano(self.inv, "muos")
        self.ligar_rede()
        self.assertEqual(self.c.plano(self.inv, "muos")["ssh_porta"], 2224)

    def test_faixa_esgotada(self):
        self.c.criar("casa")
        with self.c.alterar() as dados:
            faixa = dados["redes"][0]["dhcp"]
            faixa["fim"] = faixa["inicio"]
        self.ligar_rede()
        self.vm("cartucho", 2223)
        with self.assertRaisesRegex(R.ErroRede, "esgotada"):
            self.ligar_rede(ref="muos@cartucho")

    def test_conflitos(self):
        self.c.criar("casa")
        self.ligar_rede()
        outra = self.vm("cartucho", 2222)
        with self.assertRaisesRegex(R.ErroRede, "porta SSH"):
            self.ligar_rede(ref="muos@cartucho")
        self.assertFalse(R.marcador(outra).exists())
        R.marcador(outra).write_text(R.identidade(self.pc))
        with self.assertRaisesRegex(R.ErroRede, "duplicada"):
            self.c.situacao(self.inv)

    def test_troca(self):
        self.c.criar("casa")
        self.c.criar("local", "lan-offline")
        antigo = self.ligar_rede()
        with self.assertRaises(R.ErroRede):
            self.c.remover("casa")
        self.pc["running"] = True
        for nome in ("local", None):
            with self.assertRaisesRegex(R.ErroRede, "desligue"):
                self.ligar_rede(nome)
        self.pc["running"] = False
        novo = self.ligar_rede("local")
        self.assertNotEqual(novo["ipv4"], antigo["ipv4"])
        self.assertEqual(novo["mac"], antigo["mac"])
        self.assertEqual(len(self.c.situacao(self.inv)), 1)
        self.c.remover("casa")

    def test_validacao_e_rollback(self):
        self.c.criar("casa")
        self.ligar_rede()
        self.vm("cartucho", 2223)
        self.ligar_rede(ref="muos@cartucho")
        original = self.c.arquivo.read_bytes()
        for campo, valor in (("nome", "../x"), ("subrede", "8.8.8.0/24"),
                             ("cenario", "teste"), ("vinculos", None)):
            with self.assertRaises(R.ErroRede), self.c.alterar() as dados:
                dados["redes"][0][campo] = valor
        for campo in ("id", "mac", "ipv4", "ssh_porta"):
            with self.assertRaises(R.ErroRede), self.c.alterar() as dados:
                a, b = dados["redes"][0]["vinculos"]
                b[campo] = a[campo]
        with self.assertRaises(R.ErroRede):
            self.c.criar("outra", subrede="192.168.50.0/24")
        with patch.object(R.os, "replace", side_effect=OSError("sem espaço")):
            with self.assertRaises(R.ErroRede):
                self.c.criar("outra")
        self.assertEqual(original, self.c.arquivo.read_bytes())

    def test_arquivo_invalido(self):
        self.c.pasta.mkdir()
        for texto in ("{", json.dumps(dict(versao=2, redes=[])), "null"):
            self.c.arquivo.write_text(texto)
            with self.assertRaises(R.ErroRede):
                self.c.criar("nova")
            self.assertEqual(self.c.arquivo.read_text(), texto)

    def test_concorrencia(self):
        with ProcessPoolExecutor(4, mp_context=multiprocessing.get_context("spawn")) as pool:
            list(pool.map(criar_em_paralelo, [self.c.pasta]*10, range(10)))
        self.assertEqual(len(self.c.ler()["redes"]), 10)


class Estados(unittest.TestCase):
    def test_internet(self):
        for cenario, padrao in (("domestica", True), ("lan-offline", False)):
            vr = R.Execucao(cenario)
            self.assertIsNone(vr.resumo()["internet_observada"])
            self.assertIs(vr.permitida, padrao)
            with self.assertRaises(R.ErroRede):
                vr.transitar("ativa")
            vr.transitar("iniciando")
            vr.transitar("ativa")
            vr.observar(False)
            self.assertIs(vr.observada, False)
            vr.internet(not padrao)
            self.assertIsNone(vr.observada)
            vr.transitar("falha", "QEMU saiu")
            self.assertEqual(vr.resumo()["falha"], "QEMU saiu")
            vr.transitar("encerrando")
            vr.transitar("parada")
            self.assertIs(vr.permitida, padrao)


if __name__ == "__main__":
    unittest.main()
