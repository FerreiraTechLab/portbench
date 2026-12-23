"""Teste opcional em sessão GTK isolada com uma biblioteca descartável."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.getenv("PORTBENCH_TESTE_GTK") == "1", "requer sessão GTK de teste")
class RedesGTK(unittest.TestCase):
    def test_painel(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lib = Path(tmp.name) / "biblioteca"
        self.enterContext(patch.dict(os.environ, PORTBENCH_DATA=str(lib), XDG_CONFIG_HOME=tmp.name,
                                     XDG_CACHE_HOME=tmp.name, XDG_RUNTIME_DIR=tmp.name))
        pasta = lib / "muos"
        pasta.mkdir(parents=True)
        (pasta / "vm.conf").write_text("PROFILE=muos\nSSH_HOST_PORT=2222\n")
        (pasta / "disco.qcow2").touch()
        sys.path.insert(0, str(ROOT / "gui"))
        import portbench_gui as gui

        def esperar(condicao):
            fim = time.monotonic() + 10
            while not condicao():
                self.assertLess(time.monotonic(), fim)
                gui.GLib.MainContext.default().iteration(False)
                time.sleep(.005)

        def cli(*args):
            return json.loads(subprocess.check_output([ROOT / "portbench", *args], timeout=10))

        app = gui.Adw.Application(application_id="org.portbench.TesteE06")
        app.register()
        import setup_gui
        with patch.object(setup_gui.SetupWindow, "check"):
            assistente = setup_gui.SetupWindow(app)
            self.addCleanup(assistente.destroy)
            setup = cli("setup", "--estado")
            assistente.show_summary(setup)
            linha = assistente.summary.get_row_at_index(2)
            self.assertEqual(linha.get_child().get_last_child().get_last_child().get_label(),
                             setup["redes"]["resumo"])
        janela = gui.Window(app)
        self.addCleanup(janela.destroy)
        janela.present()
        esperar(lambda: janela.state)
        janela.show_networks()
        painel = janela.networks
        self.assertFalse(painel.dados[0])
        cli("rede", "criar", "casa", "--json")
        esperar(lambda: painel.dados[0])
        self.assertEqual(painel.dados[0][0]["rede"], "casa")
        painel.nova.emit("clicked")
        dlg = janela.get_visible_dialog()
        form = dlg.get_extra_child()
        form.get_row_at_index(0).set_text("local")
        form.get_row_at_index(1).set_selected(1)
        dlg.emit("response", "ok")
        esperar(lambda: len(painel.dados[0]) == 2)
        self.assertEqual(cli("agente", "rede", "estado", "local")["cenario"], "lan-offline")
        cli("rede", "conectar", "casa", "muos", "--json")
        painel.abrir("casa")
        esperar(lambda: janela.network.escolha() == "casa")
        r = next(r for r in painel.dados[0] if r["rede"] == "casa")
        self.assertEqual(r["vinculos"][0]["perfil"], "muos")
        painel.clonar(None, r)
        copia = janela.get_visible_dialog()
        copia.get_extra_child().get_row_at_index(0).set_text("copia")
        copia.emit("response", "ok")
        esperar(lambda: len(painel.dados[0]) == 3)
        self.assertEqual(cli("agente", "rede", "estado", "copia")["vinculos"], [])

        def widgets(pai):
            yield pai
            filho = pai.get_first_child()
            while filho:
                yield from widgets(filho)
                filho = filho.get_next_sibling()

        editor = painel.editar(None, r)
        controles = list(widgets(editor))
        next(w for w in controles if isinstance(w, gui.Adw.SwitchRow)
             and w.get_title() == "Isolar consoles").set_active(True)
        next(w for w in controles if isinstance(w, gui.Adw.EntryRow)
             and w.get_title() == "muos").set_text("192.168.50.24")
        next(w for w in controles if isinstance(w, gui.Gtk.Button) and w.get_label() == "Salvar").emit("clicked")
        esperar(lambda: any(v["isolamento"] for v in painel.dados[0]))
        editada = cli("agente", "rede", "estado", "casa")
        self.assertEqual(editada["vinculos"][0]["ipv4_reservado"], "192.168.50.24")
        v = dict(r["vinculos"][0], ligada=True, conectada=True)
        ativa = dict(r, estado="ativa", clientes=[v], vinculos=[v], internet_permitida=False)
        self.assertEqual(gui.redes_gui.situacao(ativa), "Queda simulada")
        self.assertEqual(gui.redes_gui.situacao(dict(ativa, falha="Falha no VR")), "Falha no VR")
        painel.atualizar(dict(janela.state, redes=[ativa]))
        with patch.object(painel, "enviar") as enviar:
            painel.confirmar(gui.Gtk.Button(label="Restaurar internet"), ativa)
            alerta = janela.get_visible_dialog()
            self.assertIn("muos", alerta.get_body())
            alerta.emit("response", "ok")
            enviar.assert_called_once_with(["internet", "casa", "on"])
        with patch.object(gui, "fetch_components"):
            nova = gui.NewVmDialog(janela)
            self.assertIsNone(nova.network.escolha())
        job = gui.Job("create", "teste", "Teste", ["Preparar", "Criar", "Conectar"])
        self.addCleanup(job.close)
        job.again = {"kind": "create"}
        job.code = 1
        with open(job.path, "a") as f:
            f.write("cmd\tbaixar\ncmd\tcreate\n")
        job.poll()
        self.assertFalse(job.can_retry())
        with open(job.path, "a") as f:
            f.write("cmd\trede\n")
        job.poll()
        self.assertFalse(job.can_retry())
        with patch.object(janela, "run_job") as executar:
            janela.network.set_selected(0)
            self.assertEqual(executar.call_args.args[2], ["rede", "desconectar", "casa", f"muos@{lib}"])
