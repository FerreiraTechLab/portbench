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

    def test_personalizar(self):
        self.chamar("criar", "casa", "--cenario", "visitantes")
        original = self.chamar("estado", "casa")
        self.assertTrue(original["isolamento"] and original["internet_permitida"])
        v = self.chamar("conectar", "casa", "muos")
        self.chamar("editar", "casa", "--dhcp", "192.168.50.90", "192.168.50.99",
                    "--dns", "1.1.1.1", "--reserva", "muos", "192.168.50.95", "--saida", "off", agente=False)
        alterada = self.chamar("estado", "casa")
        self.assertFalse(alterada["internet_permitida"])
        self.assertEqual(alterada["vinculos"][0]["mac"], v["mac"])
        self.assertEqual(alterada["vinculos"][0]["ipv4_reservado"], "192.168.50.95")
        self.chamar("clonar", "casa", "outra", "--subrede", "10.1.2.0/24")
        copia = self.chamar("estado", "outra")
        self.assertNotEqual(copia["id"], original["id"])
        self.assertEqual(copia["dhcp"], {"inicio": "10.1.2.90", "fim": "10.1.2.99"})
        self.assertEqual(copia["vinculos"], [])
        self.assertEqual(copia["dns"], "1.1.1.1")
        self.assertTrue(copia["isolamento"])
        self.assertFalse(copia["saida_padrao"])
        self.chamar("editar", "outra", "--dns", "auto", "--isolamento", "off")
        self.assertEqual(self.chamar("estado", "outra")["dns"], "10.1.2.3")
        self.assertEqual(self.chamar("estado", "casa"), alterada)

    def test_permutar_reservas(self):
        outra = self.lib / "darkos"
        outra.mkdir()
        (outra / "vm.conf").write_text("PROFILE=darkos\nSSH_HOST_PORT=2223\n")
        (outra / "disco.qcow2").touch()
        self.chamar("criar", "casa")
        for vm in ("muos", "darkos"):
            self.chamar("conectar", "casa", vm)
        a, b = "192.168.50.15", "192.168.50.16"
        self.chamar("editar", "casa", "--reserva", "muos", b, codigo=1)
        self.chamar("editar", "casa", "--reserva", "muos", b, "--reserva", "darkos", a)
        vinculos = self.chamar("estado", "casa")["vinculos"]
        self.assertEqual([v["ipv4_reservado"] for v in vinculos], [b, a])

    def test_edicao_atomica(self):
        self.chamar("criar", "casa")
        self.chamar("conectar", "casa", "muos")
        original = self.chamar("estado", "casa")
        for args in (("--dns", "127.0.0.1"), ("--dns", "224.0.0.1"),
                     ("--dhcp", "192.168.50.15", "192.168.50.31"),
                     ("--dhcp", "192.168.50.50", "192.168.50.60"),
                     ("--reserva", "muos", "192.168.50.2")):
            self.chamar("editar", "casa", "--isolamento", "on", *args, codigo=1)
        for args in ((), ("--saida", "sim"), ("--dns", "auto", "--dns", "auto"), ("--reserva", "muos")):
            self.chamar("editar", "casa", *args, codigo=2)
        self.assertEqual(self.chamar("estado", "casa"), original)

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
