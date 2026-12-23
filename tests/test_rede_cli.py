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

    def test_servicos(self):
        self.chamar("criar", "casa")
        padrao = self.chamar("estado", "casa")
        self.assertEqual(padrao["servicos"], dict(upnp=False, natpmp=False, ssdp="off"))
        self.chamar("editar", "casa", "--upnp", "on", "--natpmp", "on", agente=False)
        self.chamar("clonar", "casa", "copia")
        self.assertEqual(self.chamar("estado", "copia")["servicos"], dict(upnp=True, natpmp=True, ssdp="off"))
        self.chamar("servico", "casa", "ssdp", "invalido", codigo=2)
        self.chamar("servico", "casa", "natpmp", "off", codigo=1)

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

    def test_enlace(self):
        self.chamar("criar", "casa")
        for args in (("casa", "wan"), ("casa", "wan", "ida", "limpar"), ("casa", "wan", "envio", "--atraso", "5"),
                     ("casa", "wan", "envio", "--latencia"), ("casa", "wan", "envio", "--latencia", "1.5"),
                     ("casa", "wan", "envio", "--latencia", "5", "--latencia", "6")):
            self.assertEqual(self.chamar("enlace", *args, codigo=2)["codigo_erro"], "uso")
        for args in (("--perda", "101"), ("--latencia", "-1"), ("--banda", "10000001")):
            self.assertEqual(self.chamar("enlace", "casa", "wan", "envio", *args, codigo=1)["codigo_erro"],
                             "configuracao_invalida")
        self.assertEqual(self.chamar("enlace", "casa", "wan", "envio", "--perda", "1", codigo=1)["codigo_erro"],
                         "rede_inativa")
        config = dict(latencia_ms=80, jitter_ms=0, perda_pct=2.5, banda_kbps=0)
        with patch.object(cli.roteador.Gerente, "comando", return_value=dict(enlace_wan={"envio": config})) as comando:
            d, rc = cli.resposta(["enlace", "casa", "wan", "envio", "--latencia", "80", "--perda", "2,5"], True)
            self.assertEqual(rc, 0)
            comando.assert_called_once_with("enlace", None, dict(direcao="envio",
                                                                 ajustes=dict(latencia_ms=80, perda_pct=2.5)))
            self.assertIn("latência 80 ms", cli.texto(d))
            self.assertIn("banda livre", cli.texto(d))
            cli.resposta(["enlace", "casa", "wan", "recepcao", "limpar"], True)
            self.assertEqual(comando.call_args.args[2], dict(direcao="recepcao", ajustes={}))

    def test_interromper_restaurar_eventos(self):
        self.chamar("criar", "casa")
        for args in (("interromper", "casa", "internet"), ("interromper", "casa", "internet", "dez"),
                     ("interromper", "casa", "internet", "5", "--depois", "1"), ("restaurar",),
                     ("eventos", "casa", "--desde"), ("eventos", "casa", "--desde", "x")):
            self.assertEqual(self.chamar(*args, rede=True, codigo=2)["codigo_erro"], "uso", args)
        for args in (("interromper", "casa", "internet", "5"), ("restaurar", "casa"), ("eventos", "casa")):
            self.assertEqual(self.chamar(*args, codigo=1)["codigo_erro"], "rede_inativa", args)
        item = dict(id=1, alvo="internet", duracao_s=2.5, inicio="10:00:00", fim="10:00:03", estado="ativa")
        evento = dict(n=1, hora="2026-12-23T10:00:00.123-03:00", t=1.5, tipo="internet", alvo="wan",
                      valor=False, origem="agendada")
        resposta = dict(estado="ativa", internet_permitida=False, interrupcoes=[item], eventos=[evento],
                        bloqueios=dict(dns=False, udp=False, entrada=False, https=[]),
                        metricas=dict(desde_s=9.0, trafego={"wan": {"enviados": dict(quadros=3, bytes=300)}},
                                      descartes={"corte": 4}))
        with patch.object(cli.roteador.Gerente, "comando", return_value=resposta) as comando:
            d, rc = cli.resposta(["interromper", "casa", "internet", "2,5", "--em", "1"], True)
            self.assertEqual(rc, 0)
            comando.assert_called_once_with("interromper", None, dict(duracao=2.5, em=1))
            self.assertIn("internet por 2.5 s, 10:00:00 a 10:00:03 (ativa)", cli.texto(d))
            d, _ = cli.resposta(["eventos", "casa", "--desde", "0"], True)
            self.assertEqual(comando.call_args.kwargs["valor"], 0)
            texto = cli.texto(d)
            self.assertIn("10:00:00.123  +1.500s  internet  wan  False  (agendada)", texto)
            self.assertIn("descartes: corte 4", texto)
            d, _ = cli.resposta(["restaurar", "casa"], True)
            self.assertIn("restaurada aos valores do cenário", cli.texto(d))

    def test_bloqueio(self):
        self.chamar("criar", "casa")
        for args in (("casa",), ("casa", "icmp", "on"), ("casa", "dns", "sim"), ("casa", "https", "on"),
                     ("casa", "https", "github.com"), ("casa", "dns", "on", "x")):
            self.assertEqual(self.chamar("bloqueio", *args, codigo=2)["codigo_erro"], "uso")
        self.assertEqual(self.chamar("bloqueio", "casa", "https", "github", "on", codigo=1)["codigo_erro"],
                         "configuracao_invalida")
        self.assertEqual(self.chamar("bloqueio", "casa", "udp", "on", codigo=1)["codigo_erro"], "rede_inativa")
        resposta = dict(estado="ativa", internet_permitida=True,
                        bloqueios=dict(dns=False, udp=False, entrada=False, https=["github.com"]))
        with patch.object(cli.roteador.Gerente, "comando", return_value=resposta) as comando:
            d, rc = cli.resposta(["bloqueio", "casa", "https", "GitHub.com.", "on"], True)
            self.assertEqual(rc, 0)
            comando.assert_called_once_with("bloqueio", valor=dict(tipo="https", ativo=True, dominio="github.com"))
            self.assertIn("https github.com", cli.texto(d))
            self.assertEqual(cli.resposta(["bloqueio", "casa", "limpar"], True)[1], 0)
            self.assertEqual(comando.call_args.kwargs["valor"], dict(tipo="limpar"))
        self.assertIn("bloqueios: nenhum", cli.texto(self.chamar("estado", "casa")))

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
