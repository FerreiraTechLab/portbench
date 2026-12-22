"""Contrato da CLI e do agente com inventários descartáveis e sem firmware."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import rede_cli as cli


class Contrato(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.lib = self.base / "biblioteca"
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=tmp.name, XDG_RUNTIME_DIR=tmp.name,
                                     PORTBENCH_DATA=str(self.lib), XDG_CACHE_HOME=tmp.name))
        self.pasta = self.lib / "muos"
        self.pasta.mkdir(parents=True)
        (self.pasta / "vm.conf").write_text("PROFILE=muos\nSSH_HOST_PORT=2222\n")
        (self.pasta / "disco.qcow2").touch()

    def chamar(self, *args, codigo=0, agente=True, rede=True):
        cmd = [ROOT / "portbench"]
        if agente:
            cmd.append("agente")
        if rede:
            cmd.append("rede")
        cmd.extend(args)
        if not agente:
            cmd.append("--json")
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, codigo, (proc.stdout, proc.stderr))
        dados = json.loads(proc.stdout)
        self.assertIs(dados["ok"], codigo == 0)
        if codigo:
            self.assertTrue(dados["erro"])
        return dados

    def test_fluxo(self):
        self.assertEqual(self.chamar("listar")["redes"], [])
        self.assertEqual(self.chamar("cenarios"), self.chamar("cenarios", agente=False))
        criada = self.chamar("criar", "casa", "--subrede", "10.30.40.0/24", "--cenario", "lan-offline")
        self.assertEqual(self.chamar("criar", "casa", codigo=1)["codigo_erro"], "conflito")
        vinculo = self.chamar("conectar", "casa", "muos")
        self.assertEqual(vinculo, self.chamar("conectar", "casa", "muos", agente=False))
        estado = self.chamar("estado", "casa")
        self.assertEqual(estado, self.chamar("estado", "casa", agente=False))
        self.assertEqual(estado, dict(ok=True, **self.chamar("listar")["redes"][0]))
        self.assertEqual(estado["gateway"], "10.30.40.2")
        self.assertEqual(estado["id"], criada["id"])
        self.assertEqual(estado["clientes"], [])
        self.assertIsNone(estado["internet_observada"])
        self.assertFalse(estado["internet_permitida"])
        v = estado["vinculos"][0]
        self.assertIsNone(v["ipv4"])
        self.assertEqual(v["ipv4_reservado"], "10.30.40.15")
        self.assertFalse(v["ssh_ativo"])
        self.assertEqual(self.chamar("estado", "muos", rede=False)["rede"]["id"], criada["id"])
        self.chamar("remover", "casa", agente=False, codigo=1)
        self.chamar("criar", "outra")
        self.chamar("desconectar", "outra", "muos", codigo=1)
        self.assertEqual(self.chamar("desconectar", "casa", "muos"),
                         self.chamar("desconectar", "casa", "muos"))
        self.assertIsNone(self.chamar("estado", rede=False)["vms"][0]["rede"])
        self.chamar("remover", "casa", codigo=2)
        self.chamar("remover", "casa", agente=False)
        self.chamar("estado", "casa", codigo=1)

    def test_uso(self):
        for args in (("listar", "extra"), ("conectar", "casa"), ("internet", "casa", "sim"),
                     ("criar", "a", "--cenario"), ("criar", "casa", "--outra", "a")):
            self.assertEqual(self.chamar(*args, codigo=2)["codigo_erro"], "uso")
        self.chamar("criar", "casa")
        self.assertEqual(self.chamar("internet", "casa", "on", codigo=1)["codigo_erro"], "rede_inativa")

    def test_ambigua_ou_ligada(self):
        self.chamar("criar", "casa")
        a = dict(id="muos@pc", name="muos", running=True, lib=str(self.lib))
        b = dict(id="muos@cartucho", name="muos", running=False, lib="/externa")
        inv = dict(vms=[a,b], libs=[dict(path=str(self.lib), source="pc")])
        with patch.object(cli, "inventario", return_value=inv):
            for ref, erro in (("muos", "vm_ambigua"), ("muos@pc", "vm_ligada")):
                d, rc = cli.resposta(["conectar", "casa", ref], True)
                self.assertEqual((rc, d["codigo_erro"]), (1, erro))

    def test_prazo_e_dependencia(self):
        self.chamar("criar", "casa")
        with patch.object(cli.subprocess, "run", side_effect=subprocess.TimeoutExpired("json", 30)):
            d, rc = cli.resposta(["conectar", "casa", "muos"], True)
            self.assertEqual((rc, d["codigo_erro"]), (1, "tempo_esgotado"))
        self.chamar("conectar", "casa", "muos")
        r = cli.redes.Cadastro().ler()["redes"][0]
        with patch.object(cli.roteador.shutil, "which", return_value=None):
            with self.assertRaises(cli.redes.ErroRede) as e:
                cli.roteador.Gerente(r).comando("iniciar", r["vinculos"][0]["id"])
            self.assertEqual(e.exception.codigo, "dependencia_ausente")

    def test_rede_ativa_sem_vinculos(self):
        self.chamar("criar", "casa")
        with patch.object(cli.roteador.Gerente, "comando", return_value={"estado": "ativa"}):
            self.assertEqual(cli.resposta(["remover", "casa"])[0]["codigo_erro"], "rede_em_uso")
        self.assertEqual(len(self.chamar("listar")["redes"]), 1)

    def test_estado_ativo(self):
        self.chamar("criar", "casa")
        self.chamar("conectar", "casa", "muos")
        r = cli.redes.Cadastro().ler()["redes"][0]
        canal = dict(id=r["vinculos"][0]["id"], ipv4="192.168.50.15", ssh_porta=2222)
        with patch.object(cli.roteador.Gerente, "comando", return_value=dict(
                estado="ativa", clientes=[canal], internet_permitida=True, internet_observada=False, falha=None)):
            d, rc = cli.resposta(["estado", "casa"], True)
            self.assertEqual(rc, 0)
            self.assertTrue(d["clientes"][0]["ssh_ativo"])
            self.assertIn("127.0.0.1:2222", cli.texto(d))
            self.assertFalse(d["internet_observada"])


if __name__ == "__main__":
    unittest.main()
